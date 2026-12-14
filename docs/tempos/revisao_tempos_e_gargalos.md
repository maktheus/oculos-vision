# Medir o tempo de cada ação e achar gargalos
## Revisão sistematizada em bases abertas (14/12/2026)

## 1. Método
Protocolo fixado antes da busca: [protocolo.md](protocolo.md). Bases: OpenAlex, Semantic Scholar, Crossref, DOAJ, Europe PMC. Strings e totais: `log_busca.csv`.

| Etapa | Registros |
|---|---|
| Recuperados | 3.782 |
| Únicos | 2.662 |
| Triagem automática (conceitos em título e resumo) | 1.232 |
| Conceito central no título | **391** |

Por tema: MTM 61, medição automática 29, takt/gargalo 132, genético 120, formigas 30, Cp/Cpk/CPM 19. Lista: [apendice_estudos.md](apendice_estudos.md).

**Limites:** um revisor (IA); triagem por regras; síntese a partir dos **resumos** dos mais citados e mais recentes de cada tema, não dos 391 nem de textos completos; sem avaliação formal de viés e sem meta-análise; sem Scopus, Web of Science e IEEE Xplore. Restam alguns irrelevantes na lista.

**Leitura dos termos:** "taket" = takt time; "cp/cpr" = Cp e Cpk (CPM tratado à parte). Se "cp" for *constraint programming*, ver 7.

## 2. MTM-1
Sistema de tempos predeterminados: o trabalho é decomposto em movimentos básicos (alcançar, pegar, mover, posicionar, soltar), cada um com tempo tabelado em TMU (1 TMU = 0,036 s).
- Dá o **tempo que deveria levar** (padrão), não o que levou.
- Fazer a análise é lento e exige especialista; há esforço para automatizar:
  - reconhecer movimentos MTM-1 com uma câmera RGB e redes de grafos (22.000 quadros) [doi](https://doi.org/10.1080/08839514.2021.2014191);
  - LLMs montando a análise a partir de descrição detalhada: os melhores acertaram por completo 5 e 6 de 11 cenários; exige validação humana [doi](https://doi.org/10.1080/00207543.2026.2709045);
  - RFID marcando início e fim das operações [doi](https://doi.org/10.1108/ijppm-08-2019-0404).
- Variantes mais rápidas perdem pouco: MTM-HWD ficou dentro de 5% do MTM-1 (62 postos) [doi](https://doi.org/10.1080/21693277.2019.1621785). Em realidade virtual os valores MTM-2 foram comparáveis, mas as pessoas se moveram mais devagar [doi](https://doi.org/10.1007/s00170-021-07260-7).

**Uso recomendado:** MTM-1 é caro demais para começar. Usar **MTM-2 ou MTM-UAS**, ou elementos cronometrados, e MTM-1 só em ciclos curtos e muito repetidos. A escolha entre variantes é conhecimento de área, a confirmar com um analista certificado.

## 3. Medição automática do tempo real
| Abordagem | Resultado relatado | Fonte |
|---|---|---|
| CNN classifica elemento por quadro e soma tempos | sem diferença estatística da referência (uma operação) | [doi](https://doi.org/10.32604/cmc.2022.030418) |
| Ação básica + MODAPTS | desvio de tempo observado < 10% (acurácia por mão 0,88 e 0,80) | [doi](https://doi.org/10.1080/0951192x.2024.2372281) |
| Segmentação de ações em linha real (9 atividades, 4 pessoas, 3 produtos) | CNN 1D e biLSTM melhores que Transformer com poucos dados | [doi](https://doi.org/10.3390/app14031185) |
| Duas câmeras fixas, movimento em região de interesse | F1 0,95–0,96; com oclusão a câmera superior caiu a 0,35 e a frontal manteve 0,97 | [doi](https://doi.org/10.1109/ic3ina72033.2026.11714613) |
| Ciclo por câmera RGB em inspeção de solda | melhor que linha de base YOLO, tolera oclusão | [doi](https://doi.org/10.1109/bigdata52589.2021.9671658) |
| Sensor vestível sem supervisão | proposta para tempo de ciclo | [doi](https://doi.org/10.1109/percomw.2016.7457056) |

**Conclusão:** é viável, mas a evidência é de poucas pessoas e tarefas específicas. Quase tudo usa **câmera fixa**. O ponto de vista e a oclusão decidem o resultado.

## 4. Takt time e gargalo
- **Takt** = tempo disponível ÷ demanda. Ex.: 27.000 s por turno ÷ 900 peças = 30 s.
- **Gargalo de capacidade:** estação com tempo de ciclo efetivo acima do takt. O gargalo de vazão é o que mais limita a saída, e **pode mudar** com o mix e as paradas.
- **Eficiência de balanceamento** = soma dos tempos ÷ (nº de estações × maior tempo).
- Uma revisão sistemática achou 14 métodos de detecção, por estado de fila, de processo ou ambos, operados por observação no chão de fábrica, simulação ou dados [doi](https://doi.org/10.1080/21693277.2023.2283031).
- **Bottleneck walk:** observar quem está bloqueado (gargalo adiante) ou sem peça (gargalo atrás), sem cronômetro [doi](https://doi.org/10.1007/s12159-015-0127-2). É a linha de base para validar o sistema.
- Linha manual com mix: ajustar pela habilidade do operador reduziu falso gargalo; acerto de 93,8% em um caso [doi](https://doi.org/10.62517/jiem.202603303).

**Implicação:** medir só o tempo da pessoa não basta. Registrar também **espera por peça, bloqueio, retrabalho e parada**.

## 5. Cp e Cpk (e CPM)
- Para tempo de ciclo só há limite superior: **Cpu = (takt − média) ÷ (3σ)**. Cpu < 1 indica que o posto estoura o takt com frequência; 1,33 é a meta usual.
- Cuidado: tempos de ciclo costumam ser **assimétricos**, e a fórmula supõe processo estável e normal. Verificar com carta de controle; se não for normal, usar percentil (ex.: P95 ≤ takt) ou transformar.
- A literatura achada aplica Cp/Cpk a **qualidade dimensional e peso**, quase nunca a tempo de ciclo. Essa adaptação é proposta minha, a validar.
- **CPM** (caminho crítico) serve para atividades em rede com precedência, como um projeto ou uma montagem única; em linha repetitiva, o balanceamento é a ferramenta certa. Há caso combinando CPM/PERT e balanceamento em confecção [doi](https://doi.org/10.5281/zenodo.7117843).

## 6. Balanceamento de linha
Atribuir tarefas a estações respeitando precedência. **SALBP-1:** dado o takt, minimizar estações. **SALBP-2:** dado o nº de estações, minimizar o ciclo.

### 6.1 Algoritmo genético
Uma população de soluções evolui por seleção, cruzamento e mutação.
- Muito usado em variantes difíceis: desmontagem, linhas em U e dois lados, modelo misto, tempos incertos, vários objetivos, colaboração com robô.
- Os bons resultados são quase sempre de **versões híbridas** (busca local, população dupla). Ex.: GA de população dupla melhorou a aptidão em média 3,1% [doi](https://doi.org/10.1080/00207543.2025.2473067).

### 6.2 Colônia de formigas
Soluções construídas tarefa a tarefa, guiadas por "feromônio" das boas escolhas anteriores.
- Encaixa bem com precedência, porque só constrói sequências válidas.
- ACO com busca em feixe atingiu o ótimo em 95,5% de 269 instâncias SALBP em até 360 s [doi](https://doi.org/10.1155/2018/2481435).
- Aplicações em dois lados, modelo misto, multi-operador e robótica [doi](https://doi.org/10.1016/j.cie.2016.04.001).

### 6.3 Qual é melhor?
**Não há vencedor geral.** As comparações usam instâncias, implementações e tempos diferentes, e quem propõe um método costuma vencer no próprio artigo. Num estudo de balanceamento estocástico, um método **exato** (branch, bound and remember) foi comparado com genético, formigas e outras 18 heurísticas e com modelos matemáticos [doi](https://doi.org/10.1007/s10479-023-05809-1).

## 7. Solução recomendada
**Ordem de ferramentas para balancear**
1. Heurística de peso posicional (RPW): referência em minutos.
2. **Método exato** (programação por restrições, ex.: CP-SAT, ou MILP): para dezenas de tarefas tende a resolver ao ótimo. (conhecimento de área)
3. Genético ou formigas só quando o exato não fechar: muitas tarefas, modelo misto, vários objetivos (incluindo ergonomia).

**O difícil não é o algoritmo, é o dado.** Sem tempos confiáveis por tarefa e a precedência correta, qualquer otimizador entrega um número errado.

**Sistema proposto**
```
câmera por estação → ações (início, fim) → tempo por elemento e por ciclo
   → média, P95, Cpu, esperas → comparação com o takt → gargalo
   → simulação/rebalanceamento → nova distribuição → medir de novo
```

**Sobre os óculos:** eles veem um operador e sofrem com movimento da cabeça, bateria e enquadramento. Para gargalo é preciso ver **todas as estações ao mesmo tempo**: uma câmera fixa por posto é a escolha melhor. Os óculos servem para detalhar o método no posto gargalo e orientar por voz.

## 8. Plano
| Fase | O que fazer | Passa se |
|---|---|---|
| 1. Linha de base | listar tarefas e precedência; cronometrar 30+ ciclos por posto; bottleneck walk | dados completos |
| 2. Um posto automático | câmera fixa + marcação de início/fim por região; depois segmentação de ações | erro de tempo de ciclo ≤ 5% contra anotação em vídeo |
| 3. Linha inteira | todos os postos, mesmo relógio | gargalo apontado igual ao observado |
| 4. Balanceamento | RPW, exato e, se preciso, genético e formigas nos mesmos dados | ganho confirmado em simulação |
| 5. Implantação | aplicar e medir antes e depois | menor ciclo do gargalo, sem piorar qualidade e esforço |

Testar sempre com pessoas que o modelo não viu no treino. Metas são proposta, a fechar antes de coletar.

## 9. Riscos
- Tempo medido sob observação é diferente do normal: período de habituação.
- Uso para cobrar indivíduo destrói a confiança e viola o propósito: reportar por **posto**, borrar rostos, LGPD.
- Aumentar ritmo no gargalo pode elevar o risco de LER/DORT: incluir limite ergonômico no balanceamento.

## 10. Complemento: extração dos 391 estudos e bola de neve

Extração automática por palavras no título e resumo (`extracao_completa.csv`). Indica presença do termo, não qualidade nem resultado.

- 301 dos 391 têm resumo; 90 ficaram só com o título. 165 têm PDF aberto indicado, mas os textos completos **não** foram baixados nem lidos.
- Genético (87 com resumo): 25 multiobjetivo, 19 em U ou dois lados, 16 modelo misto, 13 com incerteza; 25 citam caso industrial, 14 instâncias de referência, 7 citam método exato.
- Formigas (21): 7 modelo misto, 6 citam método exato.
- Medição automática (29): 19 com aprendizado profundo, 15 com visão, 4 com sensor vestível; só 3 citam laboratório com participantes.
- MTM (53): 17 citam caso industrial, 7 ergonomia.
- Takt e gargalo (92): 37 caso industrial, 26 simulação.

### Bola de neve (referências citadas por 6 ou mais dos estudos)
19 obras em `bola_de_neve.csv`, a maioria anterior a 2015. As que mudam o que ler primeiro:
- Classificação dos problemas de balanceamento: Boysen et al. (2007) https://doi.org/10.1016/j.ijpe.2007.02.026; Becker e Scholl (2006) https://doi.org/10.1016/j.ejor.2004.07.023
- Métodos exatos e heurísticos para SALBP: Scholl e Becker (2006) https://doi.org/10.1016/j.ejor.2004.07.022
- Detecção de gargalo móvel: https://doi.org/10.1109/wsc.2002.1166360; com dados: https://doi.org/10.1080/00207540701881860

(Citadas pelo registro bibliográfico; não li o texto delas.)

### O que ainda impede chamar de revisão completa
Scopus, Web of Science e IEEE Xplore (sem acesso), leitura de texto completo, segundo revisor e avaliação de viés.
