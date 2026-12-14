"""POC: gargalo e balanceamento.  python balanceamento/servidor.py  ->  http://127.0.0.1:8770"""
import asyncio
import pathlib

from aiohttp import web

import nucleo as N

WEB = pathlib.Path(__file__).parent / "web"


async def api(req):
    try:
        arg = await req.json() if req.method == "POST" else dict(req.query)
        return web.json_response(await asyncio.to_thread(N.ROTAS[req.path], arg))
    except (ValueError, KeyError, TypeError) as e:
        return web.json_response({"erro": str(e)}, status=400)


def app():
    a = web.Application()
    a.add_routes([web.get("/", lambda r: web.FileResponse(WEB / "index.html")),
                  web.get("/animacao", lambda r: web.FileResponse(WEB / "animacao.html"))])
    a.add_routes([web.get("/api/openpack", api), web.get("/api/salbp", api),
                  web.post("/api/balancear", api), web.post("/api/medicoes", api)])
    return a


if __name__ == "__main__":
    web.run_app(app(), host="127.0.0.1", port=8770)
