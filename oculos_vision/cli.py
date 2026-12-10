"""
oculos-vision CLI

  python run.py scan                       # acha os óculos e mostra serviços anunciados
  python run.py probe  --address <ADDR>    # conecta, lista GATT e diz a família
  python run.py analyze img1.jpg pasta/    # roda a visão em arquivos
  python run.py bench  img.jpg             # mede latência
  python run.py live   --address <ADDR>    # óculos -> foto IA -> detecção -> frase (loop)
  python run.py watch  <pasta>             # processa toda imagem nova que cair na pasta
"""

import argparse
import asyncio
import json
import logging
import platform
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


# ── helpers ───────────────────────────────────────────────────────────────
def speak(text: str):
    sysname = platform.system()
    try:
        if sysname == "Darwin":
            subprocess.Popen(["say", "-v", "Luciana", text])
        elif sysname == "Windows":
            ps = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'pt*'}|select -First 1; "
                  "if($v){$s.SelectVoice($v.VoiceInfo.Name)}; $s.Speak([Console]::In.ReadToEnd())")
            p = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdin=subprocess.PIPE)
            p.stdin.write(text.encode("utf-8")); p.stdin.close()
        elif shutil.which("espeak-ng"):
            subprocess.Popen(["espeak-ng", "-v", "pt-br", text])
    except Exception as e:  # TTS is best effort
        logging.warning("TTS falhou: %s", e)


def iter_images(paths):
    for p in map(Path, paths):
        if p.is_dir():
            yield from sorted(q for q in p.iterdir() if q.suffix.lower() in IMG_EXT)
        elif p.suffix.lower() in IMG_EXT:
            yield p


def pick_imgsz(img, forced: int | None) -> int:
    if forced:
        return forced
    return 256 if max(img.shape[:2]) <= 320 else 640


class Engine:
    """Caches one Detector per input size."""

    def __init__(self, conf: float):
        self.conf, self._d = conf, {}

    def get(self, imgsz):
        from .vision import Detector
        if imgsz not in self._d:
            self._d[imgsz] = Detector(imgsz=imgsz, conf=self.conf)
        return self._d[imgsz]

    def run(self, data_or_img, imgsz=None, top=5):
        from .vision import decode
        from .describe import summarize
        t0 = time.perf_counter()
        img = decode(data_or_img) if isinstance(data_or_img, (bytes, bytearray)) else data_or_img
        t1 = time.perf_counter()
        det = self.get(pick_imgsz(img, imgsz))   # loads model on first use (not timed)
        t0 += time.perf_counter() - t1
        t1 = time.perf_counter()
        dets, tm = det.detect(img)
        t2 = time.perf_counter()
        h, w = img.shape[:2]
        summ = summarize(dets, w, h, top=top, brightness=float(img.mean()))
        t3 = time.perf_counter()
        timings = {"decode_ms": (t1 - t0) * 1e3, **tm, "describe_ms": (t3 - t2) * 1e3,
                   "vision_total_ms": (t3 - t0) * 1e3}
        return img, dets, summ, timings, det


def fmt_t(t: dict) -> str:
    return "  ".join(f"{k.replace('_ms', '')}={v:.1f}ms" for k, v in t.items())


# ── commands ──────────────────────────────────────────────────────────────
def cmd_scan(a):
    from .glasses import scan
    devs = asyncio.run(scan(a.timeout, a.all))
    if not devs:
        print("Nenhum dispositivo BLE encontrado. Óculos ligado e fora do app do celular?")
    for d in devs:
        tag = "  <== HeyCyan/JieLi" if d["known_services"] else ("  <== nome parece óculos" if d["name_hint"] else "")
        print(f"{d['rssi']:>4} dBm  {d['address']}  {d['name'] or '(sem nome)'}{tag}")
        if d["known_services"]:
            print(f"          serviços conhecidos: {', '.join(d['known_services'])}")
    if a.json:
        Path(a.json).write_text(json.dumps(devs, ensure_ascii=False, indent=2))


def cmd_probe(a):
    from .glasses import probe
    info = asyncio.run(probe(a.address))
    print(f"Família: {info['family']}   MTU: {info['mtu']}")
    for s in info["services"]:
        print(f"  service {s['uuid']}  {s['description']}")
        for ch in s["chars"]:
            print(f"     char {ch['uuid']}  [{', '.join(ch['props'])}]")
    out = Path(a.out or f"probe_{a.address.replace(':', '').replace('-', '')}.json")
    out.write_text(json.dumps(info, ensure_ascii=False, indent=2))
    print(f"\nGATT salvo em {out}")


def cmd_analyze(a):
    import cv2
    from .vision import annotate
    from .describe import label
    eng = Engine(a.conf)
    outdir = Path(a.save) if a.save else None
    if outdir:
        outdir.mkdir(parents=True, exist_ok=True)
    for p in iter_images(a.paths):
        img, dets, summ, t, det = eng.run(p.read_bytes(), a.imgsz, a.top)
        print(f"\n[{p.name}] {img.shape[1]}x{img.shape[0]}  modelo={det.imgsz}  ({det.provider})")
        print("  " + summ["frase"])
        print("  " + fmt_t(t))
        if a.json:
            print(json.dumps(summ["componentes"], ensure_ascii=False))
        if outdir:
            cv2.imwrite(str(outdir / f"{p.stem}_det.jpg"), annotate(img, dets, label))
        if a.speak:
            speak(summ["frase"])


def cmd_bench(a):
    eng = Engine(a.conf)
    for p in iter_images(a.paths):
        data = p.read_bytes()
        res = []
        for _ in range(a.runs):
            *_, t, det = eng.run(data, a.imgsz)
            res.append(t)
        keys = res[0].keys()
        med = {k: statistics.median(r[k] for r in res) for k in keys}
        p95 = sorted(r["vision_total_ms"] for r in res)[int(0.95 * (len(res) - 1))]
        print(f"[{p.name}] modelo={det.imgsz} {det.provider} runs={a.runs}  "
              f"mediana total={med['vision_total_ms']:.1f}ms  p95={p95:.1f}ms")
        print("   " + fmt_t(med))


def cmd_live(a):
    from .glasses import HeyCyan

    async def main():
        eng = Engine(a.conf)
        eng.get(a.imgsz or 320)  # warm-up before first shot
        save = Path(a.save_dir) if a.save_dir else None
        if save:
            save.mkdir(parents=True, exist_ok=True)
        async with HeyCyan(a.address) as g:
            print(f"Conectado. Bateria: {await g.get_battery()}%")
            n = 0
            while a.count == 0 or n < a.count:
                if a.interval == 0 and n > 0 or a.wait_enter:
                    await asyncio.to_thread(input, "[Enter] para capturar (Ctrl+C sai) ")
                t0 = time.perf_counter()
                jpeg, tb = await g.capture_thumbnail(a.thumb_size)
                if not jpeg:
                    print("Thumbnail não chegou (timeout). Tentando de novo...")
                    n += 1
                    continue
                img, dets, summ, tv, det = eng.run(jpeg, a.imgsz, a.top)
                total = (time.perf_counter() - t0) * 1e3
                print(f"\n#{n + 1} {img.shape[1]}x{img.shape[0]} ({len(jpeg)} B)  {summ['frase']}")
                print(f"   {fmt_t(tb)}  {fmt_t(tv)}  TOTAL={total:.0f}ms")
                if save:
                    (save / f"shot_{int(time.time()*1000)}.jpg").write_bytes(jpeg)
                if a.speak:
                    speak(summ["frase"])
                n += 1
                if a.interval > 0:
                    await asyncio.sleep(a.interval)

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


def cmd_watch(a):
    eng = Engine(a.conf)
    eng.get(a.imgsz or 640)
    folder = Path(a.folder)
    seen = {p for p in folder.rglob("*") if p.suffix.lower() in IMG_EXT}
    print(f"Observando {folder} ({len(seen)} imagens já existentes ignoradas). Ctrl+C para sair.")
    try:
        while True:
            for p in sorted(folder.rglob("*")):
                if p.suffix.lower() not in IMG_EXT or p in seen:
                    continue
                time.sleep(0.15)  # deixa o arquivo terminar de ser escrito
                seen.add(p)
                try:
                    img, dets, summ, t, det = eng.run(p.read_bytes(), a.imgsz, a.top)
                except ValueError:
                    continue
                print(f"\n[{p.name}] {summ['frase']}\n   {fmt_t(t)}")
                if a.speak:
                    speak(summ["frase"])
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="oculos-vision")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan"); s.add_argument("--timeout", type=float, default=8)
    s.add_argument("--all", action="store_true"); s.add_argument("--json"); s.set_defaults(f=cmd_scan)

    s = sub.add_parser("probe"); s.add_argument("--address", required=True); s.add_argument("--out")
    s.set_defaults(f=cmd_probe)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--imgsz", type=int, choices=[256, 320, 640])
    common.add_argument("--conf", type=float, default=0.25)
    common.add_argument("--top", type=int, default=5)
    common.add_argument("--speak", action="store_true")

    s = sub.add_parser("analyze", parents=[common]); s.add_argument("paths", nargs="+")
    s.add_argument("--save"); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_analyze)

    s = sub.add_parser("bench", parents=[common]); s.add_argument("paths", nargs="+")
    s.add_argument("--runs", type=int, default=50); s.set_defaults(f=cmd_bench)

    s = sub.add_parser("live", parents=[common]); s.add_argument("--address", required=True)
    s.add_argument("--count", type=int, default=0, help="0 = infinito")
    s.add_argument("--interval", type=float, default=0, help="segundos entre fotos; 0 = espera Enter")
    s.add_argument("--wait-enter", action="store_true")
    s.add_argument("--thumb-size", type=lambda x: int(x, 0), default=0x02)
    s.add_argument("--save-dir"); s.set_defaults(f=cmd_live)

    s = sub.add_parser("watch", parents=[common]); s.add_argument("folder"); s.set_defaults(f=cmd_watch)

    s = sub.add_parser("ui", help="interface web local")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--mock", action="store_true", help="óculos simulado (demo sem hardware)")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--host", default="127.0.0.1",
                   help="0.0.0.0 para acessar de outro aparelho (celular) na mesma rede Wi-Fi")
    s.set_defaults(f=lambda a: __import__("oculos_vision.server", fromlist=["serve"]).serve(
        a.port, a.mock, not a.no_browser, a.host))

    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    a.f(a)


if __name__ == "__main__":
    sys.exit(main())
