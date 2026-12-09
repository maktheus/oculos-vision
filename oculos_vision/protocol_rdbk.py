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

SERVICE_RDBK = "0000fa00-0000-1000-8000-00805f9b34fb"
CHAR_RDBK_NOTIFY = "0000ea01-0000-1000-8000-00805f9b34fb"   # responses/events
CHAR_RDBK_WRITE = "0000ea02-0000-1000-8000-00805f9b34fb"    # commands

MAGIC = 0xED
FLAG_LAST = 0x40
FLAG_MORE = 0xC0
MAX_CHUNK = 192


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
    if len(data) < 8 or data[0] != MAGIC:
        return None
    n = int.from_bytes(data[4:6], "big")
    if len(data) < 6 + n:
        return None
    cmd = int.from_bytes(data[6:8], "big")
    return cmd, bytes(data[8:6 + n])


def network_status(payload: bytes) -> dict:
    """Decode the BKGetNetworkStatus response: Wi-Fi AP + FTP credentials."""
    wifi_mode = payload[0]
    status = payload[1]
    out = {"wifi_mode": wifi_mode, "status": status}
    if status > 1:
        return out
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
