"""Load deliverable images as float RGB and compute luminance."""
from pathlib import Path

import numpy as np
import png
from PIL import Image

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _load_png(path: Path) -> np.ndarray:
    w, h, rows, info = png.Reader(filename=str(path)).asDirect()
    planes = info["planes"]
    arr = np.vstack([np.asarray(r) for r in rows]).reshape(h, w, planes)
    arr = arr.astype(np.float32) / np.float32((1 << info["bitdepth"]) - 1)
    return _to_rgb(arr)


def _to_rgb(arr: np.ndarray) -> np.ndarray:
    if arr.shape[2] in (1, 2):  # grey, grey+alpha
        arr = np.repeat(arr[..., :1], 3, axis=2)
    return np.ascontiguousarray(arr[..., :3], dtype=np.float32)


def load_rgb(path: Path) -> np.ndarray:
    """Float32 H x W x 3 in 0-1. Greyscale is repeated to 3 channels; alpha is dropped."""
    path = Path(path)
    with open(path, "rb") as f:
        is_png = f.read(8) == _PNG_SIGNATURE
    if is_png:
        return _load_png(path)
    with Image.open(path) as im:
        im = im.convert("RGB")
        return np.asarray(im, dtype=np.float32) / 255.0


def luminance(rgb: np.ndarray) -> np.ndarray:
    """Rec. 709 luminance, float32 H x W."""
    w = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    return (rgb.astype(np.float32) @ w).astype(np.float32)
