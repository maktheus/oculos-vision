"""
HeyCyan-family BLE protocol (JL7018F + Allwinner V821 glasses).

Reimplemented from public notes in pepebot-space/nisaetus (MIT), which were
derived from the vendor glasses_sdk / QCSDK.  Only the parts this pipeline
needs: framing, CRC, AI-photo + thumbnail flow, battery, transfer mode.
"""

from enum import IntEnum

# ── Services / characteristics ────────────────────────────────────────────
SERVICE_SERIAL = "de5bf728-d711-4e47-af26-65e3012a5dc7"   # active channel
CHAR_SERIAL_WRITE = "de5bf72a-d711-4e47-af26-65e3012a5dc7"
CHAR_SERIAL_NOTIFY = "de5bf729-d711-4e47-af26-65e3012a5dc7"

SERVICE_SMALL = "6e40fff0-b5a3-f393-e0a9-e50e24dcca9e"    # QCSDK "small data"
SERVICE_JIELI = "0000ae30-0000-1000-8000-00805f9b34fb"    # JieLi ae01/ae02 UART
SERVICE_JIELI_DFU = "0000ae3a-0000-1000-8000-00805f9b34fb"
SERVICE_PAIR = "00003802-0000-1000-8000-00805f9b34fb"
SERVICE_LEGACY = "7905fff0-b5ce-4e99-a40f-4b1e122d00d0"   # older QCSDK docs

HEYCYAN_SERVICES = {SERVICE_SERIAL, SERVICE_SMALL, SERVICE_LEGACY}
JIELI_SERVICES = {SERVICE_JIELI, SERVICE_JIELI_DFU}
KNOWN_SERVICES = HEYCYAN_SERVICES | JIELI_SERVICES | {SERVICE_PAIR}

NAME_HINTS = ["aimb", "m02s", "a02s", "m01", "heycyan", "cyan", "glass",
              "rdglass", "gdglass", "s1", "g1", "g5", "odm", "qc", "ai "]

MAGIC = 0xBC
CHUNK = 244


class Cmd(IntEnum):
    SYNC_TIME = 0x40
    GLASSES_CONTROL = 0x41
    BATTERY = 0x42
    DEVICE_INFO = 0x43
    GPT_UPLOAD = 0x59          # mic OPUS frames
    DATA_REPORTING = 0x73      # "photo ready" and other reports
    PICTURE_THUMBNAILS = 0xFD


class Mode(IntEnum):
    PHOTO = 0x01
    VIDEO = 0x02
    VIDEO_STOP = 0x03
    TRANSFER = 0x04
    AI_PHOTO = 0x06
    SPEECH_RECOGNITION = 0x07
    TRANSFER_STOP = 0x09
    SPEECH_RECOGNITION_STOP = 0x0B
    FIND_DEVICE = 0x0D


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc & 0xFFFF


def build_packet(cmd: int, payload: bytes = b"") -> bytes:
    n = len(payload)
    crc = crc16_modbus(payload) if payload else 0xFFFF
    return bytes([MAGIC, cmd & 0xFF, n & 0xFF, n >> 8, crc & 0xFF, crc >> 8]) + payload


def parse_packet(data: bytes):
    if len(data) < 6 or data[0] != MAGIC:
        return None
    n = data[2] | (data[3] << 8)
    if len(data) < 6 + n:
        return None
    return data[1], bytes(data[6:6 + n])


def control(mode: int, *extra: int) -> bytes:
    return bytes([0x02, 0x01, mode, *extra])


def ai_photo(thumb_size: int = 0x02) -> bytes:
    return control(Mode.AI_PHOTO, thumb_size, thumb_size, 0x02)
