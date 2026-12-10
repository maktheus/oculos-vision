# Guia de setup — oculos-vision

Guia único cobrindo: instalar e rodar, parear os óculos (dois protocolos),
trocar de modo (pessoas / chip em placa), e o que fazer quando algo falha.
Para a investigação técnica completa do protocolo BLE real, veja
[`investigacao_protocolo_ble.md`](investigacao_protocolo_ble.md).

## 1. Instalação

```powershell
git clone https://github.com/maktheus/oculos-vision
cd oculos-vision
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

- Rodar com os óculos reais: `python run.py ui`
- Rodar sem hardware (fotos de exemplo): `python run.py ui --mock`
- Windows: `iniciar.bat` (cria o venv e abre o navegador) ou
  `demo_simulado.bat` (modo `--mock`).
- Diagnóstico BLE isolado: `python run.py scan`, depois
  `python run.py probe --address <ADDR>` (salva `probe_*.json`).

Pré-requisitos: Python 3.10+, Bluetooth do PC ligado. O download de foto
real (protocolo RD Glass) também precisa do Windows (ver seção 3).

## 2. Pareamento (dois protocolos, detecção automática)

Os óculos AIMB-S1 vendidos hoje podem falar **dois protocolos BLE
diferentes**, dependendo do lote/firmware — o app detecta qual é
automaticamente ao conectar (`/api/connect`):

| | HeyCyan | RD Glass |
|---|---|---|
| Serviço GATT | `de5bf728-…` | `0000fa00-…` |
| Como tira a foto | comando BLE (`0x41`) | botão físico dos óculos |
| Como a foto chega | notificação BLE | Wi-Fi hotspot + FTP |
| Plataforma | qualquer | só Windows |

Fluxo de conexão, do jeito que ficou depois da revisão:

1. `scan()` — procura por `known_services`/nome. Se não achar nada na
   primeira janela (6 s), tenta de novo automaticamente com janela maior
   (9 s) e `show_all=True` antes de desistir (edge case "não achou nada",
   seção 4).
2. `connect()` tenta a conexão BLE até **3 vezes com backoff crescente**
   (1 s, 2 s) antes de desistir — pareamento BLE falha sozinho com
   frequência (rádio "acordando", adapter ocupado), então uma única
   tentativa era o ponto mais instável do fluxo original.
3. Se conectar mas o serviço/característica esperado não existir
   (`WrongProtocol`), o app desconecta, chama `probe()` de novo e tenta a
   outra família (`RDBKGlasses`) antes de reportar erro.
4. **Importante**: os óculos aceitam só 1 conexão BLE por vez. Se o app do
   celular estiver aberto, a conexão do PC falha (ou trava) — sempre
   feche o app do celular antes de usar esta interface.

Se mesmo assim não conectar, o erro final já vem com essa dica embutida
("Feche o app do celular...").

## 3. Modo de detecção (feature flag)

A UI tem um seletor **Pessoas / Chip em placa** na seção "Modo de
detecção". Ele chama `POST /api/mode {"mode": "people"|"chip"}` e troca,
em tempo real, qual modelo/lógica de contagem é usada em
`/api/capture` e `/api/analyze` — sem precisar reiniciar o servidor.

- **Pessoas** (padrão): o pipeline original (YOLO11n COCO, classe
  `person`, pré-processamento bilateral avaliado em `EVAL.md`).
- **Chip em placa**: pensado para inspeção de PCB (contar/localizar
  componentes — ICs, capacitores, resistores, conectores — numa foto da
  placa). Reaproveita o mesmo pipeline
  (`preprocess → Detector → NMS`, ver [`chips.py`](../oculos_vision/chips.py)),
  mas com um modelo ONNX diferente (`models/pcb_<imgsz>.onnx`).

### 3.1 Esse modo já funciona "pronto"?

A infraestrutura sim (feature flag, endpoint, pipeline, UI, mensagens de
erro). O **modelo treinado não vem no repositório** — sem ele, trocar
para "Chip em placa" responde `409` com uma mensagem clara em vez de
travar ou dar resultado errado:

```
Modo 'chip' ainda não tem modelo treinado em models/pcb_*.onnx.
```

Para ativar de verdade, exporte um modelo YOLO (mesmo formato do
`yolo11n_*.onnx` já usado: entrada 1×3×H×W, saída `(1, 4+classes, N)`,
metadado `names` com o dict de classes) para `models/pcb_256.onnx` e/ou
`models/pcb_640.onnx`.

### 3.2 Literatura e datasets abertos levantados (ponto de partida)

Revisão rápida do que existe publicamente para treinar detecção de
componentes/chips em PCB (dezembro/2026):

- **[PCB Component Detection Consolidated Dataset (Kaggle)](https://www.kaggle.com/datasets/aryanstein/pcb-component-detection-consolidated-dataset)**
  — Apache 2.0, já junta várias fontes rotuladas em formato YOLO. Melhor
  ponto de partida único.
- **[pcb-component-detection-yolo26 (GitHub, ParsaVictor)](https://github.com/ParsaVictor/pcb-component-detection-yolo26)**
  — opção mais completa fim-a-fim: localizador 1-classe (mAP50 0.81) +
  classificador de 13 tipos (IC em 0.83) em placas de resolução cheia
  (tiled), 108k anotações, pesos e notebooks Colab inclusos, dataset CC
  BY 4.0 no Roboflow Universe. Candidato natural a exportar direto para
  `models/pcb_*.onnx`.
- **[PCB components Object Detection (Roboflow, Univ. de Coimbra)](https://universe.roboflow.com/university-of-coimbra/yolo-v7)**
  — CC BY 4.0, 56 imagens, classes capacitor/connector/IC/LED/resistor.
  Pequeno, bom para teste rápido/fine-tune.
- **[pcb-object-detection-dataset (Hugging Face)](https://huggingface.co/datasets/Arshia82sbn/pcb-object-detection-dataset)**
  — 21 classes de componentes, caixas em formato YOLO, pensado p/ YOLOv8.
- Para **defeito** (não componente) em PCB, caso vire um requisito depois:
  **HRIPCB** (Universidade de Pequim) e **PCB-Metal** aparecem na
  literatura recente (ex.: *SME-YOLO*, arXiv 2601.11402; *UniPCB*, arXiv
  2601.19222) como benchmarks padrão.

Recomendação prática: começar pelo dataset consolidado do Kaggle ou pelo
YOLO26 (já tem pesos prontos) para ter algo funcionando rápido, e só
cair para fine-tuning com os datasets menores (Roboflow/HF) se as classes
não baterem com o caso de uso real (fotos de baixa resolução vindas da
câmera dos óculos, ~128–640 px, iluminação variável).

Nenhum desses datasets/pesos foi baixado ou commitado neste repositório
— isso é trabalho futuro, fora do escopo desta sessão.

## 4. Edge cases tratados

| Situação | O que acontece agora |
|---|---|
| **Scan não acha nada** | `api_scan` tenta de novo automaticamente com janela maior antes de devolver a lista vazia; a resposta vem com `hint` explicando o que checar (Bluetooth do PC, óculos ligado, app do celular fechado). |
| **Conexão BLE falha** | até 3 tentativas com backoff antes de reportar erro; mensagem final já sugere a causa mais comum (app do celular aberto). |
| **Protocolo não reconhecido** | detecta `WrongProtocol`, tenta a outra família automaticamente antes de desistir. |
| **Captura não chega (BLE sem resposta / "não recebeu a msg")** | `api_capture` tenta a captura uma segunda vez automaticamente antes de devolver `504`; a resposta final informa quantas tentativas (`retries`) foram feitas. |
| **Foto sem nenhuma pessoa** | `count=0`, frase "Nenhuma pessoa na foto." — não é tratado como erro. |
| **Foto sem nenhum componente (modo chip)** | mesma ideia: `count=0`, frase "Nenhum componente detectado na placa." |
| **Modo "chip" sem modelo treinado** | `POST /api/mode` recusa a troca com `409` e explica o que falta (ver 3.1), em vez de deixar a UI num estado inconsistente. |
| **Imagem corrompida/inválida enviada por upload** | `decode()` levanta `ValueError`, `/api/analyze` devolve `400` com mensagem clara. |

## 5. GitHub CLI (`gh`)

Se `gh` não estiver instalado: `winget install GitHub.cli` (Windows) e
depois `gh auth login`. Neste ambiente de desenvolvimento o `gh` já
estava instalado e autenticado (`gh auth status`); nada a fazer aqui além
de confirmar antes de usar `gh pr create`, `gh issue ...` etc.
