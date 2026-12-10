"""Chip-on-board detection mode: reuses the same preprocess->detect->NMS
pipeline as people.py, but counts ALL classes from a (separately trained)
PCB/component detector instead of filtering to "person".

No trained model ships with this repo yet — see docs/setup_guide.md for
the literature/dataset review and how to drop a trained
`models/pcb_<imgsz>.onnx` in place to activate this mode for real.
"""

import time

import cv2
import numpy as np

from .preprocess import PreCfg, preprocess
from .people import _nms


class ChipCounter:
    """Same shape of result as PeopleCounter.count(), but counts every
    detected class (e.g. IC, capacitor, resistor, connector, ...) instead
    of only "person". Intended for a PCB-component ONNX model loaded via
    Detector(model_name="pcb", ...)."""

    def __init__(self, detector_for, pre: PreCfg, imgsz: int = 640, tta: bool = False,
                 conf: float = 0.25, iou: float = 0.45):
        self.detector_for = detector_for
        self.pre, self.imgsz, self.tta = pre, imgsz, tta
        self.conf, self.iou = conf, iou

    def count(self, img):
        t0 = time.perf_counter()
        proc, scale, info = preprocess(img, self.pre)
        det = self.detector_for(self.imgsz)
        dets, tm = det.detect(proc, classes=None)
        infer_ms = tm["inference_ms"]
        if self.tta:
            fd, tm2 = det.detect(cv2.flip(proc, 1), classes=None)
            infer_ms += tm2["inference_ms"]
            W = proc.shape[1]
            for d in fd:
                x1, y1, x2, y2 = d["box"]
                d["box"] = [W - x2, y1, W - x1, y2]
            dets = dets + fd
        boxes = [d["box"] for d in dets]
        scores = [d["conf"] for d in dets]
        keep = _nms(boxes, scores, self.iou)
        chips = []
        for i in keep:
            d = dets[i]
            if d["conf"] < self.conf:
                continue
            box = [c / scale for c in d["box"]]
            chips.append({"box": box, "conf": d["conf"], "cls": d["cls"], "name": d["name"]})
        chips.sort(key=lambda c: c["conf"], reverse=True)
        timings = {"preprocess_ms": info["ms"], "inference_ms": infer_ms,
                   "chips_total_ms": (time.perf_counter() - t0) * 1e3}
        return {"count": len(chips), "people": chips, "others": [],
                "processed": proc, "pre_steps": info["steps"], "timings": timings}


def chip_sentence(chips) -> str:
    if not chips:
        return "Nenhum componente detectado na placa."
    by_name: dict[str, int] = {}
    for c in chips:
        by_name[c["name"]] = by_name.get(c["name"], 0) + 1
    parts = [f"{v}x {k}" for k, v in sorted(by_name.items(), key=lambda kv: -kv[1])]
    head = f"{len(chips)} componente(s) detectado(s) na placa"
    return f"{head}: " + ", ".join(parts[:6]) + ("." if len(parts) <= 6 else ", ...")
