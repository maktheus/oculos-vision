"""BLE side: scan, probe (GATT dump + family detection), thumbnail capture."""

import asyncio
import json
import logging
import time
from typing import Optional

from bleak import BleakClient, BleakScanner

from . import protocol as P

log = logging.getLogger("oculos.ble")


# ── Scan ──────────────────────────────────────────────────────────────────
async def scan(timeout: float = 8.0, show_all: bool = False) -> list[dict]:
    seen: dict[str, dict] = {}

    def on_adv(dev, adv):
        name = dev.name or adv.local_name or ""
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        known = sorted(set(uuids) & P.KNOWN_SERVICES)
        hint = any(h in name.lower() for h in P.NAME_HINTS) if name else False
        e = seen.setdefault(dev.address, {"address": dev.address})
        e.update(name=name or e.get("name", ""), rssi=adv.rssi, uuids=uuids,
                 known_services=known, name_hint=hint,
                 manufacturer={str(k): v.hex() for k, v in (adv.manufacturer_data or {}).items()})

    async with BleakScanner(detection_callback=on_adv):
        await asyncio.sleep(timeout)

    out = sorted(seen.values(), key=lambda d: d.get("rssi", -999), reverse=True)
    if not show_all:
        out = [d for d in out if d["known_services"] or d["name_hint"] or d["name"]]
    return out


# ── Probe ─────────────────────────────────────────────────────────────────
async def probe(address: str) -> dict:
    async with BleakClient(address, timeout=20.0) as c:
        services = []
        for s in c.services:
            services.append({
                "uuid": s.uuid.lower(), "description": s.description,
                "chars": [{"uuid": ch.uuid.lower(), "props": list(ch.properties)}
                          for ch in s.characteristics],
            })
        uuids = {s["uuid"] for s in services}
        if P.SERVICE_SERIAL in uuids:
            family = "heycyan"
        elif uuids & P.HEYCYAN_SERVICES:
            family = "heycyan-variant"
        elif uuids & P.JIELI_SERVICES:
            family = "jieli-generic (provavelmente RDGlass/outro OEM)"
        else:
            family = "desconhecida"
        return {"address": address, "mtu": c.mtu_size, "family": family, "services": services}


# ── HeyCyan client ────────────────────────────────────────────────────────
class HeyCyan:
    def __init__(self, address: str):
        self.address = address
        self.client: Optional[BleakClient] = None
        self._buf = bytearray()
        self._need = 0
        self._thumb: Optional[bytes] = None
        self._thumb_evt = asyncio.Event()
        self._ready_evt = asyncio.Event()
        self.battery = -1

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *a):
        await self.disconnect()

    async def connect(self):
        self.client = BleakClient(self.address, timeout=20.0)
        await self.client.connect()
        chars = {ch.uuid.lower(): ch for s in self.client.services for ch in s.characteristics}
        self._w = chars.get(P.CHAR_SERIAL_WRITE)
        n = chars.get(P.CHAR_SERIAL_NOTIFY)
        if not self._w or not n:
            raise RuntimeError("Canal serial de5bf72a/de5bf729 não encontrado: não é família HeyCyan")
        await self.client.start_notify(n, self._on_notify)
        log.info("conectado, MTU=%s", self.client.mtu_size)

    async def disconnect(self):
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    async def send(self, cmd: int, payload: bytes = b""):
        pkt = P.build_packet(cmd, payload)
        for i in range(0, len(pkt), P.CHUNK):
            await self.client.write_gatt_char(self._w, pkt[i:i + P.CHUNK], response=False)

    def _on_notify(self, _ch, data: bytearray):
        if data and data[0] == P.MAGIC and len(data) >= 6:
            total = (data[2] | data[3] << 8) + 6
            if len(data) >= total:
                return self._handle(bytes(data))
            self._buf, self._need = bytearray(data), total
        elif self._buf:
            self._buf.extend(data)
            if len(self._buf) >= self._need:
                pkt, self._buf, self._need = bytes(self._buf), bytearray(), 0
                self._handle(pkt)

    def _handle(self, pkt: bytes):
        parsed = P.parse_packet(pkt)
        if not parsed:
            return
        cmd, payload = parsed
        log.debug("RX 0x%02X %s", cmd, payload[:32].hex())
        if cmd == P.Cmd.DATA_REPORTING:
            self._ready_evt.set()
        elif cmd == P.Cmd.PICTURE_THUMBNAILS and payload:
            j = payload.find(b"\xff\xd8")
            self._thumb = payload[j:] if j >= 0 else payload
            self._thumb_evt.set()
        elif cmd == P.Cmd.BATTERY and payload:
            self.battery = payload[0]

    async def get_battery(self) -> int:
        await self.send(P.Cmd.BATTERY)
        await asyncio.sleep(0.4)
        return self.battery

    async def find(self):
        await self.send(P.Cmd.GLASSES_CONTROL, P.control(P.Mode.FIND_DEVICE))

    async def capture_thumbnail(self, size: int = 0x02, timeout: float = 10.0) -> tuple[Optional[bytes], dict]:
        """AI photo -> wait 0x73 -> request 0xFD -> JPEG. Returns (jpeg, timings_ms)."""
        t0 = time.perf_counter()
        self._thumb, self._thumb_evt, self._ready_evt = None, asyncio.Event(), asyncio.Event()
        await self.send(P.Cmd.GLASSES_CONTROL, P.ai_photo(size))
        try:
            await asyncio.wait_for(self._ready_evt.wait(), 5.0)
        except asyncio.TimeoutError:
            log.warning("sem 0x73 (photo ready) em 5s, pedindo thumbnail mesmo assim")
        t1 = time.perf_counter()
        await self.send(P.Cmd.PICTURE_THUMBNAILS)
        try:
            await asyncio.wait_for(self._thumb_evt.wait(), timeout)
        except asyncio.TimeoutError:
            return None, {"shutter_ms": (t1 - t0) * 1e3}
        t2 = time.perf_counter()
        return self._thumb, {"shutter_ms": (t1 - t0) * 1e3, "ble_transfer_ms": (t2 - t1) * 1e3}


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
