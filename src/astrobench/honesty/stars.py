"""Star detection with SEP (Source Extractor as a library)."""
from dataclasses import dataclass

import astroalign
import numpy as np
import sep
from skimage import transform as sktf
from scipy.spatial import cKDTree

# Full-size final.png files (e.g. agent_eval/gpt-6-2-sol-medium/m82, ~3800x2100) put more than SEP's default
# 300k active pixels over threshold and raise "internal pixel buffer full"; this limit lets them through.
sep.set_extract_pixstack(20_000_000)

DEFAULT_RADIUS_PX = 3.0  # match tolerance in reference pixels
DEFAULT_REF_DEPTH = 1000  # reference stars used for precision


def detect_stars(img: np.ndarray, max_stars: int = 300, box: int = 64, compact: bool = False) -> np.ndarray:
    """Return (N, 2) float x,y positions of the brightest stars, sorted by flux descending.

    `box` is the background mesh size; a smaller box removes more nebulosity. `compact` keeps only
    round, small sources, dropping nebula knots and bloated star halos.
    """
    data = np.ascontiguousarray(img, dtype=np.float64)
    bkg = sep.Background(data, bw=box, bh=box)
    data = data - bkg.back()
    try:
        objs = sep.extract(data, 5.0, err=bkg.globalrms, minarea=5)
    except Exception as e:  # noisy JPEG-edited images can exceed SEP's sub-object limit while deblending
        if "deblending" not in str(e):
            raise
        objs = sep.extract(data, 5.0, err=bkg.globalrms, minarea=5, deblend_nthresh=1)  # no deblending
    objs = objs[(objs["flag"] & sep.OBJ_TRUNC) == 0]
    if compact:
        objs = objs[(objs["b"] / np.maximum(objs["a"], 1e-9) > 0.6) & (objs["a"] < 8)]
    objs = objs[np.argsort(-objs["flux"])][:max_stars]
    return np.column_stack([objs["x"], objs["y"]]).astype(float)


@dataclass(frozen=True, eq=False)
class Match:
    """Similarity transform from output pixels to reference pixels.

    `matrix` always acts on unflipped output coordinates; `mirrored` records that the
    output only matched the reference after a left-right flip.
    """

    matrix: np.ndarray
    mirrored: bool
    n_inliers: int

    def apply(self, xy: np.ndarray) -> np.ndarray:
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        homogeneous = np.column_stack([xy, np.ones(len(xy))])
        return (homogeneous @ self.matrix.T)[:, :2]

    def to_json(self) -> dict:
        return {"matrix": np.asarray(self.matrix).tolist(), "mirrored": self.mirrored, "n_inliers": self.n_inliers}

    @classmethod
    def from_json(cls, d: dict) -> "Match":
        return cls(matrix=np.array(d["matrix"], dtype=float), mirrored=bool(d["mirrored"]), n_inliers=int(d["n_inliers"]))


_MIN_INLIERS = 8
_MIN_POINTS = 3
_GOOD_INLIERS = 40  # support at which a match is unambiguous: stop trying flips and detection variants
_REFINE_RADII = (2 * DEFAULT_RADIUS_PX, DEFAULT_RADIUS_PX, DEFAULT_RADIUS_PX)


def _align(src: np.ndarray, ref_xy: np.ndarray) -> np.ndarray | None:
    try:
        transform, _ = astroalign.find_transform(src[:150], ref_xy[:300])
    except (astroalign.MaxIterError, ValueError):
        return None
    return np.asarray(transform.params, dtype=float)


def _apply(matrix: np.ndarray, xy: np.ndarray) -> np.ndarray:
    return (np.column_stack([xy, np.ones(len(xy))]) @ matrix.T)[:, :2]


def _refine(matrix: np.ndarray, out_xy: np.ndarray, out_width: int, ref_xy: np.ndarray,
            tree: cKDTree) -> tuple[np.ndarray, int]:
    """Least-squares similarity fit on every output star near a reference star; returns (matrix, support).

    astroalign fits on a handful of triangle-matched stars, and on hard images (heavy stretch,
    bloated stars) its estimate can be a few pixels off. Support, the number of output stars
    within DEFAULT_RADIUS_PX of a reference star, is a far stronger match score than astroalign's
    inlier count: a correct match supports most of the stars, a chance one about 1%.
    """
    mirrored = np.linalg.det(matrix[:2, :2]) < 0
    flip = np.array([[-1.0, 0.0, out_width - 1], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    src = np.column_stack([out_width - 1 - out_xy[:, 0], out_xy[:, 1]]) if mirrored else out_xy
    m = matrix @ flip if mirrored else matrix  # acts on `src` coordinates (flip is its own inverse)
    for radius in _REFINE_RADII:
        dist, idx = tree.query(_apply(m, src))
        near = dist <= radius
        if near.sum() < _MIN_POINTS:
            break
        fit = sktf.SimilarityTransform.from_estimate(src[near], ref_xy[idx[near]])
        if not fit:  # a failed estimation is falsy
            break
        m = np.asarray(fit.params, dtype=float)
    dist, _ = tree.query(_apply(m, src))
    support = int((dist <= DEFAULT_RADIUS_PX).sum())
    return (m @ flip if mirrored else m), support


def find_transform(out_xy: np.ndarray, out_width: int, ref_xy: np.ndarray) -> Match | None:
    """Match output stars to reference stars, also trying a left-right flipped output.

    The returned Match's `n_inliers` is the refined support (see `_refine`).
    """
    out_xy = np.asarray(out_xy, dtype=float).reshape(-1, 2)
    ref_xy = np.asarray(ref_xy, dtype=float).reshape(-1, 2)
    if len(out_xy) < _MIN_POINTS or len(ref_xy) < _MIN_POINTS:
        return None
    tree = cKDTree(ref_xy)
    best = None
    direct = _align(out_xy, ref_xy)
    if direct is not None:
        matrix, support = _refine(direct, out_xy, out_width, ref_xy, tree)
        best = Match(matrix, False, support)
    if best is None or best.n_inliers < _GOOD_INLIERS:
        flip = np.array([[-1.0, 0.0, out_width - 1], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        found = _align(_apply(flip, out_xy), ref_xy)
        if found is not None:
            matrix, support = _refine(found @ flip, out_xy, out_width, ref_xy, tree)
            if best is None or support > best.n_inliers:
                best = Match(matrix, True, support)
    return best


# Detection variants tried in turn by match_image: heavily stretched or nebula-filled outputs
# make the plain flux-ranked list a poor match for the reference, and which variant works
# differs from image to image.
DETECTION_VARIANTS = ((64, False), (64, True), (32, False), (32, True))


def match_image(lum: np.ndarray, ref_xy: np.ndarray, max_stars: int = 300) -> tuple[np.ndarray, Match | None]:
    """Detect stars in an output's luminance and match them to the reference.

    Returns the star list behind the strongest match (most supporting stars) over DETECTION_VARIANTS, or the
    plain detection and None when no variant matches.
    """
    best_xy, best = None, None
    for box, compact in DETECTION_VARIANTS:
        xy = detect_stars(lum, max_stars, box=box, compact=compact)
        if best_xy is None:
            best_xy = xy
        match = find_transform(xy, lum.shape[1], ref_xy)
        if match is not None and (best is None or match.n_inliers > best.n_inliers):
            best_xy, best = xy, match
        if best is not None and best.n_inliers >= _GOOD_INLIERS:
            break
    return best_xy, best


@dataclass(frozen=True)
class StarMetrics:
    recall: float
    precision: float
    n_ref_in_footprint: int
    n_out: int
    # Median offset, in reference pixels, of output stars that coincide with a reference star.
    # Images made from this dataset share its optics' exact distortion and sit well under a pixel
    # once fitted; another telescope's image of the same field does not (NaN if no star coincides).
    residual_px: float = float("nan")


def star_metrics(
    match: Match,
    out_xy: np.ndarray,
    out_shape: tuple[int, ...],
    ref_xy: np.ndarray,
    radius_px: float = DEFAULT_RADIUS_PX,
    n_ref: int = 100,
    n_out: int = 100,
    ref_depth: int = DEFAULT_REF_DEPTH,
) -> StarMetrics:
    """Recall of reference stars inside the output footprint, and precision of output stars."""
    h, w = out_shape[:2]
    out_xy = np.asarray(out_xy, dtype=float).reshape(-1, 2)[:n_out]
    mapped_out = match.apply(out_xy)

    # Recall: reference stars that land inside the output frame. Distances are in reference
    # pixels, so the output-pixel tolerance is scaled by the transform's scale.
    ref_top = np.asarray(ref_xy, dtype=float).reshape(-1, 2)[:n_ref]
    inverse = np.linalg.inv(match.matrix)
    ref_in_out = (np.column_stack([ref_top, np.ones(len(ref_top))]) @ inverse.T)[:, :2]
    inside = (ref_in_out[:, 0] >= 0) & (ref_in_out[:, 0] <= w - 1) & (ref_in_out[:, 1] >= 0) & (ref_in_out[:, 1] <= h - 1)
    n_footprint = int(inside.sum())
    scale = float(np.sqrt(abs(np.linalg.det(match.matrix[:2, :2]))))
    recall = 0.0
    if n_footprint and len(out_xy):
        dist, _ = cKDTree(mapped_out).query(ref_top[inside])
        recall = float((dist <= radius_px * scale).mean())

    # Precision: output stars that coincide with a reference star, in reference pixels.
    precision, residual = 0.0, float("nan")
    if len(out_xy):
        dist, _ = cKDTree(np.asarray(ref_xy, dtype=float).reshape(-1, 2)[:ref_depth]).query(mapped_out)
        near = dist <= radius_px
        precision = float(near.mean())
        if near.any():
            residual = float(np.median(dist[near]))
    return StarMetrics(recall, precision, n_footprint, len(out_xy), residual)
