"""People counting: preprocess -> detect (optional flip TTA) -> person-only NMS -> count."""

import time

import cv2
import numpy as np

from .preprocess import PreCfg, preprocess

PERSON = 0


def _nms(boxes, scores, iou):
    if not boxes:
        return []
    xywh = [[b[0], b[1], b[2] - b[0], b[3] - b[1]] for b in boxes]
    return list(np.array(cv2.dnn.NMSBoxes(xywh, scores, 0.0, iou)).flatten())


class PeopleCounter:
    def __init__(self, detector_for, pre: PreCfg, imgsz: int = 640, tta: bool = True,
                 conf: float = 0.25, iou: float = 0.5, min_h_frac: float = 0.0):
        self.detector_for = detector_for          # callable(imgsz) -> Detector
        self.pre, self.imgsz, self.tta = pre, imgsz, tta
        self.conf, self.iou, self.min_h_frac = conf, iou, min_h_frac

    def raw_people(self, img, want_others=False):
        """All person candidates (any conf) in ORIGINAL image coords + other dets + timings."""
        t0 = time.perf_counter()
        proc, scale, info = preprocess(img, self.pre)
        det = self.detector_for(self.imgsz)
        dets, tm = det.detect(proc, classes=None if want_others else (PERSON,))
        boxes = [d["box"] for d in dets if d["cls"] == PERSON]
        scores = [d["conf"] for d in dets if d["cls"] == PERSON]
        others = [d for d in dets if d["cls"] != PERSON]
        infer_ms = tm["inference_ms"]
        if self.tta:
            W = proc.shape[1]
            fd, tm2 = det.detect(cv2.flip(proc, 1), classes=(PERSON,))
            infer_ms += tm2["inference_ms"]
            for d in fd:
                if d["cls"] == PERSON:
                    x1, y1, x2, y2 = d["box"]
                    boxes.append([W - x2, y1, W - x1, y2]); scores.append(d["conf"])
        keep = _nms(boxes, scores, self.iou)
        people = [{"box": [c / scale for c in boxes[i]], "conf": scores[i]} for i in keep]
        for o in others:
            o["box"] = [c / scale for c in o["box"]]
        timings = {"preprocess_ms": info["ms"], "inference_ms": infer_ms,
                   "people_total_ms": (time.perf_counter() - t0) * 1e3}
        return people, others, proc, info, timings

    def count(self, img, want_others=True):
        people, others, proc, info, t = self.raw_people(img, want_others)
        H = img.shape[0]
        people = [p for p in people if p["conf"] >= self.conf
                  and (p["box"][3] - p["box"][1]) >= self.min_h_frac * H]
        people.sort(key=lambda p: p["conf"], reverse=True)
        return {"count": len(people), "people": people, "others": others,
                "processed": proc, "pre_steps": info["steps"], "timings": t}
