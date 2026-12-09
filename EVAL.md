# Avaliação: contagem de pessoas no thumbnail BLE

**Pergunta:** qual pré-processamento melhora a contagem de pessoas no thumbnail que os óculos mandam por BLE (~1–2 KB)?

## Montagem

- **Thumbnail simulado:** cada foto é reduzida para 128 px no lado maior e salva em JPEG qualidade 30 (mediana de ~2,3 KB). A variante `tiny_dark` aplica gamma 2,2, perde 20% de brilho e recebe ruído gaussiano σ=4, para simular ambiente interno ou foto subexposta.
- **Penn-Fudan (teste principal):** 170 imagens e 423 pedestres anotados, incluindo os pequenos e os ocluídos. O YOLO **nunca** viu essas imagens no treino.
- **coco128 (checagem secundária):** 128 imagens e 254 pessoas. É parte do treino do COCO e tem muita pessoa minúscula que some em 128 px. Por isso o recall é baixo para qualquer método.
- **Limiar:** fixo em 0.25 para todas as configurações, sem ajuste no conjunto de teste. Na 1ª rodada, um limiar escolhido no coco128 (0.10) não generalizou para o Penn-Fudan, então adotei o limiar fixo.
- **Métricas:** MAE da contagem (|previsto − real| por imagem), % de imagens com contagem exata, e recall/precisão das caixas com IoU ≥ 0.5.

## Resultado (Penn-Fudan, limiar 0.25)

| Configuração | MAE claro | MAE escuro | Acerto exato (claro/escuro) | Recall (claro/escuro) | Latência* |
|---|---|---|---|---|---|
| Baseline: sem pré, modelo 320 | 0.541 | 0.771 | 61% / 54% | 0.81 / 0.69 | 18.6 ms |
| **Bilateral + modelo 256 (padrão)** | **0.459** | **0.476** | **66% / 64%** | **0.90 / 0.84** | **12.6 ms** |
| Bilateral + 256 + TTA (espelho) | 0.559 | 0.500 | 62% / 64% | 0.92 / 0.85 | 21.6 ms |
| Bilateral + modelo 320 | 0.506 | 0.529 | 64% / 61% | 0.87 / 0.82 | – |
| NLM (denoise forte) + 256 | 0.506 | 0.653 | 64% / 58% | 0.87 / 0.75 | – |

\* Mediana por thumbnail, com o modelo já carregado, numa CPU de 2 núcleos da nuvem. Num PC comum deve ser mais rápido.

**Ganho do padrão no MAE médio do Penn-Fudan: 0.656 → 0.468 (−29%).** A precisão não cai: 0.85 → 0.87 no claro e 0.84 → 0.86 no escuro.

## O que não funcionou (e por quê)

- **Ampliar para 640 / Lanczos / nitidez:** piora em tudo. Ampliar não cria informação e realça os blocos de JPEG, que o modelo confunde com borda.
- **Gamma automático:** no escuro, piora (MAE 0.53 → 0.76 junto com o bilateral), porque amplifica o ruído.
- **CLAHE:** fica neutro ou piora um pouco.
- **TTA (espelhar e somar):** aumenta o recall mas perde precisão, e o ganho no MAE não compensa dobrar a inferência. Ficou como opção na interface.
- **Modelo maior (416/640) em imagem minúscula:** piora. O modelo 256 casa melhor com a escala de uma pessoa num thumbnail de 128 px.

## Limitações

- O thumbnail é **simulado**. A resolução e a compressão reais do AIMB-S1 podem ser outras, e isso só se confirma com a primeira captura (a interface salva tudo em `captures/`). Vale reavaliar com fotos reais rotuladas à mão.
- Em multidão (pessoas pequenas ou sobrepostas) o erro cresce em qualquer configuração. Para isso, use a foto full-res via Wi-Fi.

## Reproduzir

```bash
pip install -r requirements.txt
# dados: coco128 (github.com/ultralytics/assets releases) e Penn-Fudan (cis.upenn.edu/~jshi/ped_html)
# extraia em data/coco128_x/coco128 e data/pennfudan_repo
python eval/eval2.py coco tiny tiny_dark && python eval/eval2.py penn tiny tiny_dark
python eval/eval3.py && python eval/eval2.py report
```
