"""Regras da POC, sem servidor web: usadas pelo servidor.py e, no GitHub Pages, pelo navegador (Pyodide)."""
import collections
import csv
import io
import itertools
import json
import statistics
import urllib.parse

import balancear as B
import dados as D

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


def openpack(q):
    if not D.TEMPOS.exists():
        raise ValueError("Rode antes: python balanceamento/dados.py")
    takt = float(q.get("takt", 30))
    todos = D.ler_tempos()
    op = q.get("operador", "")
    sel = [x for x in todos if not op or x["operador"] == op]
    if not sel:
        raise ValueError("operador sem dados")
    caixas = collections.defaultdict(float)
    for x in sel:
        caixas[(x["operador"], x["sessao"], x["caixa"])] += x["tempo_s"]
    linhas = resumo([(x["operacao"], x["tempo_s"]) for x in sel], takt)
    for r in linhas:
        r["nome"] = D.OPERACOES[r["posto"]]
    tot = sorted(caixas.values())
    prec = precedencia(todos)
    tarefas = [{"id": str(o), "nome": D.OPERACOES[o],
                "tempo_s": round(statistics.median([x["tempo_s"] for x in sel if x["operacao"] == o]), 1),
                "precede": " ".join(str(a) for a in prec[o])} for o in sorted({x["operacao"] for x in sel})]
    return {"operadores": sorted({x["operador"] for x in todos}), "caixas": len(tot),
            "caixa_mediana": statistics.median(tot), "caixa_p95": tot[int(0.95 * (len(tot) - 1))],
            "operacoes": linhas, "por_operador": resumo([(k[0], v) for k, v in caixas.items()], takt), "tarefas": tarefas}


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


def balancear(d):
    takt, est = float(d.get("takt") or 0), int(d.get("estacoes") or 0)
    if (takt > 0) == (est > 0):
        raise ValueError("informe o takt OU o numero de postos")
    linha = montar(d.get("tarefas"))
    if takt and max(linha.t) > round(takt * B.ESCALA):
        raise ValueError(f"ha tarefa de {max(linha.t) / B.ESCALA:g} s, maior que o takt: divida a tarefa ou aumente o takt")
    return {"resultados": calcular(linha, takt, est, B.ESCALA)}


def salbp(q):
    if not D.SALBP.exists():
        raise ValueError("falta o arquivo SALBP-data-sets.zip")
    grafos, casos = D.salbp()
    lista = [{"nome": n, "c": c, "otimo": o, "tarefas": len(grafos[n][0])} for n, c, o in casos if len(grafos[n][0]) <= 60]
    if not q.get("nome"):
        return {"casos": lista}
    c = int(q["c"])
    caso = next((x for x in lista if x["nome"] == q["nome"] and x["c"] == c), None)
    if not caso:
        raise ValueError("caso nao encontrado")
    return {"otimo": caso["otimo"], "resultados": calcular(D.linha_salbp(grafos, q["nome"]), c, 0, 1)}


def medicoes(d):
    try:
        takt = float(d["takt"])
        rows = list(csv.DictReader(io.StringIO(d["csv"].strip())))
        return {"linhas": resumo([(r["posto"].strip(), float(r["tempo_s"].replace(",", "."))) for r in rows], takt)}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"CSV precisa das colunas posto,tempo_s e de um takt ({e})")


ROTAS = {"/api/openpack": openpack, "/api/balancear": balancear, "/api/salbp": salbp, "/api/medicoes": medicoes}


def api(url, corpo=None):
    """Entrada usada no navegador: devolve JSON {ok, dados|erro}."""
    u = urllib.parse.urlsplit(url)
    arg = json.loads(corpo) if corpo else dict(urllib.parse.parse_qsl(u.query))
    try:
        return json.dumps({"ok": True, "dados": ROTAS[u.path](arg)})
    except (ValueError, KeyError, TypeError) as e:
        return json.dumps({"ok": False, "erro": str(e)})
