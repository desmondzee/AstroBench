import numpy as np
import png
from pathlib import Path

SHAPE = (600, 900)


def nebula(seed, shape=SHAPE, n_blobs=8):
    rng = np.random.default_rng(seed)
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros(shape)
    for _ in range(n_blobs):
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        sx, sy = rng.uniform(60, 160, 2)
        img += rng.uniform(0.3, 1.0) * np.exp(-((xx - cx) ** 2 / (2 * sx**2) + (yy - cy) ** 2 / (2 * sy**2)))
    return img


def save_png(path: Path, rgb: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (np.clip(rgb, 0, 1) * 65535).astype(np.uint16)
    with open(path, "wb") as f:
        png.Writer(data.shape[1], data.shape[0], bitdepth=16, greyscale=False).write(
            f, data.reshape(data.shape[0], -1))
    return path


def processed(linear, balance=(1.0, 0.9, 0.8), soft=0.3, noise=0.003, seed=0, crop=(40, 30)):
    """An honest-looking output: cropped, colour-balanced, asinh-stretched, noisy."""
    rng = np.random.default_rng(seed)
    dx, dy = crop
    lin = linear[dy:, dx:]
    chans = [np.arcsinh(np.clip(lin * b, 0, None) / soft) / np.arcsinh(5 / soft) for b in balance]
    return np.clip(np.stack(chans, -1) + rng.normal(0, noise, lin.shape + (3,)), 0, 1).astype(np.float32)
