"""BLE side: scan, probe (GATT dump + family detection), thumbnail capture."""

import asyncio
import json
import logging
import time
from typing import Optional

from bleak import BleakClient, BleakScanner

from . import protocol as P
from . import protocol_rdbk as RB

log = logging.getLogger("oculos.ble")


class WrongProtocol(RuntimeError):
    """BLE conectou, mas o serviço/característica esperado não existe —
    sinal de que o dispositivo fala outra família de protocolo."""


def _request_fast_connection(client: BleakClient):
    """Pede ao Windows (11+) o intervalo de conexão BLE mais agressivo
    suportado (preset "throughput_optimized" da WinRT, 12 unidades = 15ms —
    não existe forma pública de pedir um valor customizado menor). Testado
    em bancada (ver docs/investigacao_protocolo_ble.md seção 11): o
    intervalo já vinha negociado em 15ms por padrão com estes óculos (nada
    a ganhar aí), mas pedir explicitamente ainda reduziu o tempo de captura
    em ~10-15% na prática (talvez por apertar o supervision timeout). Só
    funciona no backend WinRT (Windows); em outro SO é um no-op seguro.
    Mantém a referência retornada viva (WinRT reverte ao normal se o objeto
    for coletado pelo GC) — por isso o chamador guarda e fecha no disconnect."""
    backend = getattr(client, "_backend", None)
    requester = getattr(backend, "_requester", None)
    if requester is None:
        return None
    try:
        from winrt.windows.devices.bluetooth import BluetoothLEPreferredConnectionParameters as P
        return requester.request_preferred_connection_parameters(P.throughput_optimized)
    except Exception as e:
        log.debug("não consegui pedir parâmetros de conexão BLE mais rápidos (%s) — seguindo com o padrão", e)
        return None


async def _connect_with_retry(client: BleakClient, attempts: int = 3, backoff: float = 1.0):
    """Pareamento BLE é instável por natureza (adapter ocupado, dispositivo
    só aceita 1 conexão por vez, rádio ainda "acordando"). Tenta de novo com
    backoff crescente em vez de falhar na primeira tentativa — isso era o
    ponto mais 'rústico' do fluxo original."""
    last_err = None
    for i in range(1, attempts + 1):
        try:
            await client.connect()
            return
        except Exception as e:
            last_err = e
            log.warning("connect() falhou (tentativa %d/%d): %s", i, attempts, e)
            if i < attempts:
                await asyncio.sleep(backoff * i)
    raise RuntimeError(
        f"Não conectou após {attempts} tentativas: {last_err}. "
        f"Verifique se o app do celular está fechado (óculos aceitam só 1 conexão BLE) "
        f"e se os óculos estão ligados e no alcance.") from last_err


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
        elif RB.SERVICE_RDBK in uuids:
            family = "rdbk"   # RD Glass / RDBluetoothSDK — ver docs/investigacao_protocolo_ble.md
        elif uuids & P.JIELI_SERVICES:
            family = "jieli-generic (provavelmente outro OEM)"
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
        await _connect_with_retry(self.client)
        chars = {ch.uuid.lower(): ch for s in self.client.services for ch in s.characteristics}
        self._w = chars.get(P.CHAR_SERIAL_WRITE)
        n = chars.get(P.CHAR_SERIAL_NOTIFY)
        if not self._w or not n:
            raise WrongProtocol("Canal serial de5bf72a/de5bf729 não encontrado: não é família HeyCyan")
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


class RDBKGlasses:
    """Client for the "RD Glass" / RDBluetoothSDK protocol (service 0000fa00,
    magic 0xED) — see docs/investigacao_protocolo_ble.md. Covers battery and
    the Wi-Fi/FTP hand-off; there is no BLE "take photo" command in this
    family, capture is triggered by the glasses' own physical button."""

    def __init__(self, address: str):
        self.address = address
        self.client: Optional[BleakClient] = None
        self._w = None
        self._seq = 0
        self._buf = bytearray()
        self._waiters: dict[int, asyncio.Future] = {}
        self._frag_cmd: Optional[int] = None
        self._frag_buf = bytearray()
        self._conn_param_request = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._cmd_lock = asyncio.Lock()
        self.battery = -1

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *a):
        await self.disconnect()

    async def connect(self):
        self.client = BleakClient(self.address, timeout=20.0)
        await _connect_with_retry(self.client)
        chars = {ch.uuid.lower(): ch for s in self.client.services for ch in s.characteristics}
        self._w = chars.get(RB.CHAR_RDBK_WRITE)
        n = chars.get(RB.CHAR_RDBK_NOTIFY)
        if not self._w or not n:
            raise WrongProtocol("Serviço 0000fa00/ea01/ea02 não encontrado: não é família RD Glass")
        await self.client.start_notify(n, self._on_notify)
        self._conn_param_request = _request_fast_connection(self.client)
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())
        log.info("RD Glass conectado, MTU=%s", self.client.mtu_size)

    async def _keepalive_loop(self):
        """Sem tráfego, a conexão BLE "dorme" (intervalo de conexão volta a
        ficar lento) entre um clique e o próximo — foi medido: um único ping
        de "acordar" bem antes do BKTestCamera (em capture_live) não é
        suficiente depois de alguns segundos realmente parado, e a 1ª
        tentativa de foto continua truncando quase sempre nesse caso (só não
        aparecia nos testes em loop rápido, que não dão tempo da conexão
        "dormir" entre uma captura e outra). Mantém um ping bem leve
        (bateria) rodando o tempo todo enquanto conectado, pra conexão nunca
        ficar tempo demais sem tráfego."""
        try:
            while True:
                await asyncio.sleep(4.0)
                try:
                    await self.send(RB.Cmd.BKGetBatteryInfo, wait=2.0)
                except Exception:
                    pass
        except asyncio.CancelledError:
            pass

    async def disconnect(self):
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        if self._conn_param_request is not None:
            try:
                self._conn_param_request.close()
            except Exception:
                pass
            self._conn_param_request = None
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    async def send(self, cmd: RB.Cmd, payload: bytes = b"", wait: float = 3.0) -> Optional[bytes]:
        """Send a command and wait for the matching response cmd (same id).
        Returns the response payload, or None on timeout.

        Serializado com um lock: o dispositivo só conversa um comando por
        vez, e _on_notify só remonta UMA resposta fragmentada por vez
        (self._frag_cmd/self._frag_buf). Sem isso o ping de keepalive podia
        disparar no meio da transferência grande do BKTestCamera e embaralhar
        a remontagem — piorando o truncamento em vez de ajudar."""
        async with self._cmd_lock:
            fut = asyncio.get_event_loop().create_future()
            self._waiters[int(cmd)] = fut
            for frame in RB.build_frames(int(cmd), payload, self._seq):
                self._seq = (self._seq + 1) % 256
                await self.client.write_gatt_char(self._w, frame, response=True)
            try:
                return await asyncio.wait_for(fut, wait)
            except asyncio.TimeoutError:
                log.warning("sem resposta para cmd=%s em %.1fs", cmd, wait)
                return None
            finally:
                self._waiters.pop(int(cmd), None)

    def _on_notify(self, _ch, data: bytearray):
        # BKTestCamera (foto ao vivo via BLE, ver RB.Cmd.BKTestCamera) chega
        # fragmentada em várias notificações com o mesmo cmd id: flag 0xC0
        # ("mais vem") em todas menos a última (0x40). Remonta antes de despachar.
        parsed = RB.parse_frame_flagged(bytes(data))
        if not parsed:
            log.debug("RX (não reconhecido): %s", bytes(data).hex())
            return
        flag, cmd, chunk = parsed
        if flag & RB.FLAG_MORE_BIT:
            if self._frag_cmd not in (None, cmd):
                log.warning("fragmento de cmd=%s chegou com remontagem de cmd=%s pendente; descartando a anterior", cmd, self._frag_cmd)
                self._frag_buf.clear()
            self._frag_cmd = cmd
            self._frag_buf.extend(chunk)
            return
        if self._frag_cmd == cmd:
            self._frag_buf.extend(chunk)
            payload = bytes(self._frag_buf)
            self._frag_cmd, self._frag_buf = None, bytearray()
        else:
            payload = chunk
        log.debug("RX cmd=%s payload=%d bytes", cmd, len(payload))
        if cmd == RB.Cmd.BKGetBatteryInfo and payload:
            self.battery = payload[0]
        fut = self._waiters.get(cmd)
        if fut and not fut.done():
            fut.set_result(payload)

    async def get_battery(self) -> int:
        payload = await self.send(RB.Cmd.BKGetBatteryInfo)
        if payload:
            self.battery = payload[0]
        return self.battery

    async def find(self):
        # Não achei comando de "bipar" na tabela RDCommandType decompilada;
        # sem efeito por ora.
        log.info("find() não é suportado no protocolo RD Glass — ignorado")

    async def get_network_status(self) -> Optional[dict]:
        payload = await self.send(RB.Cmd.BKGetNetworkStatus, wait=5.0)
        return RB.network_status(payload) if payload else None

    async def control_wifi(self, mode: RB.WifiMode, enabled: bool) -> Optional[bytes]:
        return await self.send(RB.Cmd.BKControlWifi, bytes([mode, 1 if enabled else 0]), wait=5.0)

    async def start_ap(self) -> Optional[bytes]:
        return await self.send(RB.Cmd.BKStartAP, wait=5.0)

    async def control_ftp(self, action: RB.FTPAction) -> Optional[bytes]:
        return await self.send(RB.Cmd.BKControlFTP, bytes([action]), wait=5.0)

    async def set_media_trigger(self, task: RB.MediaTaskType, enabled: bool) -> Optional[bytes]:
        return await self.send(RB.Cmd.BKSetMediaTrigger, bytes([task, 1 if enabled else 0]))

    async def get_media_trigger(self) -> Optional[bytes]:
        return await self.send(RB.Cmd.BKGetMediaTrigger)

    async def capture_live(self, timeout: float = 15.0, attempts: int = 2) -> tuple[Optional[bytes], dict]:
        """Dispara BKTestCamera: tira uma foto AO VIVO e a recebe inteira por
        BLE, sem botão físico e sem a troca de Wi-Fi/FTP. Não documentado
        pelo app oficial como "tirar foto" — foi achado testando o comando
        de diagnóstico de câmera (ver docs/investigacao_protocolo_ble.md,
        seção 10). Retorna (jpeg, timings), mesmo formato de
        capture_thumbnail().

        Às vezes 1-2 fragmentos BLE do final da foto se perdem (notificação
        sem confirmação, sem retransmissão) e o JPEG chega truncado — decodifica
        como imagem cortada/corrompida. Antes isso era devolvido como se fosse
        sucesso; agora tenta de novo (o comando aceita ser chamado em sequência)
        e só desiste depois de `attempts` tentativas, devolvendo erro para o
        chamador cair no fallback Wi-Fi/FTP em vez de analisar foto quebrada.

        Hipótese testada: a 1ª tentativa trunca quase sempre (praticamente
        toda vez — cada tentativa extra é um OBTURADOR REAL de novo, não um
        reenvio), e a 2ª costuma vir completa. Isso bate com a conexão BLE
        estar "dormindo" (intervalo de conexão lento) e só acelerar depois do
        primeiro tráfego grande. Manda um comando bem leve (bateria) antes do
        comando pesado pra "acordar" a conexão sem gastar um obturador real."""
        t0 = time.perf_counter()
        last_err = "sem resposta"
        try:
            await self.send(RB.Cmd.BKGetBatteryInfo, wait=3.0)
        except Exception:
            pass
        for i in range(1, attempts + 1):
            log.warning("BKTestCamera: disparando obturador real (tentativa %d/%d)", i, attempts)
            payload = await self.send(RB.Cmd.BKTestCamera, wait=timeout)
            if not payload:
                last_err = "BKTestCamera não respondeu"
                continue
            info = RB.test_camera_photo(payload)
            if not info or not info["jpeg"]:
                last_err = f"BKTestCamera: resposta inesperada ({len(payload)} bytes)"
                continue
            if not info["complete"]:
                log.warning("BKTestCamera: JPEG incompleto (%d de %d bytes declarados), tentativa %d/%d",
                            len(info["jpeg"]), info["declared_len"], i, attempts)
                last_err = f"JPEG incompleto ({len(info['jpeg'])}/{info['declared_len']} bytes)"
                continue
            t1 = time.perf_counter()
            return info["jpeg"], {"shutter_ms": (t1 - t0) * 1e3, "ble_transfer_ms": 0.0,
                                   "live": True, "width": info["width"], "height": info["height"],
                                   "attempts": i}
        return None, {"error": last_err, "shutter_ms": (time.perf_counter() - t0) * 1e3}

    async def capture_thumbnail(self, size: int = 0, timeout: float = 40.0) -> tuple[Optional[bytes], dict]:
        """Compatível com a interface do HeyCyan (mesmo retorno). `size` é
        ignorado (não existe "thumbnail" nesta família — é a foto em
        resolução cheia). Tenta primeiro capture_live() (foto ao vivo via
        BKTestCamera, ~1-2s, sem trocar a rede Wi-Fi do PC); se não
        responder, cai para o caminho Wi-Fi/FTP (foto já salva no cartão,
        dispara só no botão físico, ~4-5s) como rede de segurança."""
        jpeg, t = await self.capture_live(timeout=12.0)
        if jpeg:
            return jpeg, t
        log.warning("capture_live() falhou (%s), caindo para Wi-Fi/FTP", t.get("error", "?"))
        t0 = time.perf_counter()
        info = await self.enable_photo_wifi_ftp()
        if not info or info.get("status", 2) > 1:
            return None, {"error": "Não consegui ligar o Wi-Fi/FTP dos óculos"}
        t1 = time.perf_counter()
        from . import wifi_transfer
        try:
            jpeg = await wifi_transfer.fetch_latest_photo(
                info["ssid"], info["wifi_password"], info["ip"], info["ftp_port"],
                info["ftp_user"], info["ftp_password"])
        except Exception as e:
            log.warning("falha na transferência Wi-Fi/FTP: %s", e)
            return None, {"error": str(e), "shutter_ms": (t1 - t0) * 1e3}
        t2 = time.perf_counter()
        if not jpeg:
            return None, {"shutter_ms": (t1 - t0) * 1e3}
        return jpeg, {"shutter_ms": (t1 - t0) * 1e3, "ble_transfer_ms": (t2 - t1) * 1e3}

    async def enable_photo_wifi_ftp(self) -> Optional[dict]:
        """Turn on the glasses' own Wi-Fi hotspot + FTP server and read back
        the SSID/password/FTP credentials needed to pull photos over Wi-Fi.
        Does not download anything by itself."""
        await self.control_wifi(RB.WifiMode.Hotspot, True)
        await self.start_ap()
        await self.control_ftp(RB.FTPAction.Open)
        return await self.get_network_status()


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
