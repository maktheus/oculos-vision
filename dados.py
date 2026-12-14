"""Le os dados publicos sem extrair os zips para o disco.

  python balanceamento/dados.py      gera dados/openpack/tempos.csv
"""
import csv
import io
import pathlib
import re
import zipfile
import xml.etree.ElementTree as ET

import balancear as B

RAIZ = pathlib.Path(__file__).resolve().parents[1] / "dados"
OPENPACK = RAIZ / "openpack" / "imu-ops.zip"
TEMPOS = RAIZ / "openpack" / "tempos.csv"
SALBP = RAIZ / "salbp" / "SALBP-data-sets.zip"
# openpack-toolkit, configs/dataset/annotation/openpack-operations.yaml
OPERACOES = {100: "Separar itens", 200: "Reposicionar etiqueta do item", 300: "Montar caixa", 400: "Colocar itens",
             500: "Fechar caixa", 600: "Colar etiqueta da caixa", 700: "Ler etiqueta", 800: "Colar etiqueta de envio",
             900: "Colocar na mesa de tras", 1000: "Preencher pedido"}
NULO = 8100


def segmentos(linhas):
    """(timestamp_ms, operacao) em ordem -> [(operacao, inicio_ms, fim_ms)] de trechos contiguos."""
    out = []
    for ts, op in linhas:
        if out and out[-1][0] == op:
            out[-1][2] = ts
        else:
            if out:
                out[-1][2] = ts
            out.append([op, ts, ts])
    return out


def caixas(segs):
    """Uma caixa nova comeca quando volta 'Separar itens' depois de outra operacao. Nulo fica de fora."""
    boxes, atual, ultimo = [], {}, None
    for op, ini, fim in segs:
        if op == NULO:
            continue
        if op == 100 and ultimo not in (None, 100) and 100 in atual:
            boxes.append(atual)
            atual = {}
        atual[op] = atual.get(op, 0.0) + (fim - ini) / 1000
        ultimo = op
    if atual:
        boxes.append(atual)
    return boxes


def extrair_openpack():
    saida = []
    with zipfile.ZipFile(OPENPACK) as z:
        for nome in sorted(z.namelist()):
            m = re.search(r"(U\d+)-(S\d+)\.csv$", nome)
            if not m:
                continue
            with z.open(nome) as f:
                r = csv.reader(io.TextIOWrapper(f, "utf-8"))
                h = next(r)
                it, io_ = h.index("timestamp"), h.index("operation")
                segs = segmentos((int(x[it]), NULO if x[io_] == "8200" else int(x[io_])) for x in r)
            for k, caixa in enumerate(caixas(segs), 1):
                for op, seg in caixa.items():
                    saida.append((m[1], m[2], k, op, round(seg, 2)))
    with open(TEMPOS, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["operador", "sessao", "caixa", "operacao", "tempo_s"])
        w.writerows(saida)
    return saida


def ler_tempos():
    with open(TEMPOS, encoding="utf-8") as f:
        return [dict(operador=r["operador"], sessao=r["sessao"], caixa=int(r["caixa"]),
                     operacao=int(r["operacao"]), tempo_s=float(r["tempo_s"])) for r in csv.DictReader(f)]


def _planilha(z):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(z.read("SALBP data sets.xlsx"))) as x:
        textos = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in ET.fromstring(x.read("xl/sharedStrings.xml"))]
        for row in ET.fromstring(x.read("xl/worksheets/sheet2.xml")).iter(ns + "row"):
            cel = {}
            for c in row.findall(ns + "c"):
                v = c.find(ns + "v")
                if v is not None:
                    cel[re.sub(r"\d", "", c.get("r"))] = textos[int(v.text)] if c.get("t") == "s" else v.text
            yield cel


def salbp():
    """-> (grafos {nome: (tempos, antes)}, casos [(nome, c, m_otimo)])  SALBP-1 de Scholl."""
    with zipfile.ZipFile(SALBP) as z:
        grafos = {}
        for n in z.namelist():
            if not n.upper().endswith(".IN2"):
                continue
            t = z.read(n).decode("latin-1").split()
            q = int(t[0])
            antes = [set() for _ in range(q)]
            for rel in t[q + 1:]:
                i, j = (int(v) for v in rel.split(","))
                if i < 0:
                    break
                antes[j - 1].add(i - 1)
            grafos[pathlib.PurePosixPath(n).stem.upper()] = ([int(v) for v in t[1:q + 1]], antes)
        casos = []
        for cel in _planilha(z):
            nome = re.sub(r"[^A-Z0-9]", "", cel.get("A", "").upper())
            chave = next((g for g in grafos if re.sub(r"[^A-Z0-9]", "", g) == nome[:len(g)] and len(nome) == len(re.sub(r"[^A-Z0-9]", "", g))), None)
            if chave is None:
                chave = next((g for g in grafos if len(nome) >= 5 and nome.startswith(re.sub(r"[^A-Z0-9]", "", g)[:8])), None)
            if chave and re.fullmatch(r"\d+", cel.get("B", "")) and re.fullmatch(r"\d+", cel.get("C", "")):
                casos.append((chave, int(cel["B"]), int(cel["C"])))
    return grafos, casos


def linha_salbp(grafos, nome):
    tempos, antes = grafos[nome]
    return B.Linha([str(i + 1) for i in range(len(tempos))], tempos, antes)


if __name__ == "__main__":
    s = extrair_openpack()
    print(len(s), "registros;", len({(a, b, c) for a, b, c, *_ in s}), "caixas;", len({a for a, *_ in s}), "operadores")
