"""E2E da interface/API com óculos simulado (sem hardware, sem BLE).

Sobe o servidor real (aiohttp) numa porta livre, com o modelo YOLO real, e exercita:
scan -> connect -> battery -> capture (thumbnail BLE simulado) -> analyze (upload) -> disconnect.

Rodar:  python tests/test_e2e.py     (ou: python -m pytest tests/test_e2e.py)
"""
import asyncio
import json
import sys
from pathlib import Path

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oculos_vision.server import make_app  # noqa: E402

SAMPLES = ROOT / "samples"


async def _post_json(s, url, body=None):
    async with s.post(url, json=body or {}) as r:
        return r.status, await r.json()


async def _upload(s, base, path, opts=None):
    fd = aiohttp.FormData()
    fd.add_field("image", path.read_bytes(), filename=path.name, content_type="image/jpeg")
    fd.add_field("opts", json.dumps(opts or {}))
    async with s.post(f"{base}/api/analyze", data=fd) as r:
        return r.status, await r.json()


async def run():
    runner = web.AppRunner(make_app(mock=True))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    try:
        async with aiohttp.ClientSession() as s:
            # página + estado
            async with s.get(f"{base}/") as r:
                assert r.status == 200 and "<html" in (await r.text()).lower(), "index.html não serviu"
            async with s.get(f"{base}/api/state") as r:
                st = await r.json()
            assert st["mock"] is True and st["connected"] is False

            # sem conexão: capture/beep devem recusar
            code, _ = await _post_json(s, f"{base}/api/capture")
            assert code == 400, f"capture sem conexão deveria ser 400, veio {code}"

            # scan -> connect
            code, d = await _post_json(s, f"{base}/api/scan")
            assert code == 200 and d["devices"], "scan simulado não achou óculos"
            dev = d["devices"][0]
            code, d = await _post_json(s, f"{base}/api/connect", {"address": dev["address"], "name": dev["name"]})
            assert code == 200 and d["ok"], d
            code, d = await _post_json(s, f"{base}/api/battery")
            assert code == 200 and 0 <= d["battery"] <= 100, d

            # captura simulada de ponta a ponta
            code, d = await _post_json(s, f"{base}/api/capture", {"save": False})
            assert code == 200, d
            assert isinstance(d["count"], int) and d["sentence"], d
            assert set(d["images"]) == {"original", "processed", "annotated"}
            assert d["timings"]["end_to_end_ms"] > 0
            print(f"capture mock: {d['count']} pessoa(s) -> {d['sentence']}")

            # upload de fotos conhecidas
            code, d = await _upload(s, base, SAMPLES / "zidane.jpg")
            assert code == 200 and d["count"] == 2, f"zidane.jpg deveria ter 2 pessoas: {d.get('count')}"
            print(f"zidane.jpg: {d['count']} -> {d['sentence']}")
            code, d = await _upload(s, base, SAMPLES / "bus.jpg")
            assert code == 200 and d["count"] >= 3, f"bus.jpg deveria ter >=3 pessoas: {d.get('count')}"
            print(f"bus.jpg: {d['count']} -> {d['sentence']}")
            code, d = await _upload(s, base, SAMPLES / "zidane.jpg", {"simulate_ble": True})
            assert code == 200 and d["count"] >= 1, "thumbnail simulado perdeu todas as pessoas"
            print(f"zidane (thumb BLE simulado): {d['count']}")

            # entrada inválida
            fd = aiohttp.FormData()
            fd.add_field("image", b"nao-e-imagem", filename="x.jpg", content_type="image/jpeg")
            async with s.post(f"{base}/api/analyze", data=fd) as r:
                assert r.status == 400, f"lixo deveria dar 400, veio {r.status}"

            # histórico + desconexão
            async with s.get(f"{base}/api/state") as r:
                st = await r.json()
            assert len(st["history"]) >= 3
            code, _ = await _post_json(s, f"{base}/api/disconnect")
            assert code == 200
            async with s.get(f"{base}/api/state") as r:
                assert (await r.json())["connected"] is False
    finally:
        await runner.cleanup()
    print("E2E OK")


def test_e2e():
    asyncio.run(run())


if __name__ == "__main__":
    asyncio.run(run())
