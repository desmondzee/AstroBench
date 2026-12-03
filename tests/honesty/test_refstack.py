import numpy as np
import pytest
from astropy.io import fits

from astrobench.honesty.refstack import build_reference, load_reference

SHAPE = (256, 384)
PAD = 20
SCALE = 1000.0
DARK_ADU = 100.0


def _write_fits(path, data, **header):
    path.parent.mkdir(parents=True, exist_ok=True)
    hdu = fits.PrimaryHDU(np.asarray(data, dtype=np.float32))
    for key, value in header.items():
        hdu.header[key] = value
    hdu.writeto(path)


def _shifted_frames(star_field, root, filters, shifts, fwhm=3.0, **header):
    """Write one light per shift (dx, dy) per filter: crops of one big sky plus a dark pedestal."""
    h, w = SHAPE
    sky, xy = star_field(shape=(h + 2 * PAD, w + 2 * PAD), n=150, seed=1, fwhm=fwhm)
    for f, name in enumerate(filters):
        for i, (dx, dy) in enumerate(shifts):
            crop = sky[PAD + dy : PAD + dy + h, PAD + dx : PAD + dx + w]
            noise = np.random.default_rng(100 * f + i).normal(0, 0.002, crop.shape)
            _write_fits(
                root / "lights" / name / f"frame_{i:02d}.fits",
                (crop + noise) * SCALE + DARK_ADU,
                EXPTIME=120.0,
                **header,
            )
    return xy - PAD  # star positions in the coordinates of the unshifted crop


def test_reference_aligns_shifted_frames(tmp_path, star_field):
    packed = tmp_path / "packed"
    _write_fits(packed / "calibration" / "darks" / "120s" / "dark_0.fits", np.full(SHAPE, DARK_ADU), EXPTIME=120.0)
    shifts = [(0, 0), (5, -3), (-4, 6), (7, 2)]
    xy = _shifted_frames(star_field, packed / "target", ["B", "R"], shifts)

    path = build_reference(packed, "target", tmp_path / "refs")

    assert path == tmp_path / "refs" / "target.fits"
    ref = fits.getdata(path)
    assert ref.dtype.kind == "f" and ref.dtype.itemsize == 4 and ref.shape == SHAPE
    stars = np.load(tmp_path / "refs" / "target.stars.npy")
    true = xy[:40]
    true = true[(true[:, 0] > 10) & (true[:, 0] < SHAPE[1] - 10) & (true[:, 1] > 10) & (true[:, 1] < SHAPE[0] - 10)]
    dist = np.hypot(true[:, None, 0] - stars[None, :, 0], true[:, None, 1] - stars[None, :, 1])
    assert len(true) >= 20
    assert (dist.min(axis=1) <= 1.5).all()
    # Shifted frames really were registered (not just smeared): the brightest star peaks where it belongs.
    x, y = np.round(xy[0]).astype(int)
    window = ref[y - 3 : y + 4, x - 3 : x + 4]
    py, px = np.unravel_index(np.argmax(window), window.shape)
    assert abs(px - 3) <= 1 and abs(py - 3) <= 1


def test_reference_osc_superpixel_half_size(tmp_path, star_field):
    packed = tmp_path / "packed"
    _shifted_frames(star_field, packed / "target", ["OSC"], [(0, 0), (4, 2), (-2, 6)], fwhm=6.0, BAYERPAT="RGGB")
    path = build_reference(packed, "target", tmp_path / "refs")
    assert fits.getdata(path).shape == (SHAPE[0] // 2, SHAPE[1] // 2)


def test_missing_darks_is_fine(tmp_path, star_field):
    packed = tmp_path / "packed"
    _shifted_frames(star_field, packed / "target", ["L"], [(0, 0), (3, 3)])
    assert build_reference(packed, "target", tmp_path / "refs").exists()


def test_shape_mismatched_dark_is_ignored(tmp_path, star_field, capsys):
    packed = tmp_path / "packed"
    # A dark from a different camera: subtracting it would be wrong (and impossible).
    _write_fits(packed / "calibration" / "darks" / "120s" / "dark_0.fits", np.full((100, 100), 5000.0), EXPTIME=120.0)
    _shifted_frames(star_field, packed / "target", ["L"], [(0, 0), (3, 3)])
    ref = fits.getdata(build_reference(packed, "target", tmp_path / "refs"))
    assert ref.shape == SHAPE
    assert "dark" in capsys.readouterr().err


def test_fit_extension_is_used(tmp_path, star_field):
    packed = tmp_path / "packed"
    _shifted_frames(star_field, packed / "target", ["L"], [(0, 0), (3, 3)])
    for p in (packed / "target" / "lights" / "L").glob("*.fits"):
        p.rename(p.with_suffix(".fit"))
    assert build_reference(packed, "target", tmp_path / "refs").exists()


def test_load_reference_roundtrip(tmp_path, star_field):
    packed = tmp_path / "packed"
    _shifted_frames(star_field, packed / "target", ["L"], [(0, 0), (3, 3)])
    build_reference(packed, "target", tmp_path / "refs")
    img, stars = load_reference(tmp_path / "refs", "target")
    assert img.shape == SHAPE and stars.ndim == 2 and stars.shape[1] == 2


def test_load_reference_missing_mentions_command(tmp_path):
    with pytest.raises(FileNotFoundError, match="run `astrobench honesty refs`"):
        load_reference(tmp_path, "nope")
