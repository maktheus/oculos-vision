"""python tests/test_balanceamento.py"""
import itertools
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "balanceamento"))
import balancear as B


def valido(linha, postos, ciclo):
    ordem = [i for p in postos for i in p]
    assert sorted(ordem) == list(range(linha.n)), "tarefa faltando ou repetida"
    onde = {i: k for k, p in enumerate(postos) for i in p}
    for i in range(linha.n):
        assert all(onde[j] <= onde[i] for j in range(linha.n) if linha.pred[i] >> j & 1), "precedencia"
    assert all(sum(linha.t[i] for i in p) <= ciclo for p in postos), "estourou o ciclo"


def bruta(linha, ciclo):
    melhor = linha.n
    for ordem in itertools.permutations(range(linha.n)):
        feito, postos, carga, ok = 0, 1, 0, True
        for i in ordem:
            if linha.pred[i] & feito != linha.pred[i]:
                ok = False
                break
            if carga + linha.t[i] > ciclo:
                postos, carga = postos + 1, 0
            carga += linha.t[i]
            feito |= 1 << i
        if ok:
            melhor = min(melhor, postos)
    return melhor


rng = random.Random(7)
for caso in range(150):
    n = rng.randint(2, 7)
    antes = [{j for j in range(i) if rng.random() < 0.25} for i in range(n)]
    linha = B.Linha([str(i) for i in range(n)], [rng.randint(1, 9) for _ in range(n)], antes)
    ciclo = rng.randint(max(linha.t), 20)
    otimo = bruta(linha, ciclo)
    for nome, f in B.METODOS.items():
        postos, provado = f(linha, ciclo, geracoes=10, iteracoes=10, pop=12, ants=8)
        valido(linha, postos, ciclo)
        assert len(postos) >= otimo, (caso, nome, "melhor que o otimo?")
        if nome == "exato":
            assert provado and len(postos) == otimo, (caso, len(postos), otimo)
    # SALBP-2 exato contra varredura
    m = rng.randint(1, n)
    esperado = next(c for c in range(max(linha.t), sum(linha.t) + 1) if bruta(linha, c) <= m)
    postos, _ = B.menor_ciclo(linha, m, "exato")
    assert max(sum(linha.t[i] for i in p) for p in postos) == esperado, (caso, "ciclo")

r = B.analisar({"A": [10, 11, 9, 10], "B": [29, 31, 33, 30]}, 30)
assert r[0]["posto"] == "B" and r[0]["acima"] == 0.5
for ruim in ([{1}, {0}], [set(), {1}]):
    try:
        B.Linha(["a", "b"], [1, 1], ruim)
        raise AssertionError("aceitou ciclo na precedencia")
    except ValueError:
        pass
print("OK")
