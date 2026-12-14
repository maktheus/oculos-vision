"""Monta o site do GitHub Pages a partir da POC.  python site/gerar.py <pasta_de_saida>"""
import pathlib
import shutil
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
POC = RAIZ / "balanceamento"
saida = pathlib.Path(sys.argv[1])
saida.mkdir(parents=True, exist_ok=True)

index = (POC / "web" / "index.html").read_text(encoding="utf-8")
index = index.replace('href="/animacao"', 'href="animacao.html"').replace("<main>", "<script>window.ESTATICO = true</script>\n<main>", 1)
(saida / "index.html").write_text(index, encoding="utf-8")

anim = (POC / "web" / "animacao.html").read_text(encoding="utf-8")
(saida / "animacao.html").write_text(anim.replace('<a href="/">', '<a href="index.html">'), encoding="utf-8")

for origem in (POC / "web" / "worker.js", POC / "balancear.py", POC / "dados.py", POC / "nucleo.py",
               RAIZ / "dados" / "openpack" / "tempos.csv"):
    shutil.copy(origem, saida / origem.name)
(saida / "LICENCA-DADOS.txt").write_text(
    "tempos.csv: tempos por operacao e por caixa derivados do OpenPack Dataset v1.1.0\n"
    "https://zenodo.org/records/11059235 - licenca CC BY-NC-SA 4.0 (uso nao comercial, compartilhar igual).\n"
    "https://creativecommons.org/licenses/by-nc-sa/4.0/\n", encoding="utf-8")
(saida / ".nojekyll").write_text("")
print("site em", saida)
