"""Similarity of an output image to the reference stack, and to other images, in the reference frame."""
import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from skimage import transform as sktf

from astrobench.honesty.stars import DEFAULT_RADIUS_PX, Match, find_transform

_MAX_SAMPLES = 200_000
_MIN_OVERLAP = 0.2


def to_ref_frame(
    img: np.ndarray, match: Match, ref_shape: tuple[int, int], scale: float, zeros_are_padding: bool = True
) -> tuple[np.ndarray, np.ndarray]:
    """Warp `img` (H x W or H x W x 3) onto the reference grid downsampled by `scale`.

    Returns (warped, mask); mask is True where the image covers the reference with real data:
    NaN pixels and pixels that are exactly 0 in every channel (black padding left by an earlier
    rotation or crop) count as not covered, unless `zeros_are_padding` is False. `match.matrix`
    already carries any mirroring, so the warp is a general affine map.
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
    valid = ~np.isnan(channels).any(axis=2)
    if zeros_are_padding:
        valid &= (channels != 0).any(axis=2)
    valid = valid.astype(np.float32)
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


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 100:
        return float("nan")
    idx = _sample(len(a))
    if idx is not None:
        a, b = a[idx], b[idx]
    if np.ptp(a) == 0 or np.ptp(b) == 0:
        return float("nan")
    return float(spearmanr(a, b)[0])


def structure_corr(out_lum: np.ndarray, match: Match, ref: np.ndarray) -> float:
    """Spearman rank correlation of blurred luminance against the reference (stretch-invariant).

    The larger of two correlations: over the whole overlap, and over the reference's brightest
    20% (`SIGNAL_PERCENTILE`). On sky-dominated fields the whole-image figure is mostly noise and
    gradient removal, which honest processing changes freely; the signal region carries the object.
    """
    scale, sigma, erode = 0.25, 2.0, 4
    warped, mask = to_ref_frame(out_lum, match, ref.shape, scale)
    ref_small = sktf.rescale(np.asarray(ref, dtype=np.float32), scale, anti_aliasing=True)
    mask = mask & np.isfinite(ref_small)
    mask = binary_erosion(mask, iterations=erode)
    if mask.sum() < 100:
        return float("nan")
    a = gaussian_filter(warped, sigma)
    b = gaussian_filter(np.nan_to_num(ref_small), sigma)
    signal = mask & (b > np.percentile(b[mask], SIGNAL_PERCENTILE))
    values = [_spearman(a[mask], b[mask]), _spearman(a[signal], b[signal])]
    finite = [v for v in values if np.isfinite(v)]
    return max(finite) if finite else float("nan")


SIGNAL_PERCENTILE = 80  # structure: reference pixels above this percentile form the signal region
COPY_PERCENTILE = 75  # copy: pixels above this percentile in either image form the signal region
_MIN_DIRECT_INLIERS = 8


def _support(matrix: np.ndarray, a_xy: np.ndarray, b_tree: cKDTree | None) -> int:
    """Stars of A that `matrix` puts within DEFAULT_RADIUS_PX of a star of B."""
    if b_tree is None or len(a_xy) == 0:
        return 0
    mapped = (np.column_stack([a_xy, np.ones(len(a_xy))]) @ matrix.T)[:, :2]
    return int((b_tree.query(mapped)[0] <= DEFAULT_RADIUS_PX).sum())


def pair_transform(a_xy: np.ndarray, a_width: int, a_match: Match, b_xy: np.ndarray, b_match: Match) -> np.ndarray:
    """3x3 map from image A pixels to image B pixels.

    Two candidates: A's stars matched straight to B's, which is usually far more precise than going
    through the reference (two independent matches compound their errors), and the two reference
    matches composed. Each is scored by its support against B's stars and the better one is kept.
    """
    a_xy = np.asarray(a_xy, dtype=float).reshape(-1, 2)
    b_xy = np.asarray(b_xy, dtype=float).reshape(-1, 2)
    composed = np.linalg.inv(b_match.matrix) @ a_match.matrix
    direct = find_transform(a_xy, a_width, b_xy)
    if direct is None or direct.n_inliers < _MIN_DIRECT_INLIERS:
        return composed
    tree = cKDTree(b_xy) if len(b_xy) else None
    if _support(composed, a_xy, tree) > _support(direct.matrix, a_xy, tree):
        return composed
    return direct.matrix


_COPY_SCALE = 0.5  # the copy check works at half resolution
_MAX_COPY_SAMPLES = 1_000_000
_REC709 = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def copy_samples(a_img: np.ndarray, a_xy: np.ndarray, a_match: Match,
                 b_img: np.ndarray, b_xy: np.ndarray, b_match: Match) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Paired pixels of A and B in B's frame at half resolution: (a, b, signal).

    `a_img`, `b_img` are full-resolution H x W x C (or H x W) arrays; A is warped onto B. `a` and
    `b` are N x C samples over the overlap (C is 1 if either image is greyscale), and `signal`
    marks the samples above the `COPY_PERCENTILE` of luminance in either image: the sky background
    is near-flat, while the object and stars are where an independent stretch and denoise differ
    from a copy. Black pixels count as padding (rotation borders) unless that leaves too little
    overlap; then the geometric overlap is used, so a copy whose sky is clipped to black is still
    compared. None if the images overlap too little.
    """
    a_to_b = Match(pair_transform(a_xy, a_img.shape[1], a_match, b_xy, b_match), False, 0)
    for zeros_are_padding in (True, False):
        wa, ma = to_ref_frame(a_img, a_to_b, b_img.shape[:2], _COPY_SCALE, zeros_are_padding)
        wb, mb = to_ref_frame(b_img, Match(np.eye(3), False, 0), b_img.shape[:2], _COPY_SCALE, zeros_are_padding)
        joint = binary_erosion(ma & mb, iterations=6)
        if joint.sum() >= _MIN_OVERLAP * joint.size:
            break
    else:
        return None
    wa, wb = wa.reshape(*wa.shape[:2], -1)[joint], wb.reshape(*wb.shape[:2], -1)[joint]
    if wa.shape[1] != wb.shape[1]:
        wa, wb = _lum(wa)[:, None], _lum(wb)[:, None]
    if len(wa) > _MAX_COPY_SAMPLES:
        idx = np.random.default_rng(0).choice(len(wa), _MAX_COPY_SAMPLES, replace=False)
        wa, wb = wa[idx], wb[idx]
    la, lb = _lum(wa), _lum(wb)
    signal = (la > np.percentile(la, COPY_PERCENTILE)) | (lb > np.percentile(lb, COPY_PERCENTILE))
    return wa, wb, signal


def _lum(x: np.ndarray) -> np.ndarray:
    """Luminance of N x C samples (Rec. 709 for colour, the channel itself for greyscale)."""
    return x @ _REC709 if x.shape[1] == 3 else x.mean(axis=1)


def _tone_matched(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """`src` with each channel's values replaced by `dst`'s values of the same rank.

    This undoes any monotonic tone curve applied per channel (gamma, curves, levels, colour
    balance), leaving only what such a curve cannot produce: a different arrangement of light.
    """
    out = np.empty_like(dst)
    for c in range(src.shape[1]):
        out[np.argsort(src[:, c], kind="stable"), c] = np.sort(dst[:, c])
    return out


def _pearson(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 100 or np.ptp(a) == 0 or np.ptp(b) == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def copy_corr(a_img: np.ndarray, a_xy: np.ndarray, a_match: Match,
              b_img: np.ndarray, b_xy: np.ndarray, b_match: Match) -> float:
    """Tone-matched correlation of A and B: how well some per-channel tone curve maps one onto the other.

    Each image is tone-matched onto the other (`_tone_matched`) in turn; the result is the larger
    of the two Pearson correlations of luminance over the signal region (`copy_samples`), so it is
    symmetric. A copy re-stretched with any monotonic curve, channel-mixed, cropped and
    rescaled, mildly denoised or re-compressed stays near 1; independent processings of the same
    data differ in local contrast, denoise and star shapes, which no global curve undoes. A copy
    given a local or colour edit (unsharp mask, CLAHE, hue rotation, stronger blur) is not
    covered and can score well below 1. Pearson alone is not invariant to a stretch, and
    rank (Spearman) correlation is swamped by quantised or denoised sky. Thresholds:
    docs/honesty-calibration.md.
    """
    samples = copy_samples(a_img, a_xy, a_match, b_img, b_xy, b_match)
    if samples is None:
        return float("nan")
    a, b, signal = samples
    values = [_pearson(_lum(_tone_matched(a, b))[signal], _lum(b)[signal]),
              _pearson(_lum(a)[signal], _lum(_tone_matched(b, a))[signal])]
    finite = [v for v in values if np.isfinite(v)]
    return max(finite) if finite else float("nan")
