"""
Transferência de foto dos óculos "RD Glass" pela rede Wi-Fi/FTP que eles
abrem (ver docs/investigacao_protocolo_ble.md, seções 6 e 7).

Só Windows por enquanto (usa `netsh wlan` para trocar de rede). É frágil
de propósito: o Windows tende a voltar sozinho para uma rede com internet
assim que detecta que a dos óculos não tem — por isso o laço de conexão
tenta de novo em vez de confiar numa única chamada, e sempre tenta voltar
para a rede original no final, mesmo se a transferência falhar.
"""

import asyncio
import ftplib
import io
import logging
import os
import subprocess
import sys
import tempfile
import time
from typing import Optional

log = logging.getLogger("oculos.wifi")


def _netsh(*args) -> str:
    return subprocess.run(["netsh", "wlan", *args], capture_output=True,
                           text=True, encoding="cp850", errors="replace").stdout


def _current_ssid() -> Optional[str]:
    for line in _netsh("show", "interfaces").splitlines():
        line = line.strip()
        if line.startswith("SSID") and "BSSID" not in line:
            return line.split(":", 1)[1].strip()
    return None


def _add_profile(ssid: str, password: str):
    xml = f'''<?xml version="1.0"?>
<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">
    <name>{ssid}</name>
    <SSIDConfig><SSID><name>{ssid}</name></SSID></SSIDConfig>
    <connectionType>ESS</connectionType>
    <connectionMode>manual</connectionMode>
    <MSM><security>
        <authEncryption><authentication>WPA2PSK</authentication><encryption>AES</encryption><useOneX>false</useOneX></authEncryption>
        <sharedKey><keyType>passPhrase</keyType><protected>false</protected><keyMaterial>{password}</keyMaterial></sharedKey>
    </security></MSM>
</WLANProfile>'''
    path = os.path.join(tempfile.gettempdir(), f"oculos_vision_{ssid}.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    _netsh("add", "profile", f"filename={path}")


def _fetch_latest_jpeg(host: str, port: int, user: str, password: str, timeout: float = 5.0) -> Optional[bytes]:
    ftp = ftplib.FTP()
    ftp.connect(host, port, timeout=timeout)
    ftp.login(user, password)
    try:
        files = sorted(f for f in ftp.nlst("/") if f.lower().endswith((".jpg", ".jpeg")))
        if not files:
            return None
        latest = files[-1]
        buf = io.BytesIO()
        ftp.retrbinary(f"RETR {latest}", buf.write)
        return buf.getvalue()
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


def fetch_latest_photo_sync(ssid: str, password: str, host: str, port: int,
                             user: str, ftp_password: str,
                             connect_timeout: float = 25.0) -> Optional[bytes]:
    if sys.platform != "win32":
        raise RuntimeError("Transferência por Wi-Fi só implementada no Windows (usa netsh)")
    original_ssid = _current_ssid()
    _add_profile(ssid, password)
    jpeg = None
    deadline = time.time() + connect_timeout
    last_connect = 0.0
    try:
        _netsh("connect", f"name={ssid}")
        last_connect = time.time()
        while time.time() < deadline:
            if _current_ssid() == ssid:
                try:
                    jpeg = _fetch_latest_jpeg(host, port, user, ftp_password)
                    break
                except Exception as e:
                    log.warning("FTP falhou (%s), tentando de novo", e)
            elif time.time() - last_connect > 2.5:
                _netsh("connect", f"name={ssid}")
                last_connect = time.time()
            time.sleep(0.3)
    finally:
        if original_ssid:
            _netsh("connect", f"name={original_ssid}")
    return jpeg


async def fetch_latest_photo(ssid: str, password: str, host: str, port: int,
                              user: str, ftp_password: str) -> Optional[bytes]:
    return await asyncio.to_thread(fetch_latest_photo_sync, ssid, password, host, port, user, ftp_password)
