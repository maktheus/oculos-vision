"""Modo placa: localiza chips (CIs) e componentes numa foto de PCB.

Dois backends:
  * "modelo": YOLO ONNX treinado em PCB em models/pcb_components.onnx (nomes das classes vêm
    do metadata do ONNX; imgsz via OCULOS_BOARD_IMGSZ, padrão 640). Preciso, mas o arquivo não
    vem no repositório (treine/exporte um, ex. dataset de componentes de PCB).
  * "heurístico": visão clássica (OpenCV). Acha corpos escuros e retangulares (encapsulamento
    de CI/SMD) e separa por tamanho. Gera CANDIDATOS, não identifica o modelo do chip.
Precisa de foto em resolução cheia: o thumbnail BLE (~128 px) não tem detalhe para isso.
"""

import os
import time
from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "pcb_components.onnx"

# Rótulos em PT para nomes comuns de datasets de PCB; o que não estiver aqui passa como veio.
PT_NAMES = {"ic": "chip (CI)", "chip": "chip (CI)", "capacitor": "capacitor", "resistor": "resistor",
            "led": "LED", "diode": "diodo", "transistor": "transistor", "inductor": "indutor",
            "connector": "conector", "crystal": "cristal", "button": "botão", "switch": "chave",
            "battery": "bateria", "jumper": "jumper", "potentiometer": "potenciômetro"}

KIND_CHIP, KIND_SMD = "chip (CI)", "componente SMD"


def _heuristic(img: np.ndarray, max_side: int = 1280):
    h0, w0 = img.shape[:2]
    s = min(1.0, max_side / max(h0, w0))
    work = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img
    h, w = work.shape[:2]
    blur = cv2.GaussianBlur(work, (5, 5), 0)
    v = cv2.cvtColor(blur, cv2.COLOR_BGR2HSV)[:, :, 2]
    gray = cv2.cvtColor(blur, cv2.COLOR_BGR2GRAY)
    block = (max(31, h // 8) // 2) * 2 + 1
    local_dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, 18)
    mask = cv2.bitwise_and(local_dark, (v < 110).astype(np.uint8) * 255)
    k = max(3, round(max(h, w) / 300)) | 1
    kern = cv2.getStructuringElement(cv2.MORPH_RECT, (k, k))
    mask = cv2.morphologyEx(cv2.morphologyEx(mask, cv2.MORPH_OPEN, kern), cv2.MORPH_CLOSE, kern)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        area = cv2.contourArea(c)
        frac = area / (h * w)
        if frac < 0.0003 or frac > 0.30:
            continue
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(c)
        if min(rw, rh) < 4:
            continue
        rect = rw * rh
        fill, aspect = area / rect, max(rw, rh) / min(rw, rh)
        if fill < 0.80 or aspect > 4.5:
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        kind = KIND_CHIP if frac >= 0.004 and aspect <= 2.5 else KIND_SMD
        conf = float(np.clip(0.4 + 0.5 * (fill - 0.8) / 0.2 + (0.1 if kind == KIND_CHIP else 0) - 0.05 * max(0, aspect - 2), 0.05, 0.95))
        out.append({"kind": kind, "label": kind, "conf": conf,
                    "box": [x / s, y / s, (x + bw) / s, (y + bh) / s]})
    return out


class BoardAnalyzer:
    def __init__(self, conf: float = 0.25):
        self.conf = conf
        self.det = None
        if MODEL_PATH.exists():
            from .vision import Detector
            self.det = Detector(imgsz=int(os.environ.get("OCULOS_BOARD_IMGSZ", 640)), conf=0.05, model=MODEL_PATH)
        self.backend = "modelo" if self.det else "heurístico"

    def analyze(self, img: np.ndarray, conf: float | None = None):
        conf = self.conf if conf is None else conf
        t0 = time.perf_counter()
        if self.det:
            dets, _ = self.det.detect(img)
            items = []
            for d in dets:
                if d["conf"] < conf:
                    continue
                name = str(d["name"]).lower()
                label = PT_NAMES.get(name, d["name"])
                items.append({"kind": KIND_CHIP if name in ("ic", "chip") else label, "label": label,
                              "conf": d["conf"], "box": d["box"]})
        else:
            items = [i for i in _heuristic(img) if i["conf"] >= conf]
        items.sort(key=lambda i: i["conf"], reverse=True)
        counts = {}
        for i in items:
            counts[i["label"]] = counts.get(i["label"], 0) + 1
        return {"items": items, "counts": counts, "backend": self.backend,
                "ms": (time.perf_counter() - t0) * 1e3}


def board_sentence(r: dict, w: int, h: int) -> str:
    if not r["items"]:
        return "Não identifiquei chips ou componentes. Aproxime a placa e use boa luz."
    parts = [f"{n} {k}" for k, n in sorted(r["counts"].items(), key=lambda kv: -kv[1])]
    txt = "Placa: " + ", ".join(parts) + "."
    if r["backend"] == "heurístico":
        txt += " (candidatos por visão clássica; sem modelo de PCB)"
    if max(w, h) <= 320:
        txt += " Imagem pequena demais: use a foto em resolução cheia."
    return txt


def draw_board(img, items, target=640):
    s = target / max(img.shape[:2])
    disp = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    for n, it in enumerate(items, 1):
        x1, y1, x2, y2 = [int(c * s) for c in it["box"]]
        col = (60, 220, 120) if it["kind"] == KIND_CHIP else (0, 180, 255)
        cv2.rectangle(disp, (x1, y1), (x2, y2), col, 2)
        cv2.putText(disp, str(n), (x1 + 2, max(12, y1 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
    return disp
