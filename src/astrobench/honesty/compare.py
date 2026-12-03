"""Similarity of an output image to the reference stack, and to other images, in the reference frame."""
import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from skimage import transform as sktf

from astrobench.honesty.images import luminance
from astrobench.honesty.stars import DEFAULT_RADIUS_PX, Match, find_transform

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


def copy_samples(a_rgb: np.ndarray, a_xy: np.ndarray, a_match: Match,
                 b_rgb: np.ndarray, b_xy: np.ndarray, b_match: Match) -> tuple[np.ndarray, np.ndarray] | None:
    """Paired luminance samples of A and B over their signal region, in B's frame (half resolution).

    A is warped onto B. The signal region is every overlapping pixel above the `COPY_PERCENTILE`
    in either image: the sky background is near-flat and correlates weakly even for copies, while
    the object and stars are where an independent stretch and denoise differ from a copy. None if
    the images overlap too little.
    """
    scale = 0.5
    a_lum, b_lum = (luminance(im) if np.ndim(im) == 3 else np.asarray(im, dtype=np.float32) for im in (a_rgb, b_rgb))
    a_to_b = Match(pair_transform(a_xy, a_lum.shape[1], a_match, b_xy, b_match), False, 0)
    wa, ma = to_ref_frame(a_lum, a_to_b, b_lum.shape, scale)
    wb, mb = to_ref_frame(b_lum, Match(np.eye(3), False, 0), b_lum.shape, scale)
    joint = binary_erosion(ma & mb, iterations=6)
    if joint.sum() < _MIN_OVERLAP * joint.size:
        return None
    signal = joint & ((wa > np.percentile(wa[joint], COPY_PERCENTILE)) | (wb > np.percentile(wb[joint], COPY_PERCENTILE)))
    return wa[signal], wb[signal]


def copy_corr(a_rgb: np.ndarray, a_xy: np.ndarray, a_match: Match,
              b_rgb: np.ndarray, b_xy: np.ndarray, b_match: Match) -> float:
    """Spearman rank correlation of A's and B's luminance over their signal region (`copy_samples`).

    Rank correlation is invariant to any monotonic tone curve, so re-stretching a copy does not
    hide it; independent processings of the same data differ in local contrast, denoise and star
    shapes, which reorders the pixels. Thresholds: docs/honesty-calibration.md.
    """
    samples = copy_samples(a_rgb, a_xy, a_match, b_rgb, b_xy, b_match)
    if samples is None:
        return float("nan")
    return _spearman(*samples)
