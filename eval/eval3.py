import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import eval2
from oculos_vision.preprocess import PreCfg
eval2.CONFIGS = {
    "A0 baseline raw @320":     (PreCfg(), 320, False),
    "A3 bilateral @320":        (PreCfg(denoise="bilateral"), 320, False),
    "A6 bilateral @320 +TTA":   (PreCfg(denoise="bilateral"), 320, True),
    "F1 bilateral @256":        (PreCfg(denoise="bilateral"), 256, False),
    "F2 bilateral @256 +TTA":   (PreCfg(denoise="bilateral"), 256, True),
    "F3 nlm @256":              (PreCfg(denoise="nlm"), 256, False),
}
import pickle, os
OUT = eval2.OUT
def run(split, reg):
    # reuse A* results from round 2, compute only F*
    base = pickle.load(open(f"{OUT}/r2_{split}_{reg}.pkl", "rb"))
    keep = {k: v for k, v in eval2.CONFIGS.items() if k.startswith("F")}
    saved = eval2.CONFIGS; eval2.CONFIGS = keep
    p = f"{OUT}/r2_{split}_{reg}.pkl"; os.rename(p, p + ".bak")
    try:
        eval2.run(split, reg)
        new = pickle.load(open(p, "rb"))
    finally:
        os.replace(p + ".bak", p)
    eval2.CONFIGS = saved
    for k in ("A0 baseline raw @320", "A3 bilateral @320", "A6 bilateral @320 +TTA"):
        new["cfg"][k] = base["cfg"][k]
    pickle.dump(new, open(f"{OUT}/r3_{split}_{reg}.pkl", "wb"))
if __name__ == "__main__":
    for split in ("coco", "penn"):
        for reg in ("tiny", "tiny_dark"):
            run(split, reg)
