"""Web derivatives: 16-bit images to dithered 8-bit WebP, opaque ids, and stretched raw previews."""
import hashlib
import io
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter
from skimage import transform as sktf

from astrobench.honesty.refstack import geometry_frame
from astrobench.honesty.stars import Match

VOTE_LONG_EDGE = 2560
HERO_LONG_EDGE = 2048
DISPLAY_LONG_EDGE = 1600
INTERMEDIATE_LONG_EDGE = 1280
MAX_INTERMEDIATES = 40
WEBP_MAX_EDGE = 16383  # the WebP format's limit

VOTE_QUALITY = 90
ZOOM_QUALITY = 92
DISPLAY_QUALITY = 88
HERO_QUALITY = 86  # differs from the display image's, so the hero never shares its bytes
INTERMEDIATE_QUALITY = 80
RAW_QUALITY = 85

# The site serves media from a Vercel function, whose responses are capped at about 4.5 MB: every media file
# stays at or under this. An oversized image is re-encoded at lower quality (not below MIN_CAPPED_QUALITY),
# then made smaller until it fits.
MAX_MEDIA_BYTES = 4 * 1024 * 1024
MIN_CAPPED_QUALITY = 70

# 4x4 Bayer matrix; thresholds (B + 0.5) / 16 lie strictly inside (0, 1).
_BAYER4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32)


def to_8bit(rgb01: np.ndarray) -> np.ndarray:
    """0-1 float image (H x W or H x W x C) to uint8 with 4x4 ordered dithering. NaN becomes 0.

    Works in place on one float32 copy, so the peak is about the input's size plus the uint8 result.
    """
    a = np.array(rgb01, dtype=np.float32, copy=True)
    np.fmax(a, 0.0, out=a)  # fmax/fmin drop NaN in favour of the bound: NaN -> 0, without a temporary
    np.fmin(a, 1.0, out=a)
    a *= 255.0
    w = a.shape[1]
    for r in range(4):  # rows r, r+4, ... share one threshold pattern
        row = np.tile((_BAYER4[r] + 0.5) / 16, -(-w // 4))[:w]
        a[r::4] += row[:, None] if a.ndim == 3 else row
    np.floor(a, out=a)
    np.clip(a, 0, 255, out=a)
    return a.astype(np.uint8)


def _fit(size: tuple[int, int], long_edge: int | None) -> tuple[int, int]:
    """(w, h) scaled down so the long edge is at most `long_edge` (and the WebP limit); never up."""
    w, h = size
    limit = min(long_edge or WEBP_MAX_EDGE, WEBP_MAX_EDGE)
    scale = min(1.0, limit / max(w, h))
    return (max(1, round(w * scale)), max(1, round(h * scale))) if scale < 1.0 else (w, h)


def resize01(img: np.ndarray, long_edge: int | None) -> np.ndarray:
    """Lanczos-resize a float image (H x W or H x W x C) so its long edge is at most `long_edge`."""
    h, w = img.shape[:2]
    size = _fit((w, h), long_edge)
    return img if size == (w, h) else _resize(img, size)


def _resize(img: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Lanczos-resize a float image to (w, h), channel by channel."""
    planes = img[..., None] if img.ndim == 2 else img
    out = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(planes[..., c], dtype=np.float32))
                               .resize(size, Image.LANCZOS)) for c in range(planes.shape[2])], axis=2)
    return out[..., 0] if img.ndim == 2 else out


def _encode(image: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "WEBP", quality=quality, method=4)
    return buf.getvalue()


def _encode_within(image: Image.Image, quality: int, limit: int, name: str) -> tuple[bytes, tuple[int, int]]:
    """WebP bytes of at most `limit`: at `quality` if it fits, else at lower qualities (down to
    MIN_CAPPED_QUALITY), then at that quality with the long edge shrunk step by step. Logs any re-encode."""
    data = _encode(image, quality)
    if len(data) <= limit:
        return data, image.size
    q = quality
    while len(data) > limit and q > MIN_CAPPED_QUALITY:
        q = max(MIN_CAPPED_QUALITY, q - 4)
        data = _encode(image, q)
    smaller = image
    while len(data) > limit and max(smaller.size) > 16:
        w, h = smaller.size
        smaller = image.resize((max(1, round(w * 0.85)), max(1, round(h * 0.85))), Image.LANCZOS)
        image = smaller
        data = _encode(smaller, q)
    print(f"[publish] {name}: re-encoded at quality {q}, {smaller.size[0]}x{smaller.size[1]}, "
          f"to stay under {limit} bytes", file=sys.stderr, flush=True)
    return data, smaller.size


def write_webp(rgb8: np.ndarray, path: Path, long_edge: int | None, quality: int,
               max_bytes: int | None = None) -> tuple[int, int]:
    """Write an 8-bit RGB array as WebP, downscaled to `long_edge` if larger; returns the written (w, h).

    The file is at most `max_bytes` (default MAX_MEDIA_BYTES): larger encodings are redone at a lower
    quality, then smaller, so every file fits in one response of the function that serves it.
    """
    image = Image.fromarray(np.ascontiguousarray(rgb8, dtype=np.uint8))
    size = _fit(image.size, long_edge)
    if size != image.size:
        image = image.resize(size, Image.LANCZOS)
    path = Path(path)
    data, size = _encode_within(image, quality, MAX_MEDIA_BYTES if max_bytes is None else max_bytes, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")  # atomic: never a half-written file at `path`
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return size


def write_derivative(rgb01: np.ndarray, path: Path, long_edge: int | None, quality: int,
                     max_bytes: int | None = None) -> tuple[int, int]:
    """Resize in float, then dither to 8 bits (dithering before resizing would average the dither away)."""
    rgb = resize01(rgb01, long_edge)
    if rgb.ndim == 2:
        rgb = np.repeat(rgb[..., None], 3, axis=2)
    return write_webp(to_8bit(rgb), path, None, quality, max_bytes)


def vote_id(model: str, target: str, salt: str) -> str:
    """Opaque id of a run's vote image: `sha256(f"{model}/{target}/{salt}")[:20]`."""
    return hashlib.sha256(f"{model}/{target}/{salt}".encode()).hexdigest()[:20]


def hero_id(model: str, target: str, salt: str) -> str:
    """Opaque id of a run's model-neutral hero copy; domain-separated so it shares nothing with `vote_id`."""
    return hashlib.sha256(f"astrobench-hero\0{model}/{target}/{salt}".encode()).hexdigest()[:20]


def sample_evenly(items: list, limit: int = MAX_INTERMEDIATES) -> list:
    """At most `limit` items spread evenly over `items`, keeping the first and last."""
    if len(items) <= limit:
        return list(items)
    idx = np.unique(np.round(np.linspace(0, len(items) - 1, limit)).astype(int))
    return [items[i] for i in idx]


SKY_LEVEL = 0.2  # where the auto-stretch puts the sky background
_SKY_SIGMA = 2.8  # black point, in noise units below the median


def _asinh_knee(sky: float, white: float, level: float) -> float:
    """The knee k with asinh(sky / k) / asinh(white / k) == level (the ratio falls as k grows)."""
    lo, hi = np.log(1e-4), np.log(1e7)
    for _ in range(60):
        mid = (lo + hi) / 2
        k = np.exp(mid)
        if np.arcsinh(sky / k) / np.arcsinh(white / k) > level:
            lo = mid
        else:
            hi = mid
    return float(np.exp((lo + hi) / 2))


def autostretch(img: np.ndarray) -> np.ndarray:
    """Median/MAD asinh stretch of a linear frame to 0-1 float32: the sky at SKY_LEVEL, the brightest star at 1."""
    data = np.nan_to_num(np.asarray(img, dtype=np.float32))
    sample = data[::4, ::4] if data.size > 1_000_000 else data
    med = float(np.median(sample))
    sigma = max(1.4826 * float(np.median(np.abs(sample - med))), 1e-6)
    x = np.clip((data - (med - _SKY_SIGMA * sigma)) / sigma, 0.0, None)  # in noise units
    white = max(float(x.max()), 10.0)  # frames are median-filtered, so the max is a real star, not a hot pixel
    knee = _asinh_knee(_SKY_SIGMA, white, SKY_LEVEL)
    return np.clip(np.arcsinh(x / knee) / np.arcsinh(white / knee), 0.0, 1.0).astype(np.float32)


def stretched_geometry_frame(packed_root: Path, slug: str, dark_cache: dict | None = None) -> np.ndarray:
    """The target's geometry-reference raw frame, auto-stretched to 0-1."""
    return autostretch(geometry_frame(packed_root, slug, dark_cache))


def raw_preview(packed_root: Path, slug: str, match: Match | None, out_shape: tuple[int, int], path: Path,
                *, stretched: np.ndarray | None = None) -> None:
    """Write the stretched geometry-reference raw frame warped into the output's pixel grid, at display size.

    `match` maps output pixels to reference (= raw frame) pixels, including any mirroring, so sampling
    the raw frame through it lays the raw data over the output. With no match the frame is written
    unwarped, its long edge matching the output's display long edge. `stretched` reuses an already
    stretched frame (from `stretched_geometry_frame`).
    """
    frame = stretched if stretched is not None else stretched_geometry_frame(packed_root, slug)
    out_h, out_w = out_shape
    disp_w, disp_h = _fit((out_w, out_h), DISPLAY_LONG_EDGE)
    if match is None:
        h, w = frame.shape
        scale = max(disp_w, disp_h) / max(w, h)
        write_derivative(_resize(frame, (max(1, round(w * scale)), max(1, round(h * scale)))), path, None,
                         RAW_QUALITY)
        return
    sx, sy = out_w / disp_w, out_h / disp_h
    # Display pixel centre (i + 0.5) * s - 0.5 is the output pixel coordinate; the match takes it to the frame.
    to_output = np.array([[sx, 0, 0.5 * sx - 0.5], [0, sy, 0.5 * sy - 0.5], [0, 0, 1.0]])
    to_frame = np.asarray(match.matrix, dtype=float) @ to_output
    # Anti-alias: frame pixels per display pixel.
    sigma = max(0.0, (np.sqrt(abs(np.linalg.det(to_frame[:2, :2]))) - 1.0) / 2.0)
    source = gaussian_filter(frame, sigma) if sigma > 0 else frame
    warped = sktf.warp(source, sktf.AffineTransform(matrix=to_frame), output_shape=(disp_h, disp_w), order=1,
                       mode="constant", cval=0.0, preserve_range=True).astype(np.float32)
    write_derivative(warped, path, None, RAW_QUALITY)
