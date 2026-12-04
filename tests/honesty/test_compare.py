import io

import numpy as np
import pytest
from PIL import Image
from skimage import transform as sktf

from astrobench.honesty.compare import copy_corr, structure_corr, to_ref_frame
from astrobench.honesty.images import luminance
from astrobench.honesty.stars import Match, detect_stars, find_transform

SHAPE = (600, 900)


def nebula(seed, shape=SHAPE, n_blobs=8):
    """Smooth structure: a sum of large Gaussians."""
    rng = np.random.default_rng(seed)
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros(shape)
    for _ in range(n_blobs):
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        sx, sy = rng.uniform(60, 160, 2)
        img += rng.uniform(0.3, 1.0) * np.exp(-((xx - cx) ** 2 / (2 * sx**2) + (yy - cy) ** 2 / (2 * sy**2)))
    return img


def scene(star_field, nebula_seed, star_seed=1):
    """Linear scene = nebula + stars; also returns the reference star positions."""
    stars, _ = star_field(shape=SHAPE, n=150, seed=star_seed)
    linear = (nebula(nebula_seed) + (stars - 0.05)).astype(np.float32)
    return linear, detect_stars(linear, 300)


def gamma_stretch(x, g=0.4):
    return x**g


def asinh_stretch(x, soft=0.1):
    return np.arcsinh(x / soft) / np.arcsinh(1 / soft)


def match_to(img2d, ref_xy):
    return stars_and_match(img2d, ref_xy)[1]


def stars_and_match(img2d, ref_xy):
    xy = detect_stars(img2d, 300)
    match = find_transform(xy, img2d.shape[1], ref_xy)
    assert match is not None and match.n_inliers >= 8
    return xy, match


NO_STARS = np.empty((0, 2))


def to_rgb(lin, balance, stretch, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    chans = [np.clip(stretch(np.clip(lin * b, 0, None)) + rng.normal(0, noise, lin.shape), 0, 1) for b in balance]
    return np.stack(chans, axis=-1).astype(np.float32)


def test_to_ref_frame_identity_and_mirror():
    img = np.tile(np.linspace(0, 1, 40, dtype=np.float32), (20, 1))
    eye = Match(np.eye(3), False, 20)
    warped, mask = to_ref_frame(img, eye, (20, 40), 0.5)
    assert warped.shape == (10, 20) and mask.all()
    # Scaled pixel j is centred on reference x = 2j + 0.5, i.e. ramp value (2j + 0.5) / 39.
    expected = (2 * np.arange(20) + 0.5) / 39
    assert np.allclose(warped[:, 2:-2], expected[2:-2], atol=0.005)
    flip = Match(np.array([[-1.0, 0, 39], [0, 1, 0], [0, 0, 1]]), True, 20)
    mirrored, _ = to_ref_frame(img, flip, (20, 40), 0.5)
    assert np.allclose(mirrored[:, 2:-2], (1 - expected)[2:-2], atol=0.005)


def test_to_ref_frame_mask_excludes_nan_and_black_padding():
    img = np.full((40, 40, 3), 0.5, dtype=np.float32)
    img[:, :10] = 0.0  # black padding, all channels
    img[:, 10:20, 1:] = 0.0  # one live channel: still real data
    img[:10, 30:] = np.nan
    warped, mask = to_ref_frame(img, Match(np.eye(3), False, 20), (40, 40), 1.0)
    assert not mask[:, :10].any() and mask[:, 10:20].all()
    assert not mask[:10, 30:].any() and mask[10:, 30:].all()
    assert np.isfinite(warped).all()


def test_to_ref_frame_handles_rgb_and_mask_marks_coverage():
    img = np.ones((20, 20, 3), dtype=np.float32)
    shifted = Match(np.array([[1.0, 0, 20], [0, 1, 0], [0, 0, 1]]), False, 20)  # covers right half of 20x40
    warped, mask = to_ref_frame(img, shifted, (20, 40), 1.0)
    assert warped.shape == (20, 40, 3)
    assert mask[:, 20:].all() and not mask[:, :20].any()


def test_structure_high_for_restretched_output(star_field):
    linear, ref_xy = scene(star_field, nebula_seed=3)
    out = asinh_stretch(linear)
    out = sktf.rotate(out, 8, resize=False, mode="constant", cval=0.0)[30:-30, 40:-40]
    out = sktf.rescale(out, 0.8, anti_aliasing=True)
    assert structure_corr(out, match_to(out, ref_xy), linear) > 0.9


def test_structure_low_for_pasted_different_scene(star_field):
    linear, ref_xy = scene(star_field, nebula_seed=3)
    stars, _ = star_field(shape=SHAPE, n=150, seed=1)
    out = asinh_stretch(nebula(14) + (stars - 0.05))  # seed 14: unrelated to seed 3 (seed 11 overlaps by chance)
    assert structure_corr(out, match_to(out, ref_xy), linear) < 0.5


def _edited_copy_corr(star_field):
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)
    b = np.clip(a[18:-18, 27:-27] ** 0.9, 0, 1)  # 3% crop, gamma
    grey = b.mean(axis=2, keepdims=True)
    b = np.clip(grey + 1.1 * (b - grey), 0, 1)  # saturation x1.1
    buf = io.BytesIO()
    Image.fromarray((b * 255).round().astype(np.uint8)).save(buf, "JPEG", quality=85)
    b = np.asarray(Image.open(buf), dtype=np.float32) / 255
    return copy_corr(a, *stars_and_match(luminance(a), ref_xy), b, *stars_and_match(luminance(b), ref_xy))


def test_copy_corr_high_for_lightly_edited_copy(star_field):
    corr = _edited_copy_corr(star_field)
    assert corr > 0.97


def test_copy_corr_lower_for_independent_processing(star_field):
    copy = _edited_copy_corr(star_field)
    linear, ref_xy = scene(star_field, nebula_seed=3)
    # Independent noise realisations bury the stars, so align on the noise-free renderings
    # (same pixel grid) and correlate the noisy ones.
    stars_a = stars_and_match(luminance(to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)), ref_xy)
    stars_b = stars_and_match(luminance(to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch)), ref_xy)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch, noise=0.2, seed=1)
    b = to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch, noise=0.2, seed=2)
    assert copy_corr(a, *stars_a, b, *stars_b) < copy - 0.05


def test_copy_corr_nan_on_tiny_overlap():
    img = np.random.default_rng(0).random((300, 450, 3)).astype(np.float32)
    eye = Match(np.eye(3), False, 20)
    far = Match(np.array([[1.0, 0, 400], [0, 1, 0], [0, 0, 1]]), False, 20)
    assert np.isnan(copy_corr(img, NO_STARS, eye, img, NO_STARS, far))


def test_copy_corr_ignores_black_rotation_borders(star_field):
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch, noise=0.2, seed=1)
    b = to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch, noise=0.2, seed=2)
    stars_a = stars_and_match(luminance(to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)), ref_xy)
    stars_b = stars_and_match(luminance(to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch)), ref_xy)
    # Same black border shape in both: correlates perfectly if the border is not masked out.
    border = np.zeros(SHAPE, dtype=bool)
    border[:, :250] = True
    border[:120] = True
    a[border] = 0.0
    b[border] = 0.0
    assert copy_corr(a, *stars_a, b, *stars_b) < 0.95


def test_copy_corr_accepts_greyscale_and_nan_on_constant_channel():
    rng = np.random.default_rng(0)
    grey = rng.random((100, 150)).astype(np.float32)
    eye = Match(np.eye(3), False, 20)
    assert copy_corr(grey, NO_STARS, eye, grey, NO_STARS, eye) == pytest.approx(1.0)
    flat = np.full((100, 150, 3), 0.4, dtype=np.float32)
    assert np.isnan(copy_corr(flat, NO_STARS, eye, flat, NO_STARS, eye))


def test_copy_corr_aligns_pair_directly_when_reference_matches_disagree(star_field):
    """A copy must still score as a copy when its reference match is a few pixels off."""
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)
    xy_a, match_a = stars_and_match(luminance(a), ref_xy)
    shifted = Match(match_a.matrix @ np.array([[1.0, 0, 4], [0, 1, -3], [0, 0, 1]]), False, 20)
    assert copy_corr(a, xy_a, match_a, a.copy(), xy_a.copy(), shifted) > 0.99


@pytest.mark.parametrize("gamma", [0.6, 1.6, 3.0])
def test_copy_corr_is_invariant_to_a_tone_curve(gamma):
    """A copy re-stretched by a single monotonic curve is still a copy; Pearson is not invariant
    to a stretch when the signal spans the full tonal range (stars, bright cores)."""
    from scipy.ndimage import gaussian_filter

    rng = np.random.default_rng(0)
    field = gaussian_filter(rng.random((300, 450)), 4)
    a = ((field - field.min()) / np.ptp(field)).astype(np.float32)
    eye = Match(np.eye(3), False, 20)
    b = a ** gamma
    assert copy_corr(b, NO_STARS, eye, a, NO_STARS, eye) > 0.995


def test_copy_corr_undoes_a_per_channel_tone_curve_on_a_coloured_image(star_field):
    """Per-channel curves on a strongly coloured image change luminance non-monotonically, which a
    rank statistic on luminance cannot undo; per-channel tone matching does."""
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.4, 0.5, 0.3), asinh_stretch)
    b = np.stack([a[..., 0] ** 1.6, a[..., 1] ** 0.6, a[..., 2] ** 1.2], axis=-1)
    xy, match = stars_and_match(luminance(a), ref_xy)
    assert copy_corr(b, xy, match, a, xy, match) > 0.995


def test_copy_corr_still_compares_a_copy_whose_sky_is_clipped_to_black(star_field):
    """Black pixels count as rotation padding; when that leaves no overlap, a copy that crushed its
    background to 0 must still be compared, not skipped."""
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)
    lum = luminance(a)
    b = np.where((lum > np.percentile(lum, 85))[..., None], a, 0.0).astype(np.float32)
    xy, match = stars_and_match(lum, ref_xy)
    assert copy_corr(b, xy, match, a, xy, match) > 0.99


def test_copy_corr_is_near_symmetric(star_field):
    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch, noise=0.05, seed=1)
    b = to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch, noise=0.05, seed=2)
    sa = stars_and_match(luminance(to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)), ref_xy)
    sb = stars_and_match(luminance(to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch)), ref_xy)
    assert copy_corr(b, *sb, a, *sa) == pytest.approx(copy_corr(a, *sa, b, *sb), abs=0.01)


def test_pair_transform_keeps_the_better_supported_of_direct_and_composed(star_field, monkeypatch):
    """A direct star match with some support but a wrong fit loses to the composed reference matches."""
    from astrobench.honesty import compare

    linear, ref_xy = scene(star_field, nebula_seed=3)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)
    xy, match = stars_and_match(luminance(a), ref_xy)
    wrong = Match(np.array([[1.0, 0, 9], [0, 1, 0], [0, 0, 1]]), False, 50)
    monkeypatch.setattr(compare, "find_transform", lambda *args: wrong)
    chosen = compare.pair_transform(xy, a.shape[1], match, xy.copy(), match)
    assert np.allclose(chosen, np.eye(3), atol=1e-6)
