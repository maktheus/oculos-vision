# oculos-vision: contexto para o Claude Code

MVP que conta pessoas (ou descreve a cena) nas fotos dos óculos AIMB-S1 via BLE e mostra o resultado numa interface web local, falado em PT-BR.

## Rodar
- Windows: `iniciar.bat` (cria `.venv` e abre `http://127.0.0.1:8765`). Sem hardware: `demo_simulado.bat`.
- Manual: `python -m venv .venv`, `.venv\Scripts\activate`, `pip install -r requirements.txt`, `python run.py ui`.
- Diagnóstico BLE: `python run.py scan`, depois `python run.py probe --address <ADDR>` (salva `probe_*.json`).
- Os óculos aceitam 1 conexão BLE: o app do celular precisa estar fechado. No Windows aparecem como `AiMB-S1_XXXX`.
- Os óculos reais falam o protocolo **RD Glass** (`rdbk`, serviço `0000fa00`), não HeyCyan — `api_connect` detecta a família automaticamente e cai no `RDBKGlasses`. Ver `docs/investigacao_protocolo_ble.md` para a investigação completa.

## Arquitetura
- `protocol.py` + `glasses.py` (`HeyCyan`): família de protocolo alternativa (serviço `de5bf728`), não é a dos óculos reais testados aqui — mantida para outro hardware/lote.
- `protocol_rdbk.py` + `glasses.py` (`RDBKGlasses`): protocolo real (magic `0xED`, CRC-8). `capture_thumbnail()` tenta primeiro `capture_live()` (comando `BKTestCamera`: foto ao vivo pela própria BLE, ~2s, sem botão físico — achado em 2026-12-10, ver seção 10 da investigação) e cai para o caminho antigo Wi-Fi/FTP (`wifi_transfer.py`, liga o hotspot dos óculos e baixa por FTP, ~4-5s) se o comando não responder. `capture_live()` manda um ping leve (`BKGetBatteryInfo`) antes do `BKTestCamera` pra "acordar" a conexão BLE (sem isso a 1ª transferência quase sempre vinha truncada) e só repete o `BKTestCamera` — um **obturador real de novo**, não um reenvio — se mesmo assim vier truncado. `connect()` também pede ao Windows o intervalo de conexão BLE mais agressivo disponível (`_request_fast_connection()`, preset WinRT `throughput_optimized`) — MTU (517) e PHY (2M) já estavam no teto; isso foi o único ajuste de latência que ainda sobrava do lado do PC (ver seção 11 da investigação). ~1,9-2,2s de ponta a ponta é o piso sem mexer no firmware dos óculos.
- `preprocess.py` + `people.py` + `vision.py`: bilateral → YOLO11n ONNX 256 (thumbnails) / 640 (full-res) → NMS só da classe pessoa.
- `describe.py`: frase PT-BR dos *outros* objetos COCO detectados (não-pessoa). `server.py`/`index.html` já falam essa frase junto da contagem de pessoas (`r.sentence + r.others_sentence`), não só "N pessoas".
- `server.py` (aiohttp) + `web/index.html`: interface. `--mock` simula os óculos. Modo automático (polling a cada N s) ignora foto repetida via hash (`State.last_photo_hash`), para não narrar a mesma foto várias vezes sem apertar nada de novo.
- `board.py`: modo **Placa** (seletor "Modo" na UI, `opts.mode="board"`): chips/componentes de PCB. Usa `models/pcb_components.onnx` (YOLO treinado em PCB; não vem no repo) se existir, senão heurística OpenCV. Precisa de foto em resolução cheia.
- Padrões medidos em `EVAL.md`. Não troque o pré-processamento sem reavaliar com `eval/`.

## Áudio nos óculos
A fala (`speechSynthesis` no navegador) sai no dispositivo de áudio **padrão do Windows** — não há código que escolha o dispositivo. Para sair nos óculos: pareá-los com perfil de áudio completo (A2DP/"Fones de ouvido", não só "Hands-Free") e trocar a saída padrão em Configurações → Som. Se só o Hands-Free conectar, a reconexão às vezes resolve.

## Pendências conhecidas
- O modo Placa não tem modelo treinado no repo; ver `docs/setup_guide.md`.
- `docs/plano_assistivo.md`: ideia (não implementada) de leitura de número de ônibus e aviso de travessia para pessoa cega — registrada, fora do escopo atual.
