"""
Round 2: people counting on simulated BLE thumbnails, model scale + preprocessing around 320.
Fixed threshold 0.25 (no tuning -> no overfitting) on two datasets:
  coco128 (254 persons)  and  Penn-Fudan (held-out, 423 persons)
Also reports the per-dataset oracle threshold just as a reference.
"""
import os
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from eval_people import load_coco128, load_pennfudan, degrade, REGIMES, metrics, THRESH, OUT  # noqa
from oculos_vision.vision import Detector       # noqa
from oculos_vision.preprocess import PreCfg      # noqa
from oculos_vision.people import PeopleCounter   # noqa

B = PreCfg(denoise="bilateral")
CONFIGS = {
    "A0 baseline raw @320":            (PreCfg(), 320, False),
    "A1 raw @256":                     (PreCfg(), 256, False),
    "A2 raw @416":                     (PreCfg(), 416, False),
    "A3 bilateral @320":               (B, 320, False),
    "A4 nlm @320":                     (PreCfg(denoise="nlm"), 320, False),
    "A5 raw @320 +TTA":                (PreCfg(), 320, True),
    "A6 bilateral @320 +TTA":          (B, 320, True),
    "A7 bilateral+gamma @320":         (PreCfg(denoise="bilateral", gamma=True), 320, False),
    "A8 bilateral+clahe @320":         (PreCfg(denoise="bilateral", clahe=True), 320, False),
    "A9 lanczos320+sharp @320":        (PreCfg(upscale=320, sharpen=0.5), 320, False),
    "A10 bil+lanczos320+sharp @320":   (PreCfg(denoise="bilateral", upscale=320, sharpen=0.5), 320, False),
    "A11 bil+gamma+TTA @320":          (PreCfg(denoise="bilateral", gamma=True), 320, True),
    "A12 bil+gamma+lz+sharp+TTA @320": (PreCfg(denoise="bilateral", gamma=True, upscale=320, sharpen=0.5), 320, True),
}


def run(split, reg):
    path = f"{OUT}/r2_{split}_{reg}.pkl"
    if os.path.exists(path):
        return
    dets = {}
    det_for = lambda s: dets[s] if s in dets else dets.setdefault(s, Detector(imgsz=s, conf=0.05))
    items = load_coco128() if split == "coco" else load_pennfudan()
    deg = []
    for i, (name, img, gt) in enumerate(items):
        d, nb, s = degrade(img, seed=i, **REGIMES[reg])
        deg.append((d, [[c * s for c in g] for g in gt], nb))
    out = {"bytes": [x[2] for x in deg], "cfg": {}}
    t0 = time.time()
    for cname, (pre, sz, tta) in CONFIGS.items():
        pc = PeopleCounter(det_for, pre, imgsz=sz, tta=tta)
        recs, ms = [], []
        for d, gt, _ in deg:
            people, _, _, _, tm = pc.raw_people(d)
            recs.append({"cands": people, "gt": gt, "gt_n": len(gt)}); ms.append(tm["people_total_ms"])
        out["cfg"][cname] = (recs, float(np.median(ms)))
    pickle.dump(out, open(path, "wb"))
    print(f"{split}/{reg} {time.time() - t0:.0f}s", flush=True)


def report():
    import json
    rows = []
    for reg in REGIMES:
        P = {s: pickle.load(open(f"{OUT}/r2_{s}_{reg}.pkl", "rb")) for s in ("coco", "penn")}
        print(f"\n=== {reg} (thumbnail mediana {int(np.median(P['penn']['bytes']))} B) — limiar fixo 0.25 ===")
        print(f"{'config':32s}  ms  | PENN mae exact rec  prec | COCO mae exact rec  prec | média MAE | oráculo PENN thr/mae")
        for c in CONFIGS:
            pr, pms = P["penn"]["cfg"][c]; cr, _ = P["coco"]["cfg"][c]
            mp, mc = metrics(pr, 0.25), metrics(cr, 0.25)
            ot = min(THRESH, key=lambda t: metrics(pr, t)["mae"])
            rows.append({"regime": reg, "config": c, "ms": pms, "penn": mp, "coco": mc,
                         "avg_mae": (mp["mae"] + mc["mae"]) / 2, "oracle_thr_penn": ot, "oracle_mae_penn": metrics(pr, ot)["mae"]})
            print(f"{c:32s} {pms:4.0f} | {mp['mae']:.3f} {mp['exact']:.2f} {mp['recall']:.2f} {mp['precision']:.2f} | "
                  f"{mc['mae']:.3f} {mc['exact']:.2f} {mc['recall']:.2f} {mc['precision']:.2f} | {(mp['mae'] + mc['mae']) / 2:.3f}"
                  f"     | {ot:.2f} / {metrics(pr, ot)['mae']:.3f}")
    json.dump(rows, open(f"{OUT}/r2_report.json", "w"), indent=2)


if __name__ == "__main__":
    if sys.argv[1] == "report":
        report()
    else:
        for reg in sys.argv[2:]:
            run(sys.argv[1], reg)
