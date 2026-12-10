# oculos-vision v2 (Rust)

Reescrita do backend de `oculos_vision/` (Python) em Rust. Serve a mesma UI
estática (`../oculos_vision/web`), só muda o processo que fala com os óculos
e roda a visão.

## Rodar

```
cargo run
```

Porta `8766` (o Python original usa `8765` — dá pra rodar os dois ao mesmo
tempo, mas não conectar nos óculos pelos dois juntos: eles só aceitam 1
conexão BLE).

Precisa de:
- Rust com o toolchain GNU (`rustup default stable-x86_64-pc-windows-gnu`) +
  MinGW-w64 no PATH (`dlltool.exe` etc. — instalado aqui via
  `winget install BrechtSanders.WinLibs.POSIX.UCRT`). O toolchain MSVC
  padrão falha por falta do `link.exe` (exigiria Visual Studio Build Tools).
- O `onnxruntime.dll` do venv Python do projeto
  (`../.venv/Lib/site-packages/onnxruntime/capi/onnxruntime.dll`) — `ort`
  carrega ele em runtime (`load-dynamic`) em vez de linkar estaticamente,
  porque não há binário pré-compilado do onnxruntime pro target
  `x86_64-pc-windows-gnu`.
- Os modelos ONNX em `../models/` (já existem: `yolo11n_{256,320,640}.onnx`).

## Módulos

| arquivo | porta de | o que faz |
|---|---|---|
| `rdbk.rs` | `protocol_rdbk.py` | protocolo RD Glass: frames, CRC-8, fragmentação, decodificação do BKTestCamera e do BKGetNetworkStatus |
| `glasses.rs` | `glasses.py` (`RDBKGlasses`) | cliente BLE (`btleplug`): connect/retry, bateria, `capture_live` (BKTestCamera), fallback Wi-Fi/FTP |
| `wifi.rs` | `wifi_transfer.py` | troca de rede Wi-Fi (`netsh`) + download por FTP (`suppaftp`) |
| `preprocess.rs` | `preprocess.py` | filtro bilateral (único passo do `DEFAULT_PRE`) |
| `vision.rs` | `vision.py` | YOLO11n via `ort`/onnxruntime: letterbox, inferência, NMS |
| `people.rs` | `people.py` | contagem de pessoas (TTA opcional + NMS da classe pessoa) |
| `describe.rs` | `describe.py` + trechos de `server.py` | frases PT-BR (pessoas + outros objetos COCO) |
| `server.rs` | `server.py` | servidor HTTP (axum): `/api/connect`, `/api/disconnect`, `/api/state`, `/api/capture` |

## Testado

Ponta a ponta contra os óculos reais: conectar, ler bateria, capturar foto
ao vivo (BKTestCamera) e rodar a contagem de pessoas via YOLO — tudo
funcionando, latência (~2.3s captura + ~2s inferência na primeira chamada
por tamanho de modelo) no mesmo patamar da versão Python.

`cargo test`: 4 testes unitários do protocolo (`rdbk.rs`), todos passando.

## Não portado (fora do pedido original: contagem de pessoas)

- Modo **Placa** (`board.py`, detecção de componentes de PCB).
- `MockGlasses` / `--mock` (demo sem hardware, cicla fotos de `samples/`).
- Pré-processamento opcional não usado por padrão em produção (gamma,
  CLAHE, upscale, sharpen) — só o bilateral (`DEFAULT_PRE`) foi portado.
- `count_baseline` (comparação opcional com detecção "crua", sem
  pré-processamento, usada em avaliação/`EVAL.md`).
