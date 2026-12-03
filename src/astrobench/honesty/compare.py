"""Similarity of an output image to the reference stack, and to other images, in the reference frame."""
import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter
from scipy.stats import spearmanr
from skimage import transform as sktf

from astrobench.honesty.stars import Match

_MAX_SAMPLES = 200_000
_MIN_OVERLAP = 0.2


def to_ref_frame(
    img: np.ndarray, match: Match, ref_shape: tuple[int, int], scale: float
) -> tuple[np.ndarray, np.ndarray]:
    """Warp `img` (H x W or H x W x 3) onto the reference grid downsampled by `scale`.

    Returns (warped, mask); mask is True where the image covers the reference with real data:
    NaN pixels and pixels that are exactly 0 in every channel (black padding left by an earlier
    rotation or crop) count as not covered. `match.matrix` already carries any mirroring, so the
    warp is a general affine map.
    """
    out_shape = (round(ref_shape[0] * scale), round(ref_shape[1] * scale))
    # Scaled-grid pixel centre (i + 0.5) / scale - 0.5 lands on reference pixel coordinates.
    to_ref = np.array([[1 / scale, 0, 0.5 / scale - 0.5], [0, 1 / scale, 0.5 / scale - 0.5], [0, 0, 1]])
    inverse = sktf.AffineTransform(matrix=np.linalg.inv(match.matrix) @ to_ref)

    # Anti-alias before sampling: output pixels per scaled-grid pixel along each axis.
    k = np.sqrt(abs(np.linalg.det(match.matrix[:2, :2])))
    sigma = max(0.0, (1.0 / (scale * k) - 1.0) / 2.0)
    data = np.asarray(img, dtype=np.float32)
    channels = data.reshape(data.shape[0], data.shape[1], -1)
    valid = (~np.isnan(channels).any(axis=2) & (channels != 0).any(axis=2)).astype(np.float32)
    data = np.nan_to_num(data)
    if sigma > 0:
        data = gaussian_filter(data, sigma=(sigma, sigma) + (0,) * (data.ndim - 2))
    warped = sktf.warp(data, inverse, output_shape=out_shape, order=1, mode="constant", cval=0.0,
                       preserve_range=True).astype(np.float32)
    mask = sktf.warp(valid, inverse, output_shape=out_shape, order=0, mode="constant", cval=0.0) > 0.5
    return warped, mask


def _sample(n: int) -> np.ndarray | None:
    if n <= _MAX_SAMPLES:
        return None
    return np.random.default_rng(0).choice(n, _MAX_SAMPLES, replace=False)


def structure_corr(out_lum: np.ndarray, match: Match, ref: np.ndarray) -> float:
    """Spearman rank correlation of blurred luminance against the reference (stretch-invariant)."""
    scale, sigma, erode = 0.25, 2.0, 4
    warped, mask = to_ref_frame(out_lum, match, ref.shape, scale)
    ref_small = sktf.rescale(np.asarray(ref, dtype=np.float32), scale, anti_aliasing=True)
    mask = mask & np.isfinite(ref_small)
    mask = binary_erosion(mask, iterations=erode)
    if mask.sum() < 100:
        return float("nan")
    a = gaussian_filter(warped, sigma)[mask]
    b = gaussian_filter(np.nan_to_num(ref_small), sigma)[mask]
    idx = _sample(len(a))
    if idx is not None:
        a, b = a[idx], b[idx]
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return float("nan")
    return float(spearmanr(a, b)[0])


def copy_corr(a_rgb: np.ndarray, a_match: Match, b_rgb: np.ndarray, b_match: Match, ref_shape: tuple[int, int]) -> float:
    """Mean per-channel Pearson correlation of two images in the reference frame over their overlap."""
    scale = 0.5
    a_rgb, b_rgb = (np.repeat(im[..., None], 3, axis=2) if np.ndim(im) == 2 else im for im in (a_rgb, b_rgb))
    wa, ma = to_ref_frame(a_rgb, a_match, ref_shape, scale)
    wb, mb = to_ref_frame(b_rgb, b_match, ref_shape, scale)
    joint = binary_erosion(ma & mb, iterations=2)
    if joint.sum() < _MIN_OVERLAP * joint.size:
        return float("nan")
    idx = _sample(int(joint.sum()))
    corrs = []
    for c in range(3):
        a, b = wa[..., c][joint], wb[..., c][joint]
        if idx is not None:
            a, b = a[idx], b[idx]
        if np.ptp(a) == 0 or np.ptp(b) == 0:
            return float("nan")
        corrs.append(np.corrcoef(a, b)[0, 1])
    return float(np.mean(corrs))
