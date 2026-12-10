# oculos-vision: contexto para o Claude Code

MVP que conta pessoas nas fotos dos óculos AIMB-S1 (BLE, protocolo HeyCyan) e mostra o resultado numa interface web local.

## Rodar
- Windows: `iniciar.bat` (cria `.venv` e abre `http://127.0.0.1:8765`). Sem hardware: `demo_simulado.bat`.
- Manual: `python -m venv .venv`, `.venv\Scripts\activate`, `pip install -r requirements.txt`, `python run.py ui`.
- Diagnóstico BLE: `python run.py scan`, depois `python run.py probe --address <ADDR>` (salva `probe_*.json`).
- Os óculos aceitam 1 conexão BLE: o app do celular precisa estar fechado. No Windows aparecem como `AiMB-S1_XXXX`.

## Arquitetura
- `oculos_vision/protocol.py` + `glasses.py`: BLE via bleak. Comandos vão em `de5bf72a`, notificações chegam em `de5bf729`. Foto IA = `0x41` com payload `02 01 06 02 02 02`, depois espera `0x73`, depois pede `0xFD` (JPEG ~1–2 KB).
- `preprocess.py` + `people.py` + `vision.py`: bilateral → YOLO11n ONNX 256 (thumbnails) / 640 (full-res) → NMS só da classe pessoa.
- `server.py` (aiohttp) + `web/index.html`: interface. `--mock` simula os óculos.
- `board.py`: modo **Placa** (seletor "Modo" na UI, `opts.mode="board"`): chips/componentes de PCB. Usa `models/pcb_components.onnx` (YOLO treinado em PCB; não vem no repo) se existir, senão heurística OpenCV (corpos escuros retangulares → candidatos "chip"/"SMD"). Precisa de foto em resolução cheia, não do thumbnail BLE.
- Padrões medidos em `EVAL.md`. Não troque o pré-processamento sem reavaliar com `eval/`.

## Primeiros passos sugeridos com os óculos reais
1. `scan` e `probe`: confirmar se o GATT tem o serviço `de5bf728-…`. Se não tiver, o protocolo é outro (RDGlass/JieLi) e o `probe_*.json` é o ponto de partida.
2. Capturar pela interface. As fotos ficam em `captures/`: conferir a resolução real do thumbnail e testar `thumb_size` maiores.
3. Rotular algumas capturas reais e reavaliar o pré-processamento com elas.
