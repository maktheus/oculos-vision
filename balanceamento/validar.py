"""Compara os quatro metodos com os otimos publicados (SALBP-1, Scholl).  python balanceamento/validar.py"""
import collections
import csv
import time

import balancear as B
import dados as D

grafos, casos = D.salbp()
res = collections.defaultdict(lambda: [0, 0, 0, 0.0])      # casos, igual ao otimo, gap somado, tempo
linhas = []
for nome, c, otimo in casos:
    linha = D.linha_salbp(grafos, nome)
    if linha.n > 45 or max(linha.t) > c:
        continue
    for metodo, f in B.METODOS.items():
        t0 = time.time()
        postos, provado = f(linha, c, limite=60_000, geracoes=60, iteracoes=60)
        dt = time.time() - t0
        assert len(postos) >= otimo, (nome, c, metodo, len(postos), otimo)
        r = res[metodo]
        r[0] += 1
        r[1] += len(postos) == otimo
        r[2] += len(postos) - otimo
        r[3] += dt
        linhas.append((nome, linha.n, c, otimo, metodo, len(postos), round(dt, 3), provado))
with open(D.RAIZ / "salbp" / "validacao.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["instancia", "tarefas", "ciclo", "otimo", "metodo", "postos", "segundos", "provado"])
    w.writerows(linhas)
print(f"casos publicados lidos: {len(casos)} | testados (ate 45 tarefas): {res['rpw'][0]}")
for m, (n, ig, gap, t) in res.items():
    print(f"{m:<9} otimo em {ig}/{n} ({ig / n:.0%})  postos a mais (media) {gap / n:.2f}  tempo medio {t / n:.2f} s")
