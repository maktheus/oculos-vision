"""Balanceamento de linha (SALBP) e analise de gargalo. So biblioteca padrao.

Tarefas (CSV):  id,nome,tempo_s,precede      (precede = ids que vem ANTES, separados por espaco)
Medicoes (CSV): posto,tempo_s                (uma linha por ciclo observado)

  python balancear.py exemplo_tarefas.csv --takt 30        minimo de postos
  python balancear.py exemplo_tarefas.csv --estacoes 4     menor tempo de ciclo
  python balancear.py --medicoes exemplo_medicoes.csv --takt 30
"""
import argparse
import csv
import math
import random
import statistics
import sys
import time

ESCALA = 10          # tempos em decimos de segundo (inteiros)


class Linha:
    def __init__(self, ids, tempos, antes):
        """ids: nomes; tempos: inteiros (decimos de s); antes: lista de conjuntos de indices."""
        self.ids, self.t, self.n = list(ids), list(tempos), len(ids)
        self.pred = [sum(1 << j for j in a) for a in antes]
        self.suc = [[j for j in range(self.n) if i in antes[j]] for i in range(self.n)]
        if any(x <= 0 for x in self.t):
            raise ValueError("todo tempo precisa ser maior que zero")
        feito = 0
        for _ in range(self.n):
            livres = [i for i in range(self.n) if not feito >> i & 1 and self.pred[i] & feito == self.pred[i]]
            if not livres:
                raise ValueError("precedencia tem ciclo")
            feito |= 1 << livres[0]

    def pesos(self):
        """Peso posicional (RPW): tempo da tarefa + tempos de todas as que dependem dela."""
        memo = {}

        def seguintes(i):
            if i not in memo:
                memo[i] = set(self.suc[i]).union(*(seguintes(j) for j in self.suc[i]))
            return memo[i]
        return [self.t[i] + sum(self.t[j] for j in seguintes(i)) for i in range(self.n)]


def decodificar(linha, ciclo, escolher):
    """Enche um posto por vez; escolher(candidatas, posto_atual) decide a proxima tarefa."""
    feito, postos, atual, carga = 0, [], [], 0
    while feito != (1 << linha.n) - 1:
        cand = [i for i in range(linha.n)
                if not feito >> i & 1 and linha.pred[i] & feito == linha.pred[i] and carga + linha.t[i] <= ciclo]
        if not cand:
            postos.append(atual)
            atual, carga = [], 0
            continue
        i = escolher(cand, len(postos))
        atual.append(i)
        carga += linha.t[i]
        feito |= 1 << i
    return postos + [atual]


def custo(linha, postos):
    """Menos postos primeiro; no empate, cargas mais parelhas."""
    return (len(postos), sum(sum(linha.t[i] for i in p) ** 2 for p in postos))


def rpw(linha, ciclo, **_):
    w = linha.pesos()
    return decodificar(linha, ciclo, lambda c, _p: max(c, key=lambda i: w[i])), None


def exato(linha, ciclo, limite=200_000, **_):
    """Busca em largura por posto sobre cargas maximais. Retorna (postos, True) se provado otimo."""
    completo = (1 << linha.n) - 1
    fronteira, pai = [0], {0: None}
    while fronteira:
        novos = []
        for feito in fronteira:
            vistos, pilha = set(), [(feito, 0)]
            while pilha:
                m, carga = pilha.pop()
                maximal = True
                for i in range(linha.n):
                    if not m >> i & 1 and linha.pred[i] & m == linha.pred[i] and carga + linha.t[i] <= ciclo:
                        maximal = False
                        prox = m | 1 << i
                        if prox not in vistos:
                            vistos.add(prox)
                            pilha.append((prox, carga + linha.t[i]))
                if len(vistos) > limite:
                    return rpw(linha, ciclo)[0], False
                if maximal and m != feito and m not in pai:
                    pai[m] = feito
                    if m == completo:
                        postos = []
                        while m:
                            ant = pai[m]
                            postos.append([i for i in range(linha.n) if (m ^ ant) >> i & 1])
                            m = ant
                        return postos[::-1], True
                    novos.append(m)
        if len(pai) > limite:
            return rpw(linha, ciclo)[0], False
        fronteira = novos
    raise ValueError("sem solucao")


def genetico(linha, ciclo, pop=40, geracoes=80, semente=1, **_):
    """Cromossomo = prioridade de cada tarefa. Torneio, cruzamento uniforme, mutacao, elitismo."""
    rng = random.Random(semente)

    def avaliar(x):
        p = decodificar(linha, ciclo, lambda c, _p: max(c, key=lambda i: x[i]))
        return custo(linha, p), x, p

    w = linha.pesos()
    seres = [avaliar([v / max(w) for v in w])]                       # comeca com o RPW
    seres += [avaliar([rng.random() for _ in range(linha.n)]) for _ in range(pop - 1)]
    for _ in range(geracoes):
        seres.sort(key=lambda s: s[0])
        filhos = seres[:2]
        while len(filhos) < pop:
            a, b = (min(rng.sample(seres, 3), key=lambda s: s[0])[1] for _ in range(2))
            f = [a[i] if rng.random() < 0.5 else b[i] for i in range(linha.n)]
            f = [rng.random() if rng.random() < 1.5 / linha.n else v for v in f]
            filhos.append(avaliar(f))
        seres = filhos
    return min(seres, key=lambda s: s[0])[2], None


def formigas(linha, ciclo, ants=20, iteracoes=80, semente=1, evap=0.1, beta=2.0, **_):
    """Feromonio em (tarefa, posto); heuristica = peso posicional; o melhor deposita."""
    rng = random.Random(semente)
    w = linha.pesos()
    tau = [[1.0] * linha.n for _ in range(linha.n)]                  # no maximo n postos
    melhor = rpw(linha, ciclo)[0]
    for _ in range(iteracoes):
        for _ in range(ants):
            def escolher(c, p):
                return rng.choices(c, [tau[i][p] * (w[i] / max(w)) ** beta for i in c])[0]
            s = decodificar(linha, ciclo, escolher)
            if custo(linha, s) < custo(linha, melhor):
                melhor = s
        for l in tau:
            for p in range(linha.n):
                l[p] = max(0.05, l[p] * (1 - evap))
        for p, posto in enumerate(melhor):
            for i in posto:
                tau[i][p] += evap * 5
    return melhor, None


METODOS = {"rpw": rpw, "exato": exato, "genetico": genetico, "formigas": formigas}


def menor_ciclo(linha, estacoes, metodo):
    """SALBP-2: busca binaria no tempo de ciclo usando o metodo de SALBP-1."""
    lo, hi = max(max(linha.t), math.ceil(sum(linha.t) / estacoes)), sum(linha.t)
    melhor, provado = [list(range(linha.n))], True
    melhor = METODOS[metodo](linha, hi)[0]
    while lo <= hi:
        meio = (lo + hi) // 2
        postos, ok = METODOS[metodo](linha, meio)
        if len(postos) <= estacoes:
            melhor, hi = postos, meio - 1
        else:
            lo = meio + 1
            provado = provado and ok is not False
    return melhor, provado if metodo == "exato" else None


def analisar(medicoes, takt):
    """{posto: [tempos_s]} -> lista ordenada do pior para o melhor posto."""
    out = []
    for posto, v in medicoes.items():
        media = statistics.fmean(v)
        dp = statistics.stdev(v) if len(v) > 1 else 0.0
        p95 = sorted(v)[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)]
        cpu = (takt - media) / (3 * dp) if dp else None
        assim = sum((x - media) ** 3 for x in v) / len(v) / dp ** 3 if dp else 0.0
        out.append(dict(posto=posto, n=len(v), media=media, dp=dp, p95=p95, cpu=cpu, assimetria=assim,
                        acima=sum(x > takt for x in v) / len(v)))
    return sorted(out, key=lambda r: (-r["p95"], -r["media"]))


def ler_tarefas(caminho):
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = [r["id"].strip() for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("id repetido")
    idx = {k: i for i, k in enumerate(ids)}
    antes = [{idx[p] for p in (r["precede"] or "").split()} for r in rows]
    return Linha(ids, [round(float(r["tempo_s"].replace(",", ".")) * ESCALA) for r in rows], antes)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tarefas", nargs="?")
    ap.add_argument("--takt", type=float)
    ap.add_argument("--estacoes", type=int)
    ap.add_argument("--medicoes")
    a = ap.parse_args(argv)

    if a.medicoes:
        if not a.takt:
            ap.error("--medicoes precisa de --takt")
        med = {}
        with open(a.medicoes, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                med.setdefault(r["posto"], []).append(float(r["tempo_s"].replace(",", ".")))
        print(f"takt {a.takt:g} s\nposto      n  media    P95    Cpu  acima_takt")
        res = analisar(med, a.takt)
        for r in res:
            cpu = "  -  " if r["cpu"] is None else f"{r['cpu']:5.2f}"
            aviso = "  (poucos ciclos)" if r["n"] < 30 else ""
            aviso += "  (assimetrico: olhe o P95, nao o Cpu)" if abs(r["assimetria"]) > 1 else ""
            print(f"{r['posto']:<8}{r['n']:4d} {r['media']:6.1f} {r['p95']:6.1f}  {cpu}  {r['acima']:8.0%}{aviso}")
        g = res[0]
        print(f"\nGargalo pelo P95: {g['posto']}" + (" (estoura o takt)" if g["p95"] > a.takt else " (ainda cabe no takt)"))
        return 0

    if not a.tarefas or bool(a.takt) == bool(a.estacoes):
        ap.error("informe o CSV de tarefas e --takt OU --estacoes")
    linha = ler_tarefas(a.tarefas)
    if a.takt and max(linha.t) > round(a.takt * ESCALA):
        print(f"Impossivel: ha tarefa de {max(linha.t) / ESCALA:g} s, maior que o takt. Divida a tarefa.")
        return 1
    for nome, f in METODOS.items():
        t0 = time.time()
        postos, ok = f(linha, round(a.takt * ESCALA)) if a.takt else menor_ciclo(linha, a.estacoes, nome)
        cargas = [sum(linha.t[i] for i in p) / ESCALA for p in postos]
        ef = sum(linha.t) / ESCALA / (len(cargas) * max(cargas))
        selo = {True: " (otimo provado)", False: " (NAO provado: grande demais, usou RPW)", None: ""}[ok]
        print(f"\n{nome}: {len(postos)} postos, ciclo {max(cargas):g} s, eficiencia {ef:.0%}, {time.time() - t0:.2f} s{selo}")
        for k, (p, c) in enumerate(zip(postos, cargas), 1):
            print(f"  posto {k}: {c:5.1f} s  {' '.join(linha.ids[i] for i in p)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
