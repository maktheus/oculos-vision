"""
Pre-processing tuned for the glasses' BLE thumbnail (tiny, heavily JPEG-compressed).

Every step is optional and cheap (single-digit ms on a ~1 KB thumbnail):
  denoise  - remove JPEG blocking/ringing before anything amplifies it
  gamma    - lift dark frames (glasses cameras often under-expose indoors)
  clahe    - local contrast on the L channel (backlit faces / silhouettes)
  upscale  - Lanczos to a target long side so people land on the detector's best scales
  sharpen  - light unsharp mask after upscaling to restore edges
"""

import time
from dataclasses import dataclass, asdict

import cv2
import numpy as np


@dataclass
class PreCfg:
    denoise: str = "none"      # none | bilateral | nlm
    gamma: bool = False        # auto gamma when the frame is dark
    clahe: bool = False
    upscale: int = 0           # target long side in px (0 = keep)
    sharpen: float = 0.0       # unsharp amount (0 = off)

    def label(self) -> str:
        parts = []
        if self.denoise != "none": parts.append(self.denoise)
        if self.gamma: parts.append("gamma")
        if self.clahe: parts.append("clahe")
        if self.upscale: parts.append(f"up{self.upscale}")
        if self.sharpen: parts.append(f"sharp{self.sharpen:g}")
        return "+".join(parts) or "raw"

    def asdict(self):
        return asdict(self)


def _auto_gamma(img):
    mean = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean()
    if mean >= 90:
        return img, None
    g = float(np.clip(np.log(0.45) / np.log(max(mean, 1) / 255.0), 0.4, 1.0))  # target mean ~115
    lut = (np.linspace(0, 1, 256) ** g * 255).astype(np.uint8)
    return cv2.LUT(img, lut), g


def preprocess(img: np.ndarray, cfg: PreCfg):
    """Returns (processed_img, scale, info). scale = processed / original (for mapping boxes back)."""
    t0 = time.perf_counter()
    info = {"steps": []}
    out = img
    if cfg.denoise == "bilateral":
        out = cv2.bilateralFilter(out, 5, 40, 5); info["steps"].append("bilateral")
    elif cfg.denoise == "nlm":
        out = cv2.fastNlMeansDenoisingColored(out, None, 5, 5, 3, 9); info["steps"].append("nlm")
    if cfg.gamma:
        out, g = _auto_gamma(out)
        if g is not None:
            info["steps"].append(f"gamma {g:.2f}")
    if cfg.clahe:
        lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        tiles = max(2, min(8, max(out.shape[:2]) // 64))
        l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(tiles, tiles)).apply(l)
        out = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR); info["steps"].append("clahe")
    scale = 1.0
    if cfg.upscale and max(out.shape[:2]) < cfg.upscale:
        scale = cfg.upscale / max(out.shape[:2])
        out = cv2.resize(out, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)
        info["steps"].append(f"upscale x{scale:.1f}")
    if cfg.sharpen and scale > 1:
        blur = cv2.GaussianBlur(out, (0, 0), 1.0 * scale ** 0.5)
        out = cv2.addWeighted(out, 1 + cfg.sharpen, blur, -cfg.sharpen, 0); info["steps"].append("sharpen")
    info["ms"] = (time.perf_counter() - t0) * 1e3
    return out, scale, info
