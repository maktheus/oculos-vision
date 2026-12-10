"""Fast object detection: YOLO11n exported to ONNX, run with onnxruntime (no torch)."""

import ast
import os
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

MODELS = Path(__file__).resolve().parent.parent / "models"


class Detector:
    def __init__(self, imgsz: int = 320, conf: float = 0.25, iou: float = 0.45, threads: int = 0,
                 model_name: str = "yolo11n"):
        path = MODELS / f"{model_name}_{imgsz}.onnx"
        if not path.exists():
            raise FileNotFoundError(
                f"Modelo '{path.name}' não encontrado em models/. "
                f"Veja docs/setup_guide.md para treinar/baixar um modelo para '{model_name}'.")
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = threads or max(1, (os.cpu_count() or 2))
        providers = [p for p in ("CoreMLExecutionProvider", "DmlExecutionProvider",
                                 "CUDAExecutionProvider", "CPUExecutionProvider")
                     if p in ort.get_available_providers()]
        if os.environ.get("OCULOS_CPU_ONLY"):
            providers = ["CPUExecutionProvider"]
        self.sess = ort.InferenceSession(str(path), so, providers=providers)
        self.provider = self.sess.get_providers()[0]
        self.input = self.sess.get_inputs()[0].name
        self.imgsz, self.conf, self.iou = imgsz, conf, iou
        meta = self.sess.get_modelmeta().custom_metadata_map
        self.names = ast.literal_eval(meta["names"]) if "names" in meta else {i: str(i) for i in range(80)}
        self.detect(np.zeros((imgsz, imgsz, 3), np.uint8))  # warm-up

    def _letterbox(self, img):
        h, w = img.shape[:2]
        r = min(self.imgsz / h, self.imgsz / w)
        nh, nw = round(h * r), round(w * r)
        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR if r < 1 else cv2.INTER_CUBIC)
        top, left = (self.imgsz - nh) // 2, (self.imgsz - nw) // 2
        canvas = np.full((self.imgsz, self.imgsz, 3), 114, np.uint8)
        canvas[top:top + nh, left:left + nw] = resized
        return canvas, r, left, top

    def detect(self, img_bgr: np.ndarray, classes=None):
        """Returns (detections, timings_ms). detection = dict(cls, name, conf, box=[x1,y1,x2,y2]).
        classes: optional iterable of class ids to keep (filtered before NMS, faster)."""
        t0 = time.perf_counter()
        h, w = img_bgr.shape[:2]
        lb, r, dx, dy = self._letterbox(img_bgr)
        blob = np.ascontiguousarray(lb[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        t1 = time.perf_counter()
        out = self.sess.run(None, {self.input: blob})[0][0].T     # (N, 84)
        t2 = time.perf_counter()
        scores = out[:, 4:]
        cls = scores.argmax(1)
        conf = scores[np.arange(len(cls)), cls]
        keep = conf >= self.conf
        if classes is not None:
            keep &= np.isin(cls, list(classes))
        boxes, cls, conf = out[keep, :4], cls[keep], conf[keep]
        dets = []
        if len(conf):
            xywh = boxes.copy()
            xywh[:, 0] -= xywh[:, 2] / 2
            xywh[:, 1] -= xywh[:, 3] / 2
            idx = cv2.dnn.NMSBoxesBatched(xywh.tolist(), conf.tolist(), cls.tolist(), self.conf, self.iou)
            for i in np.array(idx).flatten():
                x, y, bw, bh = xywh[i]
                x1 = np.clip((x - dx) / r, 0, w); y1 = np.clip((y - dy) / r, 0, h)
                x2 = np.clip((x + bw - dx) / r, 0, w); y2 = np.clip((y + bh - dy) / r, 0, h)
                dets.append({"cls": int(cls[i]), "name": self.names[int(cls[i])], "conf": float(conf[i]),
                             "box": [float(x1), float(y1), float(x2), float(y2)]})
        t3 = time.perf_counter()
        return dets, {"preprocess_ms": (t1 - t0) * 1e3, "inference_ms": (t2 - t1) * 1e3,
                      "postprocess_ms": (t3 - t2) * 1e3}


def decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("imagem inválida/corrompida")
    return img


def annotate(img, dets, labels_pt=None):
    out = img.copy()
    for d in dets:
        x1, y1, x2, y2 = map(int, d["box"])
        name = labels_pt(d["cls"]) if labels_pt else d["name"]
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 255), 2)
        cv2.putText(out, f"{name} {d['conf']:.2f}", (x1, max(12, y1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 200, 255), 1, cv2.LINE_AA)
    return out
