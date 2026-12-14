# Dados públicos usados na POC

| Dado | O que é | Licença | Onde fica |
|---|---|---|---|
| [OpenPack v1.1.0](https://zenodo.org/records/11059235), `imu-with-operation-action-labels.zip` (524 MB) | embalagem real, 10 operações anotadas no tempo | CC BY-NC-SA 4.0 (**não comercial**) | `dados/openpack/` |
| [SALBP, Scholl](https://assembly-line-balancing.de/salbp/benchmark-data-sets-1993/) (79 KB) | grafos de precedência e ótimos publicados | não declarada na página | `dados/salbp/` |

Outros avaliados e não baixados: HA-ViD (CC BY-NC 4.0, vídeo de montagem), IKEA ASM (CC BY-NC 4.0, cerca de 240 GB).

Limites do OpenPack para este problema: cada pessoa faz a embalagem inteira (não há linha com vários postos), e o tempo por operação vem da anotação humana, não de medição automática nossa. A precedência usada é deduzida da ordem observada.

Tratamento: código 8200 vira nulo (8100), como na documentação do toolkit; o nulo não conta tempo; nova caixa quando "Separar itens" reaparece.

# Rodar a POC

    python balanceamento/dados.py      # gera dados/openpack/tempos.csv
    python balanceamento/servidor.py   # http://127.0.0.1:8770
    python balanceamento/validar.py    # compara com os ótimos publicados (demorado)

## Validação (SALBP-1 de Scholl, 68 casos com até 45 tarefas)
| Método | Igual ao ótimo | Tempo médio |
|---|---|---|
| Peso posicional | 45/68 (66%) | < 0,01 s |
| Exato (limite de estados; em Python) | 60/68 (88%); não provou 11 | 22 s |
| Genético | 59/68 (87%) | 0,16 s |
| Formigas | 65/68 (96%) | 0,13 s |

Vale para esta implementação, uma semente, sem ajuste de parâmetros; não generaliza. Um solver dedicado (CP-SAT, SALOME) faria o exato muito melhor.
