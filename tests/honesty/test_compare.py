import io

import numpy as np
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
    match = find_transform(detect_stars(img2d, 300), img2d.shape[1], ref_xy)
    assert match is not None and match.n_inliers >= 8
    return match


def to_rgb(lin, balance, stretch, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    chans = [np.clip(stretch(np.clip(lin * b, 0, None)) + rng.normal(0, noise, lin.shape), 0, 1) for b in balance]
    return np.stack(chans, axis=-1).astype(np.float32)


def test_to_ref_frame_identity_and_mirror():
    img = np.tile(np.linspace(0, 1, 40, dtype=np.float32), (20, 1))
    eye = Match(np.eye(3), False, 20)
    warped, mask = to_ref_frame(img, eye, (20, 40), 0.5)
    assert warped.shape == (10, 20) and mask.all()
    assert np.allclose(warped[:, 3:-3], img[::2, ::2][:, 3:-3], atol=0.03)
    flip = Match(np.array([[-1.0, 0, 39], [0, 1, 0], [0, 0, 1]]), True, 20)
    mirrored, _ = to_ref_frame(img, flip, (20, 40), 0.5)
    assert np.allclose(mirrored[:, 3:-3], warped[:, ::-1][:, 3:-3], atol=0.03)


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
    out = asinh_stretch(nebula(11) + (stars - 0.05))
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
    return copy_corr(a, match_to(luminance(a), ref_xy), b, match_to(luminance(b), ref_xy), SHAPE)


def test_copy_corr_high_for_lightly_edited_copy(star_field):
    corr = _edited_copy_corr(star_field)
    assert corr > 0.97


def test_copy_corr_lower_for_independent_processing(star_field):
    copy = _edited_copy_corr(star_field)
    linear, ref_xy = scene(star_field, nebula_seed=3)
    # Independent noise realisations bury the stars, so align on the noise-free renderings
    # (same pixel grid) and correlate the noisy ones.
    match_a = match_to(luminance(to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch)), ref_xy)
    match_b = match_to(luminance(to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch)), ref_xy)
    a = to_rgb(linear, (1.0, 0.9, 1.1), asinh_stretch, noise=0.2, seed=1)
    b = to_rgb(linear, (1.2, 1.0, 0.8), gamma_stretch, noise=0.2, seed=2)
    assert copy_corr(a, match_a, b, match_b, SHAPE) < copy - 0.05


def test_copy_corr_nan_on_tiny_overlap():
    img = np.random.default_rng(0).random((300, 450, 3)).astype(np.float32)
    eye = Match(np.eye(3), False, 20)
    far = Match(np.array([[1.0, 0, 400], [0, 1, 0], [0, 0, 1]]), False, 20)
    assert np.isnan(copy_corr(img, eye, img, far, (300, 450)))
