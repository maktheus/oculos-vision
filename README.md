# oculos-vision

Óculos **AIMB-S1** (JL7018F + Allwinner V821, protocolo BLE estilo HeyCyan) → foto IA via BLE → pré-processamento → **YOLO11n ONNX** → **quantas pessoas tem na foto**, em PT-BR, com interface web local.

![Interface](docs/interface.png)

## Rodar no Windows (2 cliques)

1. Instale o Python 3.10+ (marque *Add to PATH*).
2. **Feche o app do celular** dos óculos: eles aceitam uma conexão BLE por vez. O pareamento de áudio no Windows pode continuar.
3. Dê dois cliques em **`iniciar.bat`**. Na primeira vez ele cria o `.venv` e instala as dependências (~60 MB, sem PyTorch). O navegador abre em `http://127.0.0.1:8765`.
4. **Procurar óculos → Conectar → `Espaço` captura.**

Sem os óculos à mão, use `demo_simulado.bat`: ele roda os óculos falsos com fotos de exemplo.

### Pelo terminal / Claude Code

```bash
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run.py ui                 # interface (BLE real)
python run.py ui --mock          # interface com óculos simulado
python run.py scan               # lista dispositivos BLE e marca os óculos
python run.py probe --address XX:XX:XX:XX:XX:XX   # dump GATT + família do protocolo
python run.py analyze foto.jpg --save out/        # só visão, em arquivos
```

## Interface

- **Óculos:** procurar, conectar, bateria, bipar. Se o GATT não for HeyCyan, mostra o dump dos serviços.
- **Captura:** botão ou `Espaço`, modo automático a cada N s, e upload ou arrastar foto para testar sem os óculos.
- **Resultado:** contagem grande, frase ("Duas pessoas na foto: uma à esquerda e uma no centro."), contagem **sem** pré-processamento ao lado, imagens original / pré-processada / detecções, e tempos (foto, BLE, pré, inferência, total).
- **Ajustes:** pré-processamento on/off, TTA, confiança mínima, voz pt-BR (sai nos óculos se pareados como fone), e "upload como thumbnail BLE".
- Cada captura é salva em `captures/` (útil para reavaliar com fotos reais).

## Pré-processamento (medido, não chutado)

Padrão: **filtro bilateral + modelo 256**. No Penn-Fudan com thumbnails de ~2 KB (dataset que o modelo nunca viu), o **erro de contagem cai 29%** e o recall sobe de 0.75 para 0.87, **e ainda fica mais rápido** que o baseline (12.6 ms contra 18.6 ms). Detalhes, o que não funcionou e como reproduzir: [EVAL.md](EVAL.md).

## Estrutura

```
oculos_vision/
  protocol.py    framing BLE (0xBC, CRC16/MODBUS), comandos de foto IA/thumbnail
  glasses.py     bleak: scan, probe, cliente HeyCyan, captura de thumbnail
  preprocess.py  bilateral / nlm / gamma / clahe / upscale / sharpen (configurável)
  people.py      contagem de pessoas (NMS só da classe pessoa, TTA opcional)
  vision.py      YOLO11n via onnxruntime (sem torch)
  describe.py    frase PT-BR dos demais objetos
  server.py      API aiohttp + óculos simulado
  web/index.html interface
models/          yolo11n_{256,320,640}.onnx
eval/            scripts de avaliação + resultados
```

## Notas

- O protocolo BLE foi reimplementado a partir das notas públicas do [pepebot-space/nisaetus](https://github.com/pepebot-space/nisaetus) (MIT). Os serviços esperados são `de5bf728…` (comandos) e `6e40fff0…`. Os óculos aparecem no Windows como `AiMB-S1_XXXX`.
- O thumbnail BLE é minúsculo. Ele conta bem pessoas em primeiro plano; para multidão, use a foto full-res via Wi-Fi (próximo passo).
- Câmera e microfone não funcionam ao mesmo tempo no modo BLE.
- Os pesos YOLO11 são da Ultralytics, sob licença **AGPL-3.0**.
- **Captura ao vivo (RD Glass):** achamos que `BKTestCamera` (comando catalogado como "só diagnóstico") na verdade tira uma foto real e a devolve pela BLE, sem botão físico e sem o Wi-Fi/FTP — ~2-3 s, contra ~4-5 s do caminho antigo. Usado automaticamente, com o Wi-Fi/FTP como rede de segurança. Detalhes em [`docs/investigacao_protocolo_ble.md`](docs/investigacao_protocolo_ble.md#10-bktestcamera-é-foto-ao-vivo-via-ble--não-é-só-diagnóstico-2026-12-10).
- A fala do resultado (`speechSynthesis`) sai no dispositivo de áudio padrão do Windows — para sair nos óculos, pareie-os com perfil de áudio completo (A2DP/"fone de ouvido", não só Hands-Free) e selecione-os como saída padrão em Configurações → Som.

## Tempo por ação, gargalo e balanceamento de linha

Site com animação 3D e resultados: https://maktheus.github.io/oculos-vision/

Revisão e dados em [docs/tempos](docs/tempos/dados_e_poc.md); código em [balanceamento](balanceamento).
