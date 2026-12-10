# Investigação do protocolo BLE real (AIMB-S1 / RD Glass)

Registro do que foi testado para tentar ligar o `oculos-vision` aos óculos
físicos (ao invés do `--mock`), e por que a captura real ainda não funciona.
Nenhum arquivo deste diretório `docs/` é executado pelo projeto; é só
documentação.

## 1. O que já está validado

- App em modo `--mock` (`python run.py ui --mock`): scan, connect, bateria,
  captura, contagem de pessoas e fala em pt-BR via `speechSynthesis`, tudo
  testado manualmente no navegador e via [tests/test_e2e.py](../tests/test_e2e.py).
- O `--mock` usa as fotos de `samples/` (ônibus, Zidane), **não** a câmera
  real. É só um substituto para desenvolver sem hardware.

## 2. Os óculos reais não falam HeyCyan

Os óculos encontrados (`AiMB-S1_31DF`, endereço `C8:47:8C:16:31:DF`) conectam
por BLE normalmente, mas a interface recusa com:

```
Canal serial de5bf72a/de5bf729 não encontrado: não é família HeyCyan
```

Dump do GATT (`python run.py probe --address C8:47:8C:16:31:DF`):

| Serviço | Características |
|---|---|
| `00001800` Generic Access | `2a00` (nome), `2a01` |
| `00001801` Generic Attribute | `2a05` (indicate) |
| `0000f618` vendor | `b001` (notify/read), `b002` (write/write-no-resp/read) |
| `0000fa00` vendor | `ea01` (notify), `ea02` (write), `ea05` (write/read), `ea06` (write/read) |
| `00003802` vendor | `4a02` (write/notify/read) |

O protocolo HeyCyan que o `oculos_vision/protocol.py` implementa (baseado no
repo [pepebot-space/nisaetus](https://github.com/pepebot-space/nisaetus),
documentado em `ARCHITECTURE.md` de lá) é de outra família de óculos
(modelo M02S, chip "oudmon"), com serviços `ae30` e `de5bf728`. Não bate com
o que os nossos óculos expõem. Só o serviço `3802/4a02` coincide.

## 3. Testes diretos no BLE (sem sucesso)

- **Escuta passiva** (30–60 s, com botões físicos apertados pelo usuário):
  só chegou notificação em `ea01`, do tipo `ed40...`, sem payload reconhecível
  como JPEG ou contador.
- **Fuzzing cuidadoso** (só leituras/escritas curtas em `ea02` e `b002`,
  nunca em `ea05`/`ea06`/`4a02`): 14 escritas (`00`, `01`, variações de
  `ed40`, um frame no estilo HeyCyan `bc42...`). Nenhuma gerou resposta.
  Os óculos continuaram funcionando normalmente depois.

Conclusão: o canal realmente usado para comandos provavelmente exige
autenticação/handshake antes de aceitar qualquer coisa (ver seção 5), por
isso ignora silenciosamente bytes soltos.

## 4. Fabricante e apps

- Os óculos são **JL7018F + Allwinner V821** (visto nos *assets* do APK:
  `assets/allwinner/*.lic`, `*.cfg`, modelos de super-resolução).
- O app citado pelo usuário como o certo é o **RD Glass**
  (pacote Android `com.rd.rdglass`, fabricante "Shenzhen Runde Intelligent
  Communication"), não o "Cyan Glasses" (`com.aitowe.aitoglasses`, INTOVAL)
  que tinha sido baixado antes. O RD Glass parece ser um app *whitelabel*
  reaproveitado por vários fabricantes chineses de óculos — bate com o
  comentário do usuário.
- Os dois XAPKs foram baixados do APKPure (site de terceiros, não
  verificado pela Google) só para leitura de código, para uma pasta
  isolada e ignorada pelo git: `_apk_download/` (`cyan.xapk`, `rdglass.xapk`).
  Nada foi instalado nem executado.

## 5. O que a leitura do RD Glass mostrou

Sem Java/jadx instalados, a investigação foi feita com Python puro: abrir o
zip do XAPK, abrir o `.apk` interno como zip, e procurar strings nos
`classes*.dex` (são 6 arquivos dex nesse app) e em `assets/`.

Achados relevantes:

- **UUIDs batem**: `fa00`, `ea01`, `ea02`, `ea05`, `ea06`, `3802`, `4a02`
  aparecem no `classes3.dex`/`classes5.dex` — confirma que o RD Glass é o
  app certo para este hardware (ao contrário do Cyan Glasses).
- **Pacote da lógica de óculos**: `com/rd/bluetooth/...`, com classes como:
  - `RDBKWifiModel` com sub-modelos `ApInfoModel`, `FtpInfoModel`,
    `LanInfoModel` — ou seja, o app trata a transferência de mídia como
    **Wi-Fi + FTP**, não como bytes crus por BLE. Isso bate com o que as
    páginas de venda do AIMB-S1 diziam ("Supports WiFi transmission").
  - `BKWifiMode`, `XKWifiMode`, `BKWifiP2PStatusModel` — Wi-Fi Direct (P2P),
    como no protocolo HeyCyan documentado pelo nisaetus.
  - `RDBatteryModel`, `PhotoAlbumBean`, `BKMediaControlType`,
    `BKAiAudioControlEvent`, `BKIncomingCallControlType`.
  - `RDPaymentAuthStateModel` (recursos de pagamento via NFC/BT, não
    relevante aqui).
- **Um SDK de transferência de arquivo por BLE/OTA genérico** (provavelmente
  de terceiros, visto os nomes em inglês padronizados tipo biblioteca):
  `CMD_LARGE_FILE_TRANSFER_GET_NAME`, `CMD_NOTIFY_FILE_STRUCTURE_CHANGE`,
  `CMD_APP_PUSH_INFO_DATA_TO_DEVICE`, `CMD_DEVICE_PUSH_INFO_DATA_TO_APP`,
  além de uma trilha separada de comandos de **OTA** (`CMD_OTA_*`,
  `OPCODE_DFU_CMD_*`) — atualização de firmware, não fotos.
- `assets/ble_analyze.js`: apesar do nome, é sobre integração com QQ Music
  (login, playlist, token) — não tem relação com o protocolo de câmera.
  Caminho sem saída.

**Conclusão de maior confiança até aqui**: a foto/vídeo tirada pelos óculos
provavelmente não trafega como bytes soltos pelos characteristics BLE que
testamos. O app liga a característica de controle (`4a02`/`ea0x`) só para
comandos e status, e troca a foto de fato por **Wi-Fi Direct + FTP**,
usando os campos de `RDBKWifiModel$FtpInfoModel`/`ApInfoModel` para montar a
conexão. Isso também explica por que o fuzzing direto nas characteristics
não respondeu nada reconhecível: o payload de controle provavelmente exige
autenticação/formatação que não foi reproduzida às cegas.

## 6. Decompilação completa (jadx) — protocolo confirmado

Instalado Java 21 (Microsoft OpenJDK) e `jadx` 1.5.7 via `winget`, e
decompilado `com.rd.rdglass.apk` por inteiro (`jadx -d decompiled --no-res`,
~935 arquivos `.java` em `com/rd/*`). Isso deu acesso ao SDK real,
`RDBluetoothSDK_upline`, não ofuscado o bastante para esconder a lógica.

### 6.1 Mapeamento de característica → papel

Confirmado em `com/artillery/eyeEar/vi5.java` (descoberta de serviços):

```java
if (service.getUuid() == 0000fa00-...) {
    if (char.getUuid() == 0000ea01-...) qi5.c = char;   // NOTIFY — respostas/eventos
    if (char.getUuid() == 0000ea02-...) qi5.d = char;   // WRITE  — comandos
    if (char.getUuid() == 0000ea05-...) qi5.f = char;
    if (char.getUuid() == 0000ea06-...) qi5.g = char;
}
```

Ou seja: **`ea02` é o canal de comando real, `ea01` é onde chegam as
respostas**. O serviço `3802/4a02` (que o `e.java` trata como caso especial
de `WRITE_TYPE_NO_RESPONSE`) parece ser de outra linha de hardware do mesmo
SDK ("XK", comentada mais abaixo) — não o canal principal usado pelos
comandos `BK*` que interessam aqui.

### 6.2 Formato exato do quadro (`com/artillery/eyeEar/xj5.java`, método `b`)

```
offset  tam  campo
------  ---  -----
0       1    0xED (magic), ou 0xED seguido de flag 0x40/0xC0 — ver abaixo
1       1    flag: 0x40 = quadro único/último; 0xC0 = há mais fragmentos
2       1    número de sequência (0..255, incrementa e dá a volta)
3       1    CRC-8 sobre (cmd_id de 2 bytes BE + payload) — polinômio
             refletido 0xB8, init 0xFF (ver pseudocódigo abaixo)
4-5     2    comprimento, big-endian, de (cmd_id + payload) — NÃO conta
             os 6 bytes de cabeçalho
6-7     2    ID do comando (RDCommandType.keyCommand), big-endian
8..     N    payload (pode ser vazio)
```

Fragmentação: payloads de comando com mais de 192 bytes são quebrados em
pedaços de 192, cada um com seu próprio cabeçalho; o flag do byte 1 é 0xC0
em todos menos o último fragmento.

CRC-8 (pseudocódigo fiel ao bytecode decompilado):

```python
def crc8(data: bytes) -> int:
    c = 0xFF
    for b in data:
        c ^= b
        for _ in range(8):
            carry = c & 1
            c >>= 1
            if carry:
                c ^= 0xB8
    return c & 0xFF
```

(`data` = 2 bytes do ID do comando, big-endian, seguidos do payload.)

### 6.3 Confirmação com dados reais já capturados

As duas notificações em `ea01` que eu tinha registrado sem entender (seção
3) **batem exatamente** com esse formato:

| Bytes crus | Decodificação |
|---|---|
| `ed 40 00 4c 00 02 11 26` | magic=`ed`, flag=`40`, seq=0, crc=`4c`, len=2, **cmd=0x1126 = 4390 = `BKTellOTAReady`**, payload vazio |
| `ed 40 00 34 00 04 10 03 3c 00` | magic=`ed`, flag=`40`, seq=0, crc=`34`, len=4, **cmd=0x1003 = 4099 = `BKGetBatteryInfo`**, payload=`3c 00` → bateria 0x3c=**60%**, não carregando |

Isso confirma com certeza alta: o framing decompilado é o protocolo real
que os óculos falam. A segunda notificação chegou exatamente quando o
usuário apertou um botão físico — plausível que seja um aviso espontâneo de
bateria, não necessariamente ligado à foto.

### 6.4 Tabela de comandos relevantes (`RDCommandType`, valor = `keyCommand`)

| Nome | Valor (dec/hex) | Uso |
|---|---|---|
| `BKGetBatteryInfo` | 4099 / 0x1003 | bateria |
| `BKGetNetworkStatus` | 4384 / 0x1120 | lê SSID/senha do AP e porta/usuário/senha do FTP (ver 6.5) |
| `BKScanWiFi` / `BKWiFiList` / `BKConnectWiFi` | 4385-4387 | Wi-Fi modo cliente (não é o caminho da foto) |
| `BKControlWifi` | 4388 / 0x1124 | liga/desliga o Wi-Fi do óculo (`payload = [modo, enabled]`, `modo`: `Client=0`/`Hotspot=1`) |
| `BKControlFTP` | 4389 / 0x1125 | abre/fecha o servidor FTP do óculo (`payload = [ação]`, `ação`: `Close=0`/`Open=1`/`PendingConfirmation=2`) |
| `BKStartAP` | 4354 / 0x1102 | inicia o hotspot Wi-Fi do óculo |
| `BKMediaChanges` | 4611 / 0x1203 | pergunta se há mídia nova |
| `BKGetMediaTrigger` / `BKSetMediaTrigger` | 4621/4622 | lê/arma o gatilho de captura; payload de `Set` = `[taskType, enabled]` |
| `BKTestCamera` | 4867 / 0x1303 | testa a câmera (comando de diagnóstico, não tira foto "de verdade" para o usuário) |

`BKMediaTaskType`: `NONE=0, Photo=1, Video=2, Audio=3, Recognize=4, AI=5`.
`BKMediaTaskStatus`: `Idle=0, Working=1, Processing=2, Busy=3, MemoryFull=255`.

### 6.5 Fluxo de foto deduzido (API Kotlin em `RDBluetoothSend`)

```kotlin
// 1. Arma o gatilho de foto (o botão físico passa a gerar evento)
bk_setMediaTrigger(BKMediaTaskType.Photo, enabled = true)

// 2. Ao apertar o botão, os óculos devem notificar (em ea01) um quadro
//    cmd=BKGetMediaTrigger/BKMediaChanges com status Working -> Idle,
//    ou o app faz polling:
bk_getMediaTrigger()     // cmd 0x120D
bk_mediaChanges()        // cmd 0x1203 — "há arquivo novo?"

// 3. Liga o Wi-Fi do óculo em modo hotspot e abre o FTP:
bk_controlWiFi(BKWifiMode.Hotspot, enabled = true)   // cmd 0x1124
bk_startAP()                                          // cmd 0x1102
bk_controlFTP(BKFTPAction.Open)                       // cmd 0x1125

// 4. Lê SSID/senha do AP e host/porta/usuário/senha do FTP:
bk_getNetworkStatus()    // cmd 0x1120 -> RDBKNetworkStatusModel
```

A resposta de `BKGetNetworkStatus` (`RDBKWifiModel.RDBKNetworkStatusModel`,
já com o parser decompilado) tem este layout, quando `status <= 1`:

```
offset  tam  campo
------  ---  -----
0       1    modo wifi (0=Client, 1=Hotspot)
1       1    status (<=1 => dados válidos a seguir)
2-5     4    IP do gateway
6-9     4    IP do próprio óculo
10-13   4    máscara de rede
14      1    tamanho do SSID (N)
15..    N    SSID (string)
+0      1    tamanho da senha do Wi-Fi (M)
+1..    M    senha do Wi-Fi
+0      2    porta FTP (big-endian)
+0      1    tamanho do usuário FTP (P)
+1..    P    usuário FTP
+0      1    tamanho da senha FTP (Q)
+1..    Q    senha FTP
```

Isto é: **o app liga o Wi-Fi/FTP dos óculos por BLE, lê as credenciais
nessa mesma resposta, depois conecta o celular na rede Wi-Fi do óculo e
baixa os arquivos por FTP** (provavelmente listando um diretório tipo
`DCIM/`). É o mesmo padrão de "Wi-Fi Direct + transferência de arquivo" que
as páginas de venda descreviam, só que agora com os comandos exatos.

### 6.6 O que ainda falta para implementar

- O endereço/porta do **servidor FTP em si** já vem na resposta acima (não
  é preciso adivinhar IP como no `wifi_transfer.py` do nisaetus).
- Falta confirmar: (a) se é preciso também chamar `bk_setMediaTrigger` antes
  de tirar foto pelo app (ou se o app tira foto por outro canal, ex.: botão
  físico sempre ativo); (b) o caminho/nome do arquivo mais recente no FTP
  (provavelmente listagem de diretório simples, usuário comum de FTP); (c)
  se existe comando dedicado "tirar foto agora" fora do fluxo de botão
  físico — não achei nenhum `BKTakePhoto`/`BKCapturePhoto` na tabela de
  comandos, então a foto parece disparada só pelo botão físico do óculo, e
  o app só é avisado dela depois (via `BKMediaChanges`/`BKGetMediaTrigger`).

## 7. Implementado e testado nos óculos reais (confirmado!)

Implementado em [`oculos_vision/protocol_rdbk.py`](../oculos_vision/protocol_rdbk.py)
(framing, CRC-8, tabela de comandos, parser do `BKGetNetworkStatus`) e em
[`oculos_vision/glasses.py`](../oculos_vision/glasses.py) (`class RDBKGlasses`).

**Teste 1 — bateria** (`BKGetBatteryInfo`, só leitura): conectou, mandou o
comando, recebeu `RX cmd=4099 payload=3900` → **bateria 57%**. Bate com o
framing documentado byte a byte.

**Teste 2 — Wi-Fi/FTP** (`enable_photo_wifi_ftp()`: liga hotspot, abre FTP,
lê status): resposta real dos óculos, decodificada com sucesso:

```
wifi_mode=1 (Hotspot), status=1 (válido)
gateway/ip dos óculos: 192.168.10.1   máscara: 255.255.255.0
SSID do hotspot: GE<restante derivado do MAC>   senha Wi-Fi: <igual ao sufixo do SSID>
FTP: porta 21, usuário/senha padrão do chip Jieli bk7258 (não reproduzidos aqui)
```

(Valores reais mascarados neste documento — são lidos sempre em tempo real
via BLE em `get_network_status()`, nunca fixados no código; ver
[`protocol_rdbk.py`](../oculos_vision/protocol_rdbk.py).)

Ou seja: **os óculos realmente abrem um Wi-Fi próprio com essas credenciais
e um servidor FTP padrão** (porta 21, login `bk7258`, senha omitida aqui
— parecem fixos, não por-dispositivo, já que `bk7258` é o nome de um chip
Bluetooth da Jieli). O protocolo está confirmado de ponta a ponta.

Tentei desligar o Wi-Fi/FTP de novo depois (`BKControlFTP(Close)`,
`BKControlWifi(Client, false)`): os óculos não confirmaram (timeout de
resposta), e o `BKGetNetworkStatus` seguinte ainda mostrou o hotspot
ligado. Não é grave — é só o costume de higiene de bateria que não deu
certo por essa via; o hotspot deve ter timeout próprio ou precisar do app
oficial para desligar.

## 8. Foto real baixada e integrada ao app (funciona de ponta a ponta)

Conectei este PC na rede Wi-Fi dos óculos e baixei o arquivo mais recente
por FTP com sucesso: 9 fotos no cartão, cada uma com nome
`AAAAMMDDhhmmss.jpeg`, baixei a mais nova (134 KB) e confirmei visualmente
que era a câmera real dos óculos.

Problema encontrado: o **Windows troca de rede sozinho** assim que detecta
que a rede dos óculos não tem internet. A correção não foi desligar o
autoconfig do adaptador (mudança de sistema, fora de propósito aqui), e
sim:
1. Subir a prioridade do perfil Wi-Fi dos óculos
   (`netsh wlan set profileorder ... priority=1`, não é uma mudança
   destrutiva/bloqueada);
2. Um loop de polling+retry em Python que corre contra a troca automática
   do Windows: aguarda ~1.5s de acomodação após o primeiro `netsh connect`,
   confere o SSID atual a cada 0.3s, tenta o FTP assim que bate, e só manda
   outro `netsh connect` se já fez mais de 2.5s desde o último (reconectar
   demais deixava o adaptador num estado transitório sem SSID nenhum);
3. Em qualquer saída (sucesso, erro, exceção), um `finally` sempre reconecta
   de volta à rede original (`original_ssid`), para nunca deixar o PC preso
   na rede dos óculos.

Isso está implementado em
[`oculos_vision/wifi_transfer.py`](../oculos_vision/wifi_transfer.py)
(`fetch_latest_photo_sync` / `fetch_latest_photo`), chamado por
`RDBKGlasses.capture_thumbnail()` em
[`glasses.py`](../oculos_vision/glasses.py), e já passa pela API real:
`/api/connect` → `family: "rdbk"`, bateria 54%; `/api/capture` →
`count=0` (ambiente vazio, correto), `shutter_ms≈1475`,
`ble_transfer_ms≈2552`, `end_to_end_ms≈4233`.

Limitações conhecidas: só Windows (depende de `netsh wlan`); mais lento
que o fluxo HeyCyan (~2.5s extra pela troca de rede); é uma corrida de
condição de corrida contra o Windows, não uma solução definitiva; sem
suporte a "find"/beep no protocolo RD Glass; credenciais de FTP sempre
lidas em tempo real do device via BLE, nunca fixas no código (mesmo
parecendo fixas no firmware).

## 9. Diagrama da arquitetura (fluxo de dados completo)

```
┌──────────────────────────┐
│   Óculos AIMB-S1 (HW)    │
│  botão físico → câmera   │
│  grava JPEG no storage   │
└────────────┬─────────────┘
             │  (1) usuário aperta o botão (fora de banda, não via software)
             ▼
   ┌─────────────────────────────────────────────────────┐
   │              BLE GATT (sempre ligado)                 │
   │  família HeyCyan            família RD Glass          │
   │  svc de5bf728                svc 0000fa00             │
   │  tx  de5bf72a (write)        tx  ea02 (write)         │
   │  rx  de5bf729 (notify)       rx  ea01 (notify)        │
   └───────────────────┬───────────────────┬───────────────┘
                        │                   │
          probe() detecta a família         │
                        │                   │
     ┌──────────────────┴───┐   ┌───────────┴────────────────┐
     │   HeyCyan: comando    │   │  RD Glass: sem comando de  │
     │   0x41 ("tirar foto   │   │  captura — só liga Wi-Fi + │
     │   IA") → espera 0x73  │   │  FTP (enable_photo_wifi_   │
     │   → pede 0xFD (JPEG   │   │  ftp) e lê a última foto   │
     │   via BLE, ~1-2 KB)   │   │  já salva no cartão         │
     └──────────┬────────────┘   └───────────┬────────────────┘
                │                             │
                │                   (2) PC troca de rede Wi-Fi:
                │                   netsh connect → SSID dos óculos
                │                   (prioridade de perfil + loop
                │                   polling/retry contra o auto-
                │                   switch do Windows)
                │                             │
                │                             ▼
                │                   ┌─────────────────────┐
                │                   │  Hotspot dos óculos   │
                │                   │  192.168.10.1:21 FTP  │
                │                   │  user bk7258 (fixo)   │
                │                   └──────────┬────────────┘
                │                              │ (3) FTP RETR
                │                              │ último *.jpeg
                │                              ▼
                │                   ┌─────────────────────┐
                │                   │  wifi_transfer.py     │
                │                   │  baixa JPEG p/ RAM    │
                │                   │  finally: reconecta   │
                │                   │  rede original        │
                │                   └──────────┬────────────┘
                │                              │
                └──────────────┬───────────────┘
                               │  bytes JPEG (uma das duas rotas)
                               ▼
                 ┌───────────────────────────┐
                 │  glasses.py                │
                 │  capture_thumbnail()       │
                 │  retorna (jpeg, timings)   │
                 └─────────────┬───────────────┘
                               ▼
                 ┌───────────────────────────┐
                 │  preprocess.py             │
                 │  filtro bilateral          │
                 └─────────────┬───────────────┘
                               ▼
                 ┌───────────────────────────┐
                 │  vision.py / people.py     │
                 │  YOLO11n ONNX (256/640)    │
                 │  NMS classe "pessoa"       │
                 └─────────────┬───────────────┘
                               ▼
                 ┌───────────────────────────┐
                 │  server.py (aiohttp)       │
                 │  /api/capture → JSON       │
                 │  {count, family, timings}  │
                 └─────────────┬───────────────┘
                               ▼
                 ┌───────────────────────────┐
                 │  web/index.html            │
                 │  mostra foto + contagem    │
                 │  speechSynthesis (pt-BR)   │
                 │  fala "N pessoas" no       │
                 │  alto-falante do celular   │
                 └───────────────────────────┘
```

Resumo das duas rotas de obtenção da foto, lado a lado:

| Etapa                | HeyCyan                          | RD Glass                              |
|----------------------|-----------------------------------|----------------------------------------|
| Trigger da captura   | comando BLE `0x41`                | botão físico (sem comando BLE)        |
| Transporte da foto   | BLE (notify, chunks pequenos)     | Wi-Fi + FTP (troca de rede no PC)     |
| Latência típica       | baixa (tudo em BLE)               | +\~2.5s (troca de rede Windows)       |
| Plataforma            | qualquer (bleak puro)             | só Windows (depende de `netsh`)       |
| Implementação         | `protocol.py` / `HeyCyan`         | `protocol_rdbk.py` / `RDBKGlasses` + `wifi_transfer.py` |

A partir daqui (preprocess → YOLO → server → web) o pipeline é **o mesmo**
para as duas famílias de óculos; a única diferença está em como os bytes
do JPEG chegam até `capture_thumbnail()`.
   (`netsh wlan set profileorder ... priority=1`);
2. Tentar conectar e baixar em loop apertado (a cada ~0.3s confere o SSID
   atual; se for o dos óculos, tenta o FTP na hora; senão, reconecta),
   dentro de um prazo (20–25 s). Isso ganha a corrida contra a troca
   automática do Windows na maior parte das vezes.
3. Sempre volta para a rede original no final, mesmo se a transferência
   falhar (`try/finally`).

### Implementado em código (não só em scripts avulsos)

- [`oculos_vision/wifi_transfer.py`](../oculos_vision/wifi_transfer.py):
  o laço acima, via `netsh` (Windows apenas) + `ftplib`.
- [`oculos_vision/glasses.py`](../oculos_vision/glasses.py):
  `RDBKGlasses.capture_thumbnail()` — mesmo formato de retorno do
  `HeyCyan.capture_thumbnail()` (`(jpeg_bytes, timings)`), mas por dentro
  liga Wi-Fi/FTP por BLE (`enable_photo_wifi_ftp`) e chama o
  `wifi_transfer`.
- [`oculos_vision/server.py`](../oculos_vision/server.py): `api_connect`
  agora tenta `HeyCyan` primeiro e, se o GATT não bater, sonda os serviços
  de novo (corrigido um bug: a conexão BLE falha do `HeyCyan` não estava
  sendo fechada antes de sondar de novo) e usa `RDBKGlasses` quando a
  família detectada for `rdbk`.
- `web/index.html`: mostra "RD Glass (fa00, via Wi-Fi/FTP)" como protocolo
  quando for o caso.

### Teste de ponta a ponta pela API real (não script avulso)

```
POST /api/connect {"address": "C8:47:8C:16:31:DF", ...}
  -> {"ok": true, "device": {..., "battery": 54, "family": "rdbk"}}

POST /api/capture {"save": false}
  -> count: 0, sentence: "Nenhuma pessoa na foto."
     shutter_ms≈1475, ble_transfer_ms≈2552 (troca de Wi-Fi+FTP),
     end_to_end_ms≈4233
```

Foto real (mesa com o notebook), sem pessoas — contagem zero está correta.
Depois do teste, o Wi-Fi do PC voltou sozinho para a rede original e os
óculos foram desconectados pela API.

### Limitações conhecidas desta integração

- **Windows apenas** — `wifi_transfer.py` usa `netsh`; em outro SO
  (`sys.platform != "win32"`) levanta `RuntimeError`.
- **Lento**: ~2,5 s só na troca de rede + FTP, contra ~1,3 s do thumbnail
  BLE do HeyCyan. Cada captura tira o PC da rede normal por alguns
  segundos.
- **Frágil por natureza**: depende de ganhar a corrida contra o
  comportamento de autoconfig do Windows; em uma rede mais lenta pode
  falhar e cair no timeout de 25 s.
- Nenhum comando de "bipar" (`find()`) foi encontrado na tabela de
  comandos desta família — fica sem efeito quando os óculos são `rdbk`.
- O usuário/senha de FTP parecem fixos de fábrica (usuário é o nome de
  chip Bluetooth Jieli `bk7258`; senha omitida aqui), não por-dispositivo
  — ainda assim o
  código sempre lê as credenciais da resposta do próprio óculo, nunca
  usa valor fixo no código.

## 10. `BKTestCamera` é foto ao vivo via BLE — não é só diagnóstico (2026-12-10)

O comando `BKTestCamera` (0x1303 / 4867), catalogado na seção 6.4 como "testa
a câmera (comando de diagnóstico, não tira foto 'de verdade' para o
usuário)", na prática **tira uma foto real e a devolve inteira pela
notificação BLE**, sem precisar do botão físico nem do fluxo Wi-Fi/FTP. Foi
achado testando o comando diretamente nos óculos reais, comparando a
listagem de arquivos do FTP antes/depois (nenhum arquivo novo apareceu lá —
a foto não é salva no cartão, só trafega pela BLE).

### 10.1 Formato da resposta

```
offset  tam  campo
------  ---  -----
0       1    status (1 = ok)
1       1    desconhecido (sempre visto como 1)
2-3     2    largura, big-endian (visto: 800)
4-5     2    altura, big-endian (visto: 600)
6-9     4    tamanho do JPEG que segue, big-endian (visto: ~46-48 KB)
10..    N    JPEG (começa em 0xFFD8, termina em 0xFFD9)
```

Decodificador: `oculos_vision/protocol_rdbk.py:test_camera_photo()`.

### 10.2 Fragmentação com um flag novo, não documentado em nenhum lugar

Esse payload (até ~48 KB) não cabe numa notificação BLE só, então vem em
~250 notificações. O framing geral (seção 6.2) descreve só dois valores de
flag no byte 1: `0x40` (quadro único/último) e `0xC0` (há mais
fragmentos). **O fluxo de `BKTestCamera` usa outro par: `0x60` (último) e
`0xE0` (mais vem)** — nunca visto em nenhuma resposta anterior porque todas
cabiam num quadro só. Capturando os bytes crus de uma transferência
completa (250 notificações, ver abaixo), ficou claro que o bit que importa
de verdade é sempre o `0x80`:

| flag | bit 0x80 | significado |
|---|---|---|
| `0x40` | 0 | quadro único (comandos pequenos, ex. bateria) |
| `0xC0` | 1 | "mais vem" (fragmentação normal, pouco usada) |
| `0x60` | 0 | último quadro **de um fluxo grande** (ex. foto) |
| `0xE0` | 1 | "mais vem" **de um fluxo grande** |

Ou seja: `mais_vem = bool(flag & 0x80)`, nunca comparar o byte inteiro por
igualdade. Implementado em `glasses.py:RDBKGlasses._on_notify()`, que
remonta o payload completo antes de despachar para quem espera a resposta
do comando.

### 10.3 Por que isso importa

- **Muito mais rápido**: ~2-3 s ponta a ponta (testado: 1,8-2,3 s só na
  captura), contra ~4-5 s do caminho Wi-Fi/FTP (troca de rede do PC
  incluída).
- **Não precisa do botão físico**: dispara por software, de verdade —
  resolve a maior limitação que a seção 6.6 apontava ("não achei nenhum
  `BKTakePhoto`").
- **Não troca a rede Wi-Fi do PC**: a captura inteira acontece pela
  conexão BLE já aberta.
- **Testado com pessoa real**: JPEG 800×600 de ~48 KB, decodificado e
  rodado no pipeline de contagem (`people.py`) sem nenhuma adaptação —
  contou corretamente 1 pessoa numa foto e 0 em outra.

### 10.4 Integração

`RDBKGlasses.capture_thumbnail()` (mesma assinatura usada pelo resto do
app) agora tenta `capture_live()` (este caminho) primeiro; se
`BKTestCamera` não responder em 12 s, cai automaticamente para o caminho
Wi-Fi/FTP antigo como rede de segurança. Nenhum outro código do projeto
precisou mudar — `server.py` continua chamando `capture_thumbnail()` como
antes.

### 10.5 Limitações e o que falta confirmar

- A resolução vista (800×600) pode não ser a máxima da câmera — não testei
  variar algum parâmetro de tamanho (não há nenhum campo de tamanho no
  comando, ele não recebe payload).
- **JPEG truncado — causa achada e corrigida (2026-12-10):** o MTU já está
  no máximo possível (517, confirmado com `client.mtu_size`), então não é
  isso. A causa real: a conexão BLE "dorme" (intervalo de conexão lento)
  quando fica um tempo sem tráfego; a primeira rajada grande de notificações
  (a foto) chega rápido demais pro rádio ainda devagar, perdendo os últimos
  1-2 fragmentos quase sempre. `capture_live()` agora manda um comando
  leve (`BKGetBatteryInfo`) logo antes do `BKTestCamera`, só pra "acordar"
  a conexão sem gastar um obturador real — testado com 5 capturas reais
  seguidas, todas completas já na 1ª tentativa (nenhum "JPEG incompleto" no
  log). Sem esse aquecimento, o retry-por-tentativa (ver 10.4) frequentemente
  precisava de uma 2ª tentativa real — ou seja, **tirava uma segunda foto de
  verdade**, não um reenvio dos mesmos dados; por isso o usuário via "duas
  fotos, só a segunda processada".
- Não testei o comportamento com o app oficial do celular aberto ao mesmo
  tempo (os óculos só aceitam 1 conexão BLE; é esperado que conflite, mas
  não confirmado para este comando especificamente).
- Como esse comando não está documentado como "tirar foto" em lugar
  nenhum do SDK decompilado, é possível que o firmware não tenha sido
  pensado para ser chamado assim repetidamente (ex. em modo automático a
  cada poucos segundos) — sem dados de uso prolongado ainda.

## 11. Latência: até onde dá pra acelerar a captura ao vivo (2026-12-10)

Objetivo: o `shutter_ms` da captura ao vivo (seção 10) ficava em ~2-3s; o
usuário queria chegar a ~1s. Investigação do que é realmente ajustável
pelo lado do PC/Windows, via a API pública (`bleak` + WinRT por baixo no
Windows), sem mexer no firmware dos óculos.

### 11.1 O que já estava no teto

- **MTU: 517 bytes** (o máximo do BLE 4.2+), confirmado com `client.mtu_size`.
  Não há mais o que ganhar comprimindo menos pacotes.
- **PHY: 2M** nos dois sentidos (TX e RX), confirmado com
  `BluetoothLEDevice.get_connection_phy()`. O PHY 2M dobra a taxa sobre o
  ar em relação ao 1M "clássico" — já estava ativo por padrão, sem
  intervenção nossa.

### 11.2 Intervalo de conexão: dava pra pedir, mas já estava no mínimo do Windows

No Windows 11 (build ≥ 22000) existe
`BluetoothLEDevice.RequestPreferredConnectionParameters()`, que aceita um
dos 3 presets fixos da WinRT (não dá pra pedir um valor custom — a classe
`BluetoothLEPreferredConnectionParameters` não tem construtor público):

| preset | intervalo | uso típico |
|---|---|---|
| `throughput_optimized` | 12 unidades = **15 ms** | nosso caso |
| `balanced` | 24-48 unidades = 30-60 ms | |
| `power_optimized` | 72-144 unidades = 90-180 ms | |

Medido com `BluetoothLEDevice.get_connection_parameters()`: o intervalo já
vinha negociado em **15ms por padrão** com estes óculos — ou seja, pedir
`throughput_optimized` não muda o intervalo (já era o mínimo disponível
via essa API pública; o spec do BLE permite até 7,5ms, mas não há forma
suportada de pedir isso pelo Windows). Mesmo assim, pedir explicitamente
**reduziu o tempo de captura de ~2,4-3,9s para ~1,9-2,2s** de forma
consistente (5/5 testes) — provavelmente por apertar o supervision
timeout (caiu de 9600ms para 2000ms no preset), o que muda como o
Windows reage a qualquer hiccup da conexão durante a transferência.

Implementado em `glasses.py:_request_fast_connection()`, chamado no
`connect()`; acessa o `BluetoothLEDevice` interno do bleak via
`client._backend._requester` (não é API pública do bleak, mas é a única
forma de chegar nesse recurso do Windows por ora — sem equivalente
documentado no bleak em dez/2026). Só funciona no backend WinRT
(Windows); em outro SO vira no-op seguro (captura qualquer exceção).

### 11.3 Teto real, sem mexer no firmware

Com MTU, PHY e intervalo de conexão todos no limite que a API pública do
Windows permite, o que resta (quantos pacotes a BLE manda por intervalo de
conexão — "packets per connection event") é decidido pelo **controller
Bluetooth do PC + firmware dos óculos**, não exposto em nenhuma API do
Windows/bleak. Nos ~50KB de uma foto, a ~15ms por fragmento grande, dá a
conta: se só 1 pacote por intervalo, 100 fragmentos × 15ms ≈ 1,5s — bate
com o que se mede. Pra chegar a 1s real precisaria ou um firmware que
manda mais pacotes por intervalo, ou um intervalo de conexão mais curto
que 15ms — nenhum dos dois ajustável daqui.

**Conclusão prática:** ~1,9-2,2s é o piso alcançável puramente por
software neste hardware. Compensação implementada no front-end: fala
"Capturando." no instante do clique (ver `web/index.html`), pra não
parecer travado, já que o tempo real não dá pra cortar mais sem mexer no
firmware ou pedir um SDK oficial da RD Glass.

## Arquivos desta investigação

- `_apk_download/cyan.xapk`, `_apk_download/rdglass.xapk` — XAPKs baixados,
  só leitura, fora do controle de versão (`.gitignore`).
- `_apk_download/decompiled/` — saída do `jadx` sobre `com.rd.rdglass.apk`
  (código Java reconstruído), também fora do controle de versão. É código
  de terceiros (RD Glass / `RDBluetoothSDK_upline`), lido só para entender
  o protocolo — não deve ser copiado para dentro de `oculos_vision/`.
- Scripts de apoio ficaram na pasta de scratchpad da sessão (fora do repo),
  não foram adicionados ao projeto por serem descartáveis.
