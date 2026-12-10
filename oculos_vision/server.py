"""
Local web UI:  python run.py ui  [--mock] [--port 8765]

One process holds the BLE connection (bleak) and the detector; the browser page
talks to it over a tiny JSON API on 127.0.0.1.
"""

import asyncio
import base64
import hashlib
import itertools
import logging
import time
import webbrowser
from pathlib import Path

import cv2
import numpy as np
from aiohttp import web

from .board import BoardAnalyzer, board_sentence, draw_board
from .describe import summarize
from .people import PeopleCounter
from .preprocess import PreCfg
from .vision import Detector, decode

MODES = ("people", "board")

log = logging.getLogger("oculos.ui")
WEB = Path(__file__).resolve().parent / "web"
ROOT = Path(__file__).resolve().parent.parent

# Defaults chosen by the evaluation (see EVAL.md)
DEFAULT_PRE = PreCfg(denoise="bilateral")   # -29% count error on held-out Penn-Fudan thumbnails
DEFAULT_CONF = 0.25
# EVAL.md testou 0.10 e não generalizou — mas isso foi medido só com o
# thumbnail de ~128 px (256). A foto ao vivo via BKTestCamera é 800×600
# (modelo 640): nesse tamanho uma pessoa de perfil/cortada na borda pode
# ficar abaixo de 0.25 e nunca ser falada. Limiar menor só para imagens
# grandes, sem mexer no padrão avaliado para o thumbnail.
DEFAULT_CONF_FULLRES = 0.15
DEFAULT_TTA = False
DEFAULT_IMGSZ = 256                          # best for ~128 px BLE thumbnails


def imgsz_for(img):
    return DEFAULT_IMGSZ if max(img.shape[:2]) <= 320 else 640
NUM_F = {1: "uma", 2: "duas", 3: "três", 4: "quatro", 5: "cinco", 6: "seis", 7: "sete", 8: "oito", 9: "nove", 10: "dez"}


# ── helpers ───────────────────────────────────────────────────────────────
def b64jpg(img, q=85):
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return "data:image/jpeg;base64," + base64.b64encode(enc).decode()


def for_display(img, target=480):
    s = target / max(img.shape[:2])
    if s <= 1:
        return img.copy(), 1.0
    interp = cv2.INTER_NEAREST if max(img.shape[:2]) <= 200 else cv2.INTER_CUBIC
    return cv2.resize(img, None, fx=s, fy=s, interpolation=interp), s


def draw_people(img, people, others, show_others=True):
    disp, s = for_display(img)
    lw = max(2, round(disp.shape[1] / 240))
    if show_others:
        for o in others[:8]:
            x1, y1, x2, y2 = [int(c * s) for c in o["box"]]
            cv2.rectangle(disp, (x1, y1), (x2, y2), (160, 160, 160), 1)
    for i, p in enumerate(people, 1):
        x1, y1, x2, y2 = [int(c * s) for c in p["box"]]
        cv2.rectangle(disp, (x1, y1), (x2, y2), (60, 220, 120), lw)
        tag = f"{i}  {p['conf']:.2f}"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(disp, (x1, max(0, y1 - th - 8)), (x1 + tw + 8, max(th + 8, y1)), (60, 220, 120), -1)
        cv2.putText(disp, tag, (x1 + 4, max(th + 3, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1, cv2.LINE_AA)
    return disp


def people_sentence(people, w):
    n = len(people)
    if n == 0:
        return "Nenhuma pessoa na foto."
    head = "Uma pessoa na foto" if n == 1 else f"{NUM_F.get(n, n)} pessoas na foto".capitalize()
    zones = {"à esquerda": 0, "no centro": 0, "à direita": 0}
    for p in people:
        cx = (p["box"][0] + p["box"][2]) / 2 / w
        zones["à esquerda" if cx < 1 / 3 else "à direita" if cx > 2 / 3 else "no centro"] += 1
    used = [(k, v) for k, v in zones.items() if v]
    if len(used) == 1:
        return f"{head}, {used[0][0]}."
    parts = [f"{NUM_F.get(v, v)} {k}" for k, v in used]
    return f"{head}: " + ", ".join(parts[:-1]) + " e " + parts[-1] + "."


# ── mock glasses (demo without hardware) ──────────────────────────────────
class MockGlasses:
    address = "MOCK:00:00:00:00:01"

    def __init__(self):
        imgs = sorted(p for p in (ROOT / "samples").glob("*.jpg") if "thumb" not in p.stem)
        self._it = itertools.cycle(imgs)
        self.battery = 87

    async def connect(self): pass
    async def disconnect(self): pass
    async def get_battery(self): return self.battery
    async def find(self): pass

    async def capture_thumbnail(self, size=0x02, timeout=10.0):
        t0 = time.perf_counter()
        img = cv2.imread(str(next(self._it)))
        s = 128 / max(img.shape[:2])
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 30])
        await asyncio.sleep(0.9)
        t1 = time.perf_counter()
        await asyncio.sleep(0.35)
        return enc.tobytes(), {"shutter_ms": (t1 - t0) * 1e3, "ble_transfer_ms": (time.perf_counter() - t1) * 1e3}


# ── app state ─────────────────────────────────────────────────────────────
class State:
    def __init__(self, mock: bool):
        self.mock = mock
        self.mode = "people"
        self.glasses = None
        self.device = {}
        self.lock = asyncio.Lock()
        self.history = []
        self._dets = {}
        self._board = None
        self.last_photo_hash = None   # evita repetir a narração da mesma foto (botão não apertado de novo)

    def detector(self, imgsz, model_name="yolo11n"):
        key = (model_name, imgsz)
        if key not in self._dets:
            self._dets[key] = Detector(imgsz=imgsz, conf=0.05, model_name=model_name)
        return self._dets[key]

    def board(self):
        if self._board is None:
            self._board = BoardAnalyzer()
        return self._board

    def analyze_board(self, img, data: bytes, opts: dict, source: str, ble_t: dict | None, t0: float):
        h, w = img.shape[:2]
        r = self.board().analyze(img, float(opts.get("conf", 0.5 if self.board().backend == "heurístico" else DEFAULT_CONF)))
        res = {
            "id": int(time.time() * 1000), "mode": "board", "source": source, "count": len(r["items"]),
            "sentence": board_sentence(r, w, h), "backend": r["backend"], "counts": r["counts"],
            "items": [{"label": i["label"], "kind": i["kind"], "conf": round(i["conf"], 3),
                       "box": [round(c, 1) for c in i["box"]]} for i in r["items"]],
            "size": [w, h], "bytes": len(data), "pre_on": False, "pre_steps": [],
            "timings": {**(ble_t or {}), "preprocess_ms": 0, "inference_ms": r["ms"]},
            "images": {"original": b64jpg(for_display(img, 640)[0]), "annotated": b64jpg(draw_board(img, r["items"]))},
        }
        res["timings"]["analysis_total_ms"] = (time.perf_counter() - t0) * 1e3
        self.history.insert(0, {k: res[k] for k in ("id", "source", "count", "sentence")}
                            | {"thumb": res["images"]["annotated"]})
        del self.history[12:]
        return res

    def analyze(self, data: bytes, opts: dict, source: str, ble_t: dict | None = None):
        t0 = time.perf_counter()
        img = decode(data)
        if opts.get("mode", self.mode) == "board":
            return self.analyze_board(img, data, opts, source, ble_t, t0)
        use_pre = opts.get("pre", True)
        pre = DEFAULT_PRE if use_pre else PreCfg()
        tta = opts.get("tta", DEFAULT_TTA)
        h, w = img.shape[:2]
        default_conf = DEFAULT_CONF_FULLRES if max(h, w) > 320 else DEFAULT_CONF
        conf = float(opts.get("conf", default_conf))
        mode = opts.get("mode", self.mode)

        pc = PeopleCounter(self.detector, pre, imgsz=imgsz_for(img), tta=tta, conf=conf)
        r = pc.count(img)
        sentence = people_sentence(r["people"], w)
        others = [o for o in r["others"] if o["conf"] >= 0.35]

        res = {
            "id": int(time.time() * 1000), "source": source, "mode": mode,
            "count": r["count"], "sentence": sentence,
            "people": [{"box": [round(c, 1) for c in p["box"]], "conf": round(p["conf"], 3)} for p in r["people"]],
            "size": [w, h], "bytes": len(data), "pre_steps": r["pre_steps"], "pre_on": use_pre,
            "timings": {**(ble_t or {}), **r["timings"]},
        }
        if opts.get("compare", True):
            raw = PeopleCounter(self.detector, PreCfg(), imgsz=320, tta=False, conf=conf).count(img)
            res["count_baseline"] = raw["count"]
        summ = summarize(others, w, h, top=4)
        res["others_sentence"] = "" if not others else summ["frase"].replace("Vejo", "Também vejo", 1)
        res["images"] = {
            "original": b64jpg(for_display(img)[0]),
            "processed": b64jpg(for_display(r["processed"])[0]),
            "annotated": b64jpg(draw_people(img, r["people"], others)),
        }
        res["timings"]["analysis_total_ms"] = (time.perf_counter() - t0) * 1e3
        self.history.insert(0, {k: res[k] for k in ("id", "source", "count", "sentence", "mode")}
                            | {"thumb": res["images"]["annotated"]})
        del self.history[12:]
        return res


# ── handlers ──────────────────────────────────────────────────────────────
def j(data, status=200):
    return web.json_response(data, status=status, dumps=lambda o: __import__("json").dumps(o, ensure_ascii=False))


async def index(_):
    return web.FileResponse(WEB / "index.html")


async def api_state(req):
    st: State = req.app["st"]
    return j({"mock": st.mock, "connected": st.glasses is not None, "device": st.device,
              "mode": st.mode, "modes": list(MODES),
              "history": st.history, "defaults": {"pre": DEFAULT_PRE.asdict(), "conf": DEFAULT_CONF,
                                                  "tta": DEFAULT_TTA, "imgsz": DEFAULT_IMGSZ}})


async def api_mode(req):
    """Feature flag: troca o modo de detecção (pessoas <-> placa)."""
    st: State = req.app["st"]
    body = await req.json()
    mode = body.get("mode")
    if mode not in MODES:
        return j({"error": f"Modo inválido: {mode!r}. Use um de {MODES}."}, 400)
    st.mode = mode
    return j({"ok": True, "mode": st.mode})


async def api_scan(req):
    st: State = req.app["st"]
    if st.mock:
        await asyncio.sleep(1.0)
        return j({"devices": [{"address": MockGlasses.address, "name": "AiMB-S1 (simulado)", "rssi": -48,
                               "known_services": ["de5bf728-d711-4e47-af26-65e3012a5dc7"], "name_hint": True}]})
    from .glasses import scan
    body = await req.json() if req.can_read_body else {}
    timeout = float(body.get("timeout", 6))
    try:
        devs = await scan(timeout, bool(body.get("all", False)))
    except Exception as e:
        return j({"error": f"Falha no scan BLE: {e}. Bluetooth do PC ligado?"}, 500)
    if not devs:
        # edge case: "não achou nada" — tenta de novo uma vez com janela maior
        # antes de desistir, em vez de simplesmente devolver uma lista vazia.
        try:
            devs = await scan(timeout * 1.5, True)
        except Exception:
            devs = []
        if not devs:
            return j({"devices": [], "hint": "Nenhum dispositivo encontrado em 2 tentativas. "
                                              "Confira: Bluetooth do PC ligado, óculos carregados/ligados, "
                                              "app do celular fechado (óculos aceitam só 1 conexão BLE)."})
    return j({"devices": devs})


async def api_connect(req):
    st: State = req.app["st"]
    body = await req.json()
    addr, name = body["address"], body.get("name", "")
    async with st.lock:
        if st.glasses:
            await st.glasses.disconnect(); st.glasses = None
        family = "heycyan"
        if st.mock:
            g = MockGlasses()
        else:
            from .glasses import HeyCyan, RDBKGlasses, WrongProtocol, probe
            g = HeyCyan(addr)
            try:
                await g.connect()
            except WrongProtocol as e:   # connected, but not HeyCyan protocol
                try:
                    await g.disconnect()   # a conexão ficou aberta; libera antes de sondar de novo
                except Exception:
                    pass
                try:
                    info = await probe(addr)
                except Exception:
                    info = None
                if info and info.get("family") == "rdbk":
                    g = RDBKGlasses(addr)
                    try:
                        await g.connect()
                        family = "rdbk"
                    except Exception as e2:
                        return j({"error": f"Não conectou (RD Glass): {e2}", "probe": info}, 500)
                else:
                    return j({"error": str(e), "probe": info}, 409)
            except Exception as e:
                return j({"error": f"Não conectou: {e}. Feche o app do celular (os óculos aceitam 1 conexão)."}, 500)
        st.glasses = g
        battery = await g.get_battery()
        st.device = {"address": addr, "name": name, "battery": battery, "family": family}
    return j({"ok": True, "device": st.device})


async def api_disconnect(req):
    st: State = req.app["st"]
    async with st.lock:
        if st.glasses:
            await st.glasses.disconnect()
        st.glasses, st.device = None, {}
    return j({"ok": True})


async def api_beep(req):
    st: State = req.app["st"]
    if not st.glasses:
        return j({"error": "Não conectado"}, 400)
    await st.glasses.find()
    return j({"ok": True})


async def api_battery(req):
    st: State = req.app["st"]
    if not st.glasses:
        return j({"error": "Não conectado"}, 400)
    st.device["battery"] = await st.glasses.get_battery()
    return j({"battery": st.device["battery"]})


async def api_capture(req):
    st: State = req.app["st"]
    if not st.glasses:
        return j({"error": "Conecte os óculos primeiro"}, 400)
    opts = await req.json() if req.can_read_body else {}
    log.warning("api_capture: pedido recebido (mode=%s)", opts.get("mode", st.mode))
    if st.lock.locked():
        return j({"error": "Captura em andamento"}, 429)
    async with st.lock:
        t0 = time.perf_counter()
        try:
            jpeg, ble_t = await st.glasses.capture_thumbnail(int(opts.get("thumb_size", 2)))
        except Exception as e:
            return j({"error": f"Falha na captura BLE: {e}"}, 500)
        if not jpeg:
            # edge case: "não recebeu a msg" — o óculos não respondeu a tempo
            # (notificação BLE perdida/atrasada). Tenta mais uma vez antes de
            # devolver erro, em vez de obrigar o usuário a clicar de novo.
            log.warning("thumbnail não chegou na 1ª tentativa, tentando de novo")
            try:
                jpeg, ble_t = await st.glasses.capture_thumbnail(int(opts.get("thumb_size", 2)))
            except Exception as e:
                return j({"error": f"Falha na captura BLE (2ª tentativa): {e}"}, 500)
        if not jpeg:
            return j({"error": "Thumbnail não chegou mesmo após 2 tentativas (timeout). "
                                "Verifique se os óculos ainda estão ligados/no alcance.", "retries": 2}, 504)
        if opts.get("skip_duplicates", True):
            # Não há comando de "tirar foto" por software nesta família (RD Glass):
            # a captura busca a última foto já salva no cartão. Sem apertar o botão
            # físico de novo, isso devolveria sempre a mesma foto — o que faria o
            # modo automático repetir a mesma contagem/fala a cada N segundos.
            digest = hashlib.sha1(jpeg).hexdigest()
            if digest == st.last_photo_hash:
                return j({"skip": True, "mode": opts.get("mode", st.mode),
                          "hint": "Mesma foto de antes. Aperte o botão físico dos óculos para tirar uma nova."})
            st.last_photo_hash = digest
        res = await asyncio.to_thread(st.analyze, jpeg, opts, "óculos", ble_t)
        res["timings"]["end_to_end_ms"] = (time.perf_counter() - t0) * 1e3
        if opts.get("save", True):
            d = ROOT / "captures"; d.mkdir(exist_ok=True)
            (d / f"shot_{res['id']}.jpg").write_bytes(jpeg)
    return j(res)


async def api_analyze(req):
    st: State = req.app["st"]
    reader = await req.multipart()
    data, opts = None, {}
    async for part in reader:
        if part.name == "image":
            data = await part.read(decode=False)
        elif part.name == "opts":
            opts = __import__("json").loads(await part.text())
    if not data:
        return j({"error": "Sem imagem"}, 400)
    if opts.get("simulate_ble"):
        img = decode(bytes(data))
        s = 128 / max(img.shape[:2])
        if s < 1:
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 30])[1].tobytes()
    t0 = time.perf_counter()
    try:
        res = await asyncio.to_thread(st.analyze, bytes(data), opts, "upload")
    except ValueError as e:
        return j({"error": str(e)}, 400)
    res["timings"]["end_to_end_ms"] = (time.perf_counter() - t0) * 1e3
    return j(res)


def make_app(mock=False):
    app = web.Application(client_max_size=25 * 1024 ** 2)
    app["st"] = State(mock)
    app["st"].detector(DEFAULT_IMGSZ); app["st"].detector(320); app["st"].detector(640)   # warm-up
    app.add_routes([
        web.get("/", index), web.get("/api/state", api_state),
        web.post("/api/mode", api_mode),
        web.post("/api/scan", api_scan), web.post("/api/connect", api_connect),
        web.post("/api/disconnect", api_disconnect), web.post("/api/beep", api_beep),
        web.post("/api/battery", api_battery), web.post("/api/capture", api_capture),
        web.post("/api/analyze", api_analyze),
    ])
    return app


def serve(port=8765, mock=False, open_browser=True, host="127.0.0.1"):
    app = make_app(mock)
    url = f"http://127.0.0.1:{port}/"
    print(f"Interface em {url}  ({'modo simulado' if mock else 'BLE real'})  Ctrl+C para sair")
    if host not in ("127.0.0.1", "localhost"):
        print(f"Também acessível na rede em http://<IP deste PC>:{port}/ "
              f"(host={host!r}) — sem HTTPS, use só na sua Wi-Fi de confiança.")
    if open_browser:
        asyncio.get_event_loop_policy()  # noqa
        webbrowser.open(url)
    web.run_app(app, host=host, port=port, print=None)
