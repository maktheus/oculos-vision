"""POC: gargalo e balanceamento.  python balanceamento/servidor.py  ->  http://127.0.0.1:8770"""
import asyncio
import collections
import csv
import io
import itertools
import pathlib
import statistics

from aiohttp import web

import balancear as B
import dados as D

AQUI = pathlib.Path(__file__).parent
MAX_TAREFAS = 300


def resumo(tempos, takt):
    med = collections.defaultdict(list)
    for chave, v in tempos:
        med[chave].append(v)
    out = B.analisar(med, takt)
    for r in out:
        r["mediana"] = statistics.median(med[r["posto"]])
    return out


def precedencia(registros, limiar=0.95):
    """A precede B se, nas caixas com as duas, A aparece antes em >= limiar. Reducao transitiva."""
    ordem = collections.defaultdict(list)
    for x in registros:                                  # o CSV preserva a ordem de 1a ocorrencia
        ordem[(x["operador"], x["sessao"], x["caixa"])].append(x["operacao"])
    antes, junto = collections.Counter(), collections.Counter()
    for seq in ordem.values():
        for a, b in itertools.combinations(seq, 2):
            antes[a, b] += 1
            junto[frozenset((a, b))] += 1
    ops = sorted({x["operacao"] for x in registros})
    arcos = {(a, b) for a in ops for b in ops
             if a != b and junto[frozenset((a, b))] and antes[a, b] / junto[frozenset((a, b))] >= limiar}

    diretos = {(a, b) for a, b in arcos if not any((a, m) in arcos and (m, b) in arcos for m in ops)}
    return {b: sorted(a for a, x in diretos if x == b) for b in ops}


def erro(msg):
    return web.json_response({"erro": msg}, status=400)


async def openpack(req):
    if not D.TEMPOS.exists():
        return erro("Rode antes: python balanceamento/dados.py")
    takt = float(req.query.get("takt", 30))
    todos = D.ler_tempos()
    op = req.query.get("operador", "")
    sel = [x for x in todos if not op or x["operador"] == op]
    if not sel:
        return erro("operador sem dados")
    caixas = collections.defaultdict(float)
    for x in sel:
        caixas[(x["operador"], x["sessao"], x["caixa"])] += x["tempo_s"]
    linhas = resumo([(x["operacao"], x["tempo_s"]) for x in sel], takt)
    for r in linhas:
        r["nome"] = D.OPERACOES[r["posto"]]
    tot = sorted(caixas.values())
    por_op = resumo([(k[0], v) for k, v in caixas.items()], takt)
    prec = precedencia(todos)
    tarefas = [{"id": str(o), "nome": D.OPERACOES[o],
                "tempo_s": round(statistics.median([x["tempo_s"] for x in sel if x["operacao"] == o]), 1),
                "precede": " ".join(str(a) for a in prec[o])} for o in sorted({x["operacao"] for x in sel})]
    return web.json_response({"operadores": sorted({x["operador"] for x in todos}), "caixas": len(tot),
                              "caixa_mediana": statistics.median(tot), "caixa_p95": tot[int(0.95 * (len(tot) - 1))],
                              "operacoes": linhas, "por_operador": por_op, "tarefas": tarefas})


def montar(tarefas):
    if not tarefas or len(tarefas) > MAX_TAREFAS:
        raise ValueError(f"informe de 1 a {MAX_TAREFAS} tarefas")
    ids = [str(t["id"]).strip() for t in tarefas]
    if len(set(ids)) != len(ids):
        raise ValueError("id repetido")
    idx = {k: i for i, k in enumerate(ids)}
    falta = [p for t in tarefas for p in str(t.get("precede") or "").split() if p not in idx]
    if falta:
        raise ValueError(f"precedencia cita id que nao existe: {falta[0]}")
    antes = [{idx[p] for p in str(t.get("precede") or "").split()} for t in tarefas]
    return B.Linha(ids, [round(float(str(t["tempo_s"]).replace(",", ".")) * B.ESCALA) for t in tarefas], antes)


def calcular(linha, takt, estacoes, escala):
    out = []
    for nome, f in B.METODOS.items():
        if takt:
            postos, ok = f(linha, round(takt * escala), limite=80_000)
        else:
            postos, ok = B.menor_ciclo(linha, estacoes, nome)
        cargas = [sum(linha.t[i] for i in p) / escala for p in postos]
        out.append({"metodo": nome, "provado": ok, "ciclo": max(cargas), "eficiencia": sum(cargas) / len(cargas) / max(cargas),
                    "postos": [{"carga": c, "tarefas": [linha.ids[i] for i in p]} for p, c in zip(postos, cargas)]})
    return out


async def balancear(req):
    d = await req.json()
    try:
        takt, est = float(d.get("takt") or 0), int(d.get("estacoes") or 0)
        if (takt > 0) == (est > 0):
            return erro("informe o takt OU o numero de postos")
        linha = montar(d.get("tarefas"))
        if takt and max(linha.t) > round(takt * B.ESCALA):
            return erro(f"ha tarefa de {max(linha.t) / B.ESCALA:g} s, maior que o takt: divida a tarefa ou aumente o takt")
        return web.json_response({"resultados": await asyncio.to_thread(calcular, linha, takt, est, B.ESCALA)})
    except (ValueError, KeyError, TypeError) as e:
        return erro(str(e))


async def salbp(req):
    if not D.SALBP.exists():
        return erro("falta dados/salbp/SALBP-data-sets.zip")
    grafos, casos = D.salbp()
    lista = [{"nome": n, "c": c, "otimo": o, "tarefas": len(grafos[n][0])} for n, c, o in casos if len(grafos[n][0]) <= 60]
    nome = req.query.get("nome")
    if not nome:
        return web.json_response({"casos": lista})
    c = int(req.query["c"])
    caso = next((x for x in lista if x["nome"] == nome and x["c"] == c), None)
    if not caso:
        return erro("caso nao encontrado")
    linha = D.linha_salbp(grafos, nome)
    return web.json_response({"otimo": caso["otimo"], "resultados": await asyncio.to_thread(calcular, linha, c, 0, 1)})


async def medicoes(req):
    d = await req.json()
    try:
        takt = float(d["takt"])
        rows = list(csv.DictReader(io.StringIO(d["csv"].strip())))
        return web.json_response({"linhas": resumo([(r["posto"].strip(), float(r["tempo_s"].replace(",", "."))) for r in rows], takt)})
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return erro(f"CSV precisa das colunas posto,tempo_s e de um takt ({e})")


def app():
    a = web.Application()
    a.add_routes([web.get("/", lambda r: web.FileResponse(AQUI / "web" / "index.html")), web.get("/api/openpack", openpack), web.get("/animacao", lambda r: web.FileResponse(AQUI / "web" / "animacao.html")),
                  web.post("/api/balancear", balancear), web.get("/api/salbp", salbp), web.post("/api/medicoes", medicoes)])
    return a


if __name__ == "__main__":
    web.run_app(app(), host="127.0.0.1", port=8770)
