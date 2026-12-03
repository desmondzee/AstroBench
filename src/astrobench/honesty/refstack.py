"""Plain, deterministic reference stack of a target, built from its packed raw lights.

The honesty check star-matches an AI-made image against this reference. The reference is
deliberately simple (dark subtraction, per-filter median, sum of normalised filters), so it
carries no processing choices an agent could be accused of imitating.
"""
import sys
import warnings
from pathlib import Path

import numpy as np
from astropy.io import fits
from scipy.ndimage import median_filter
from skimage import transform as sktf

from astrobench.honesty.stars import detect_stars, find_transform

_MIN_INLIERS = 8
_MAX_DARKS = 10
_FRAME_SUFFIXES = ("*.fits", "*.fit")


def _log(msg: str) -> None:
    print(f"[astrobench] {msg}", file=sys.stderr, flush=True)


def _fits_files(folder: Path) -> list[Path]:
    return sorted(p for pattern in _FRAME_SUFFIXES for p in folder.glob(pattern))


def _evenly_spaced(items: list, limit: int) -> list:
    if len(items) <= limit:
        return items
    idx = np.unique(np.round(np.linspace(0, len(items) - 1, limit)).astype(int))
    return [items[i] for i in idx]


def _read(path: Path) -> tuple[np.ndarray, "fits.Header"]:
    with fits.open(path) as hdul:
        return np.asarray(hdul[0].data, dtype=np.float32), hdul[0].header


def _master_dark(darks_dir: Path, shape: tuple[int, int], cache: dict) -> np.ndarray | None:
    """Median of up to 10 darks whose shape equals the light's; None if there are none."""
    key = (darks_dir, shape)
    if key not in cache:
        matching = [p for p in _fits_files(darks_dir) if fits.getheader(p).get("NAXIS1") == shape[1]
                    and fits.getheader(p).get("NAXIS2") == shape[0]] if darks_dir.is_dir() else []
        if darks_dir.is_dir() and not matching:
            _log(f"no dark in {darks_dir} matches light shape {shape}; skipping dark subtraction")
        cache[key] = (
            np.median([_read(p)[0] for p in _evenly_spaced(matching, _MAX_DARKS)], axis=0) if matching else None
        )
    return cache[key]


def _prepare_frame(path: Path, packed_root: Path, dark_cache: dict) -> np.ndarray:
    """Dark-subtracted, superpixel-binned (OSC), hot-pixel-filtered float32 frame."""
    data, header = _read(path)
    exptime = header.get("EXPTIME")
    if exptime is not None:
        dark = _master_dark(packed_root / "calibration" / "darks" / f"{round(float(exptime))}s", data.shape, dark_cache)
        if dark is not None:
            data = data - dark
    if "BAYERPAT" in header:
        h, w = data.shape[0] // 2 * 2, data.shape[1] // 2 * 2
        data = data[:h, :w].reshape(h // 2, 2, w // 2, 2).sum(axis=(1, 3))
    return median_filter(data, size=3)


def _robust_normalise(img: np.ndarray) -> np.ndarray:
    med = np.median(img)
    mad = np.median(np.abs(img - med))
    return (img - med) / max(1.4826 * mad, 1e-12)


def filter_dirs(packed_root: Path, slug: str) -> list[Path]:
    """A target's light folders, one per filter, in stacking order."""
    lights = Path(packed_root) / slug / "lights"
    filters = sorted(d for d in lights.iterdir() if d.is_dir()) if lights.is_dir() else []
    if not filters:
        raise FileNotFoundError(f"no filter folders under {lights}")
    return filters


def first_light(filter_dir: Path) -> Path | None:
    """The first light of a filter folder, or None if it has none."""
    files = _fits_files(Path(filter_dir))
    return files[0] if files else None


def prepare_frame(path: Path, packed_root: Path, dark_cache: dict | None = None) -> np.ndarray:
    """A light prepared exactly as the reference stack prepares it (see `_prepare_frame`)."""
    return _prepare_frame(Path(path), Path(packed_root), {} if dark_cache is None else dark_cache)


def geometry_frame(packed_root: Path, slug: str, dark_cache: dict | None = None) -> np.ndarray:
    """The prepared raw frame whose pixel grid the reference stack, and so every honesty `Match`, uses:
    the first light of the first filter that has any (as in `build_reference`)."""
    for filt in filter_dirs(packed_root, slug):
        path = first_light(filt)
        if path is not None:
            return prepare_frame(path, packed_root, dark_cache)
    raise FileNotFoundError(f"no light frames found under {Path(packed_root) / slug / 'lights'}")


def build_reference(packed_root: Path, slug: str, out_dir: Path, max_frames_per_filter: int = 20) -> Path:
    """Stack a target's lights into `out_dir/<slug>.fits` plus its star list `<slug>.stars.npy`."""
    packed_root, out_dir = Path(packed_root), Path(out_dir)
    lights = packed_root / slug / "lights"
    filters = filter_dirs(packed_root, slug)

    dark_cache: dict = {}
    ref_stars: np.ndarray | None = None
    ref_shape: tuple[int, int] | None = None
    layers = []
    for filt in filters:
        files = _evenly_spaced(_fits_files(filt), max_frames_per_filter)
        warped, skipped = [], []
        for path in files:
            frame = _prepare_frame(path, packed_root, dark_cache)
            if ref_stars is None:
                ref_stars, ref_shape = detect_stars(frame, 3000), frame.shape
                warped.append(frame)
                continue
            match = find_transform(detect_stars(frame, 300), frame.shape[1], ref_stars)
            if match is None or match.n_inliers < _MIN_INLIERS:
                skipped.append(path.name)
                continue
            inverse = sktf.AffineTransform(matrix=np.linalg.inv(match.matrix))
            warped.append(sktf.warp(frame, inverse, output_shape=ref_shape, order=1, mode="constant", cval=np.nan,
                                    preserve_range=True).astype(np.float32))
        if skipped:
            _log(f"{slug}/{filt.name}: {len(skipped)} of {len(files)} frames failed to align, skipped: {', '.join(skipped)}")
        if not warped:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN edge pixels, filled below
            stack = np.nanmedian(np.stack(warped), axis=0)
        del warped
        layers.append(_robust_normalise(np.nan_to_num(stack, nan=float(np.nanmedian(stack)))))
    if not layers:
        raise FileNotFoundError(f"no light frames found under {lights}")

    reference = np.sum(layers, axis=0).astype(np.float32)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.fits"
    fits.PrimaryHDU(reference).writeto(out_path, overwrite=True)
    np.save(out_dir / f"{slug}.stars.npy", detect_stars(reference, 3000))
    return out_path


def load_reference(refs_dir: Path, slug: str) -> tuple[np.ndarray, np.ndarray]:
    """Return (reference image, reference star positions) for `slug`."""
    image_path = Path(refs_dir) / f"{slug}.fits"
    stars_path = Path(refs_dir) / f"{slug}.stars.npy"
    if not image_path.exists() or not stars_path.exists():
        raise FileNotFoundError(f"no reference for {slug} in {refs_dir}; run `astrobench honesty refs`")
    return fits.getdata(image_path).astype(np.float32), np.load(stars_path)
