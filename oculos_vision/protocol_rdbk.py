"""
"RD Glass" / RDBluetoothSDK BLE protocol (JL7018F + Allwinner V821 glasses,
service 0000fa00). Different family from the HeyCyan protocol in
protocol.py (magic 0xBC) — this one uses magic 0xED.

Reverse-engineered by decompiling the official Android app
"RDGlass" (package com.rd.rdglass, by Shenzhen Runde Intelligent
Communication) with jadx. See docs/investigacao_protocolo_ble.md for the
full writeup, including the two real notifications that validated this
framing against our own hardware.

Only implements what oculos-vision needs: battery, and the Wi-Fi/FTP
hand-off used to pull photos (there is no "take photo now" BLE command —
capture is triggered by the physical button; the app just gets notified
and then fetches the file over Wi-Fi + FTP).
"""

from enum import IntEnum
from typing import Optional

SERVICE_RDBK = "0000fa00-0000-1000-8000-00805f9b34fb"
CHAR_RDBK_NOTIFY = "0000ea01-0000-1000-8000-00805f9b34fb"   # responses/events
CHAR_RDBK_WRITE = "0000ea02-0000-1000-8000-00805f9b34fb"    # commands

MAGIC = 0xED
FLAG_LAST = 0x40
FLAG_MORE = 0xC0
FLAG_MORE_BIT = 0x80   # único bit que de fato importa, visto nos dados reais (ver nota abaixo)
MAX_CHUNK = 192

# Nota sobre o byte de flag (offset 1), descoberto capturando BKTestCamera
# de verdade: frames normais usam 0x40 (único) / 0xC0 ("mais vem"), mas o
# fluxo grande de foto ao vivo (BKTestCamera) usa 0x60 (último) / 0xE0
# ("mais vem") — um bit 0x20 extra que não estava documentado em nenhum
# lugar. O bit que de fato diferencia "mais vem" de "último" nos dois
# casos é sempre 0x80: 0xC0 e 0xE0 têm o bit setado (mais vem), 0x40 e
# 0x60 não têm (último/único). Usar `flag & FLAG_MORE_BIT`, nunca
# comparar com FLAG_MORE/FLAG_LAST por igualdade exata.


class Cmd(IntEnum):
    BKGetBatteryInfo = 4099
    BKGetFirmwareInfo = 4100
    BKGetNetworkStatus = 4384
    BKStartAP = 4354
    BKSetApChannel = 4363
    BKControlWifi = 4388
    BKControlFTP = 4389
    BKTellOTAReady = 4390
    BKMediaChanges = 4611
    BKGetMediaTrigger = 4621
    BKSetMediaTrigger = 4622
    BKTestCamera = 4867


class WifiMode(IntEnum):
    Client = 0
    Hotspot = 1


class FTPAction(IntEnum):
    Close = 0
    Open = 1
    PendingConfirmation = 2


class MediaTaskType(IntEnum):
    NONE = 0
    Photo = 1
    Video = 2
    Audio = 3
    Recognize = 4
    AI = 5


class MediaTaskStatus(IntEnum):
    Idle = 0
    Working = 1
    Processing = 2
    Busy = 3
    MemoryFull = 255


def crc8(data: bytes) -> int:
    """CRC-8 used by RDBluetoothSDK (reflected polynomial 0xB8, init 0xFF)."""
    c = 0xFF
    for b in data:
        c ^= b
        for _ in range(8):
            carry = c & 1
            c >>= 1
            if carry:
                c ^= 0xB8
    return c & 0xFF


def build_frames(cmd: int, payload: bytes = b"", seq_start: int = 0) -> list[bytes]:
    """Build one or more frames (fragmented if payload > MAX_CHUNK bytes).
    Returns the frame bytes; caller tracks/increments its own seq counter."""
    chunks = [payload[i:i + MAX_CHUNK] for i in range(0, len(payload), MAX_CHUNK)] or [b""]
    frames = []
    seq = seq_start
    for i, chunk in enumerate(chunks):
        more = i != len(chunks) - 1
        body = cmd.to_bytes(2, "big") + chunk
        frame = bytes([MAGIC, FLAG_MORE if more else FLAG_LAST, seq & 0xFF, crc8(body)]) \
            + len(body).to_bytes(2, "big") + body
        frames.append(frame)
        seq += 1
    return frames


def parse_frame(data: bytes):
    """Parse a single (non-fragmented) incoming frame. Returns (cmd, payload) or None."""
    parsed = parse_frame_flagged(data)
    return (parsed[1], parsed[2]) if parsed else None


def parse_frame_flagged(data: bytes):
    """Like parse_frame, but also returns the fragmentation flag (byte 1):
    FLAG_LAST (0x40, single/last chunk) or FLAG_MORE (0xC0, more chunks follow).
    Needed to reassemble multi-frame responses such as BKTestCamera's live
    JPEG, which the device streams across many ~180-byte notifications
    sharing the same cmd id. Returns (flag, cmd, chunk) or None."""
    if len(data) < 8 or data[0] != MAGIC:
        return None
    n = int.from_bytes(data[4:6], "big")
    if len(data) < 6 + n:
        return None
    cmd = int.from_bytes(data[6:8], "big")
    return data[1], cmd, bytes(data[8:6 + n])


def network_status(payload: bytes) -> dict:
    """Decode the BKGetNetworkStatus response: Wi-Fi AP + FTP credentials."""
    if len(payload) < 2:
        return {"status": 255, "raw": payload.hex()}
    wifi_mode = payload[0]
    status = payload[1]
    out = {"wifi_mode": wifi_mode, "status": status, "raw": payload.hex()}
    if status > 1:
        return out
    try:
        return _network_status_full(payload, out)
    except IndexError:   # resposta truncada: devolve o bruto em vez de quebrar
        out["status"] = 254
        return out


def _network_status_full(payload: bytes, out: dict) -> dict:
    gateway = ".".join(str(b) for b in payload[2:6])
    ip = ".".join(str(b) for b in payload[6:10])
    mask = ".".join(str(b) for b in payload[10:14])
    i = 14
    ssid_len = payload[i]; i += 1
    ssid = payload[i:i + ssid_len].decode(errors="replace"); i += ssid_len
    pw_len = payload[i]; i += 1
    wifi_password = payload[i:i + pw_len].decode(errors="replace"); i += pw_len
    ftp_port = int.from_bytes(payload[i:i + 2], "big"); i += 2
    user_len = payload[i]; i += 1
    ftp_user = payload[i:i + user_len].decode(errors="replace"); i += user_len
    pass_len = payload[i]; i += 1
    ftp_password = payload[i:i + pass_len].decode(errors="replace"); i += pass_len
    out.update(gateway=gateway, ip=ip, mask=mask, ssid=ssid, wifi_password=wifi_password,
               ftp_port=ftp_port, ftp_user=ftp_user, ftp_password=ftp_password)
    return out


def test_camera_photo(payload: bytes) -> Optional[dict]:
    """Decode the BKTestCamera response: not just a diagnostic — it's a live
    JPEG snapshot streamed back over BLE (fragmented, see glasses.py),
    bypassing the physical-button + Wi-Fi/FTP path entirely. Layout found by
    inspecting a real response (status=1, flag=1, then width/height/length
    big-endian, then the JPEG itself starting at the standard SOI marker):

    offset  tam  campo
    0       1    status (1 = ok)
    1       1    desconhecido (sempre visto como 1)
    2-3     2    largura, big-endian
    4-5     2    altura, big-endian
    6-9     4    tamanho do JPEG que segue, big-endian
    10..    N    JPEG (deve começar com 0xFFD8 e terminar com 0xFFD9)
    """
    if len(payload) < 11 or payload[0] != 1:
        return None
    w = int.from_bytes(payload[2:4], "big")
    h = int.from_bytes(payload[4:6], "big")
    n = int.from_bytes(payload[6:10], "big")
    jpeg = payload[10:10 + n]
    return {"width": w, "height": h, "declared_len": n, "jpeg": jpeg, "complete": len(jpeg) >= n}
