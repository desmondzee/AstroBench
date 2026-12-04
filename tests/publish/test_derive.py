from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from PIL import Image

from astrobench.honesty.stars import Match
from astrobench.publish.derive import (
    autostretch,
    raw_preview,
    sample_evenly,
    to_8bit,
    vote_id,
    hero_id,
    write_webp,
)


def test_to_8bit_monotone_and_full_range():
    ramp = np.linspace(0.0, 1.0, 1024, dtype=np.float32)
    img = np.repeat(np.tile(ramp, (16, 1))[..., None], 3, axis=2)  # 16 x 1024 x 3
    out = to_8bit(img)
    assert out.dtype == np.uint8 and out.shape == img.shape
    assert out.min() == 0 and out.max() == 255
    assert (out[:, 0] == 0).all() and (out[:, -1] == 255).all()
    # At every pixel position the output is monotone in the input...
    brighter = to_8bit(np.clip(img + 0.003, 0, 1))
    assert (brighter >= out).all()
    # ...and the 4x4-tile mean tracks the input closely.
    tile_means = out[:4, :, 0].astype(float).reshape(4, -1, 4).mean(axis=(0, 2))
    assert np.abs(tile_means - ramp.reshape(-1, 4).mean(axis=1) * 255).max() < 1.0
    # Out-of-range and NaN input is clipped, not wrapped.
    assert to_8bit(np.array([[[-0.5, 1.5, np.nan]]], dtype=np.float32)).tolist() == [[[0, 255, 0]]]


def test_to_8bit_dithers_flat_fields():
    flat = np.full((8, 8, 3), 100.5 / 255, dtype=np.float32)
    out = to_8bit(flat)
    assert set(np.unique(out)) == {100, 101}  # half the pixels round each way
    assert out.mean() == pytest.approx(100.5, abs=0.1)


def test_write_webp_long_edge(tmp_path):
    rgb8 = np.zeros((300, 800, 3), dtype=np.uint8)
    rgb8[:, :400] = 255
    assert write_webp(rgb8, tmp_path / "a" / "x.webp", long_edge=400, quality=88) == (400, 150)
    with Image.open(tmp_path / "a" / "x.webp") as im:
        assert im.format == "WEBP" and im.size == (400, 150)
    # Never upscales; None keeps full size.
    assert write_webp(rgb8, tmp_path / "y.webp", long_edge=2560, quality=90) == (800, 300)
    assert write_webp(rgb8, tmp_path / "z.webp", long_edge=None, quality=92) == (800, 300)


def test_vote_ids_not_derivable_from_display_paths():
    a = vote_id("claude-opus-5-5-medium", "california", "salt-1")
    assert len(a) == 20 and all(c in "0123456789abcdef" for c in a)
    assert "claude" not in a and "california" not in a
    assert a == vote_id("claude-opus-5-5-medium", "california", "salt-1")  # stable within a round
    assert a != vote_id("claude-opus-5-5-medium", "california", "salt-2")
    assert a != vote_id("gpt-6-2-sol-medium", "california", "salt-1")
    assert a != vote_id("claude-opus-5-5-medium", "eagle", "salt-1")
    # The hero id is a separate hash: it never equals or reveals the vote id.
    h = hero_id("claude-opus-5-5-medium", "california", "salt-1")
    assert len(h) == 20 and h != a and "claude" not in h


def test_vote_id_matches_spec_formula():
    import hashlib

    expected = hashlib.sha256(b"m/t/s").hexdigest()[:20]
    assert vote_id("m", "t", "s") == expected


def test_intermediates_capped_at_40_evenly():
    items = [f"{i:03d}.png" for i in range(100)]
    picked = sample_evenly(items, 40)
    assert len(picked) == 40
    assert picked[0] == items[0] and picked[-1] == items[-1]
    assert picked == sorted(picked) and len(set(picked)) == 40
    gaps = np.diff([items.index(p) for p in picked])
    assert gaps.min() >= 2 and gaps.max() <= 3  # evenly spread, not the first 40
    assert sample_evenly(items[:7], 40) == items[:7]


def test_autostretch_is_01_and_lifts_faint_signal():
    rng = np.random.default_rng(0)
    img = rng.normal(1000.0, 10.0, (100, 100)).astype(np.float32)
    img[50, 50] = 60000.0
    img[10:20, 10:20] += 30.0  # faint patch, 3 sigma
    s = autostretch(img)
    assert s.dtype == np.float32 and s.min() >= 0.0 and s.max() <= 1.0
    bg = np.median(s)
    assert bg == pytest.approx(0.2, abs=0.03)
    assert np.median(s[10:20, 10:20]) > bg + 0.05
    assert s[50, 50] == pytest.approx(1.0)


def _packed_with_frame(tmp_path, slug, frame, filt="H", name="0000.fits"):
    path = tmp_path / "packed" / slug / "lights" / filt / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fits.PrimaryHDU(frame.astype(np.uint16)).writeto(path)
    return tmp_path / "packed"


def _bright_centroid(path):
    with Image.open(path) as im:
        grey = np.asarray(im.convert("L"), dtype=float)
    ys, xs = np.nonzero(grey > 0.8 * grey.max())
    return xs.mean(), ys.mean()


def _spot_frame(shape=(120, 200), spot=(40, 20)):
    frame = np.full(shape, 1000.0) + np.random.default_rng(1).normal(0, 5, shape)
    x, y = spot
    frame[y - 2:y + 3, x - 2:x + 3] = 50000.0
    return frame


def test_raw_preview_matches_output_shape(tmp_path):
    packed = _packed_with_frame(tmp_path, "ring", _spot_frame())
    # The output is the reference upscaled 2.5x: output (x, y) -> reference (0.4x, 0.4y).
    match = Match(matrix=np.array([[0.4, 0, 0], [0, 0.4, 0], [0, 0, 1.0]]), mirrored=False, n_inliers=50)
    out = tmp_path / "raw.webp"
    raw_preview(packed, "ring", match, (300, 500), out)
    with Image.open(out) as im:
        assert im.size == (500, 300)
    # The bright spot at reference (40, 20) lands at output (100, 50).
    x, y = _bright_centroid(out)
    assert abs(x - 100) <= 2 and abs(y - 50) <= 2


def test_raw_preview_is_display_sized_for_large_outputs(tmp_path):
    packed = _packed_with_frame(tmp_path, "ring", _spot_frame())
    match = Match(matrix=np.array([[0.05, 0, 0], [0, 0.05, 0], [0, 0, 1.0]]), mirrored=False, n_inliers=50)
    out = tmp_path / "raw.webp"
    raw_preview(packed, "ring", match, (2400, 4000), out)
    with Image.open(out) as im:
        assert im.size == (1600, 960)


def test_raw_preview_follows_mirrored_match(tmp_path):
    packed = _packed_with_frame(tmp_path, "ring", _spot_frame())
    # Output is the reference flipped left-right: output x -> reference (199 - x).
    match = Match(matrix=np.array([[-1.0, 0, 199], [0, 1.0, 0], [0, 0, 1.0]]), mirrored=True, n_inliers=50)
    out = tmp_path / "raw.webp"
    raw_preview(packed, "ring", match, (120, 200), out)
    x, y = _bright_centroid(out)
    assert abs(x - 159) <= 1 and abs(y - 20) <= 1


def test_raw_preview_without_match_is_unwarped_at_output_long_edge(tmp_path):
    packed = _packed_with_frame(tmp_path, "ring", _spot_frame())
    out = tmp_path / "raw.webp"
    raw_preview(packed, "ring", None, (900, 300), out)  # portrait output, long edge 900
    with Image.open(out) as im:
        assert im.size == (900, 540)  # the frame's own 5:3 aspect, long edge matching the output's


def test_to_8bit_peak_memory_is_about_twice_the_input():
    import tracemalloc

    img = np.random.default_rng(0).random((600, 800, 3), dtype=np.float32)
    original = img.copy()
    tracemalloc.start()
    to_8bit(img)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 1.6 * img.nbytes  # one float32 working copy plus the uint8 result
    assert np.array_equal(img, original)  # the caller's array is untouched


def test_write_webp_is_atomic(tmp_path, monkeypatch):
    target = tmp_path / "x.webp"
    good = np.zeros((10, 10, 3), dtype=np.uint8)
    write_webp(good, target, None, 90)
    before = target.read_bytes()

    real_write = Path.write_bytes

    def broken_write(self, data):
        real_write(self, data[: len(data) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", broken_write)
    with pytest.raises(OSError):
        write_webp(good + 255, target, None, 90)
    assert target.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["x.webp"]  # no temp file left behind


def test_write_webp_fits_under_the_size_cap(tmp_path, capsys):
    """Media is served by a Vercel function whose response cap is about 4.5 MB: no file may pass the cap."""
    from astrobench.publish.derive import MAX_MEDIA_BYTES, write_derivative

    assert MAX_MEDIA_BYTES <= 4 * 1024 * 1024
    rng = np.random.default_rng(0)
    noise = rng.random((300, 400, 3), dtype=np.float32)  # incompressible
    roomy = write_derivative(noise, tmp_path / "roomy.webp", None, 92)
    full = (tmp_path / "roomy.webp").stat().st_size
    assert roomy == (400, 300) and capsys.readouterr().err == ""

    cap = full // 3
    size = write_derivative(noise, tmp_path / "capped.webp", None, 92, max_bytes=cap)
    assert (tmp_path / "capped.webp").stat().st_size <= cap
    with Image.open(tmp_path / "capped.webp") as im:
        assert im.size == size
    assert "capped.webp" in capsys.readouterr().err  # the re-encode is logged

    tiny = 2000  # below what quality alone can reach: the long edge shrinks too
    size = write_derivative(noise, tmp_path / "tiny.webp", None, 92, max_bytes=tiny)
    assert (tmp_path / "tiny.webp").stat().st_size <= tiny
    assert size[0] < 400 and size[0] / size[1] == pytest.approx(4 / 3, rel=0.05)
