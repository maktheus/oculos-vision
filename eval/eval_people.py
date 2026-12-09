"""
Evaluate people-counting pre-processing on simulated BLE thumbnails.

dev  = coco128 (persons, YOLO labels)        -> choose threshold per config
test = Penn-Fudan (held-out, never in COCO)  -> report

Regimes simulate the glasses thumbnail: long side L px, JPEG quality Q (+ optional dark/noisy).
"""

import glob
import json
import os
import re
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from oculos_vision.vision import Detector            # noqa: E402
from oculos_vision.preprocess import PreCfg           # noqa: E402
from oculos_vision.people import PeopleCounter        # noqa: E402

D = __import__("os").environ.get("OV_DATA", "data")
OUT = "eval/results"
os.makedirs(OUT, exist_ok=True)

# ── datasets ──────────────────────────────────────────────────────────────
def load_coco128():
    items = []
    for p in sorted(glob.glob(f"{D}/coco128_x/coco128/images/train2017/*.jpg")):
        img = cv2.imread(p); h, w = img.shape[:2]
        lp = p.replace("/images/", "/labels/").replace(".jpg", ".txt")
        gt = []
        if os.path.exists(lp):
            for line in open(lp):
                c, cx, cy, bw, bh = map(float, line.split()[:5])
                if int(c) == 0:
                    gt.append([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h])
        items.append((os.path.basename(p), img, gt))
    return items


def load_pennfudan():
    items = []
    rx = re.compile(r"\((\d+), (\d+)\) - \((\d+), (\d+)\)")
    for p in sorted(glob.glob(f"{D}/pennfudan_repo/PNGImages/*.png")):
        name = os.path.basename(p)
        ann = f"{D}/pennfudan_repo/Annotation/{name.replace('.png', '.txt')}"
        gt = [list(map(float, m)) for line in open(ann) if line.startswith("Bounding box")
              for m in rx.findall(line)]
        items.append((name, cv2.imread(p), gt))
    return items


# ── degradation (simulated BLE thumbnail) ─────────────────────────────────
def degrade(img, long_side, q, dark=False, seed=0):
    h, w = img.shape[:2]
    s = long_side / max(h, w)
    out = cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    if dark:
        rng = np.random.default_rng(seed)
        out = ((out / 255.0) ** 2.2 * 255 * 0.8).astype(np.float32)
        out = np.clip(out + rng.normal(0, 4, out.shape), 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, q])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR), len(enc), s


REGIMES = {
    "tiny":      dict(long_side=128, q=30),             # ~1-2 KB, like the BLE thumbnail
    "tiny_dark": dict(long_side=128, q=30, dark=True),  # indoor / under-exposed
    "small":     dict(long_side=240, q=50),
}

CONFIGS = {
    "C0 baseline (raw, 320)":           (PreCfg(), 320, False),
    "C1 raw, 640":                      (PreCfg(), 640, False),
    "C2 raw, 640, TTA":                 (PreCfg(), 640, True),
    "C3 bilateral, 640":                (PreCfg(denoise="bilateral"), 640, False),
    "C4 nlm, 640":                      (PreCfg(denoise="nlm"), 640, False),
    "C5 nlm+gamma+clahe, 640":          (PreCfg(denoise="nlm", gamma=True, clahe=True), 640, False),
    "C6 nlm+up640+sharp, 640":          (PreCfg(denoise="nlm", upscale=640, sharpen=0.5), 640, False),
    "C7 nlm+gamma+up+sharp, 640":       (PreCfg(denoise="nlm", gamma=True, upscale=640, sharpen=0.5), 640, False),
    "C8 C7 + TTA":                      (PreCfg(denoise="nlm", gamma=True, upscale=640, sharpen=0.5), 640, True),
    "C9 bil+gamma+up+sharp + TTA":      (PreCfg(denoise="bilateral", gamma=True, upscale=640, sharpen=0.5), 640, True),
    "C10 nlm+gamma+clahe+up+sharp+TTA": (PreCfg(denoise="nlm", gamma=True, clahe=True, upscale=640, sharpen=0.5), 640, True),
}
THRESH = [0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50]


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0


def match(pred, gt, thr=0.5):
    used, tp = set(), 0
    for p in sorted(pred, key=lambda p: -p["conf"]):
        best, bj = 0, -1
        for j, g in enumerate(gt):
            if j not in used:
                v = iou(p["box"], g)
                if v > best: best, bj = v, j
        if best >= thr:
            used.add(bj); tp += 1
    return tp


def metrics(records, t):
    errs, exact, tp, npred, ngt = [], 0, 0, 0, 0
    for r in records:
        pred = [p for p in r["cands"] if p["conf"] >= t]
        n = len(pred)
        errs.append(abs(n - r["gt_n"])); exact += n == r["gt_n"]
        tp += match(pred, r["gt"]); npred += n; ngt += r["gt_n"]
    R = tp / max(ngt, 1); P = tp / max(npred, 1)
    return {"mae": float(np.mean(errs)), "exact": exact / len(records), "recall": R, "precision": P,
            "f1": 2 * P * R / max(P + R, 1e-9)}


import pickle

def run_chunk(split, reg):
    path = f"{OUT}/raw_{split}_{reg}.pkl"
    if os.path.exists(path):
        print("cached", path); return
    dets = {}
    detector_for = lambda s: dets[s] if s in dets else dets.setdefault(s, Detector(imgsz=s, conf=0.05))
    items = load_coco128() if split == "dev_coco128" else load_pennfudan()
    kw = REGIMES[reg]
    deg, sizes = [], []
    for i, (name, img, gt) in enumerate(items):
        d, nbytes, s = degrade(img, seed=i, **kw)
        deg.append((name, d, [[c * s for c in g] for g in gt])); sizes.append(nbytes)
    cfgs = CONFIGS if reg != "small" else {k: v for k, v in CONFIGS.items() if k.split()[0] in ("C0", "C1", "C8", "C9")}
    out = {"sizes": sizes, "cfg": {}}
    t0 = time.time()
    for cname, (pre, imgsz, tta) in cfgs.items():
        pc = PeopleCounter(detector_for, pre, imgsz=imgsz, tta=tta)
        recs, ms = [], []
        for name, d, gt in deg:
            people, _, _, _, tm = pc.raw_people(d)
            recs.append({"cands": people, "gt": gt, "gt_n": len(gt)}); ms.append(tm["people_total_ms"])
        out["cfg"][cname] = (recs, float(np.median(ms)))
    pickle.dump(out, open(path, "wb"))
    print(f"{split}/{reg}: {len(cfgs)} configs in {time.time() - t0:.0f}s")


def report():
    results, sizes = [], {}
    for reg in REGIMES:
        dev = pickle.load(open(f"{OUT}/raw_dev_coco128_{reg}.pkl", "rb"))
        test = pickle.load(open(f"{OUT}/raw_test_pennfudan_{reg}.pkl", "rb"))
        sizes[reg] = int(np.median(dev["sizes"] + test["sizes"]))
        for cname, (recs, _) in dev["cfg"].items():
            best_t = min(THRESH, key=lambda t: (metrics(recs, t)["mae"], -metrics(recs, t)["exact"]))
            trecs, tms = test["cfg"][cname]
            results.append({"regime": reg, "config": cname, "thr": best_t, "ms": tms,
                            "dev": metrics(recs, best_t), "test": metrics(trecs, best_t),
                            "test_at_0.25": metrics(trecs, 0.25), "dev_at_0.25": metrics(recs, 0.25)})
    json.dump({"sizes": sizes, "results": results}, open(f"{OUT}/people_eval.json", "w"), indent=2)
    print("thumbnail bytes (median):", sizes)
    for reg in REGIMES:
        print(f"\n=== {reg} ===  thr escolhido no DEV (coco128) | métricas no TESTE (Penn-Fudan, 170 imgs, 423 pessoas)")
        print(f"{'config':34s} thr   ms  | TEST mae  exact recall prec   f1  | @0.25 mae exact | DEV mae exact")
        for r in [r for r in results if r["regime"] == reg]:
            t, d, t25 = r["test"], r["dev"], r["test_at_0.25"]
            print(f"{r['config']:34s} {r['thr']:.2f} {r['ms']:4.0f} | {t['mae']:.3f}  {t['exact']:.2f}  {t['recall']:.2f}  "
                  f"{t['precision']:.2f}  {t['f1']:.2f} | {t25['mae']:.3f}  {t25['exact']:.2f} | {d['mae']:.3f}  {d['exact']:.2f}")


if __name__ == "__main__":
    if sys.argv[1] == "report":
        report()
    else:
        run_chunk(sys.argv[1], sys.argv[2])
