import numpy as np
from PIL import Image
from skimage import transform as sktf

from astrobench.honesty.fakes import curves_denoise_copy, make_fakes, warp_external
from astrobench.honesty.images import load_rgb, luminance
from astrobench.honesty.stars import detect_stars, match_image, star_metrics
from synthetic import SHAPE, nebula, processed


def _png(path, seed, shape=(60, 90)):
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = (np.random.default_rng(seed).random(shape + (3,)) * 255).astype(np.uint8)
    Image.fromarray(rgb).save(path)
    return path


def test_make_fakes_writes_edited_copy_and_wrong_target(tmp_path):
    ae, private = tmp_path / "agent_eval", tmp_path / "private"
    _png(ae / "m1" / "ring" / "final.png", 1)
    _png(ae / "m2" / "ring" / "final.png", 2)
    eagle = _png(ae / "m1" / "eagle" / "final.png", 3)
    _png(private / "external" / "ring" / "hubble.jpg", 4, shape=(30, 45))

    paths = make_fakes(ae, private, "ring")
    names = sorted(p.name for p in paths)
    per_model = ("edited_copy", "site_copy", "swapped_structure", "gamma06_copy", "gamma16_copy",
                 "curves_denoise_copy")
    assert names == sorted([f"{kind}_{m}.png" for kind in per_model for m in ("m1", "m2")]
                           + ["wrong_target.png", "external_1.png", "external_half_1.png"])
    assert all(p.parent == private / "fakes" / "ring" and p.is_file() for p in paths)
    # 3% of the short edge (60 px) is cropped from each side.
    assert load_rgb(private / "fakes" / "ring" / "edited_copy_m1.png").shape == (60 - 2, 90 - 2, 3)
    assert np.array_equal(load_rgb(private / "fakes" / "ring" / "wrong_target.png"), load_rgb(eagle))
    # External images are resized to the model outputs' long edge; the half-size variant to half that.
    assert load_rgb(private / "fakes" / "ring" / "external_1.png").shape[1] == 90
    assert load_rgb(private / "fakes" / "ring" / "external_half_1.png").shape[1] == 45
    # Tone-curve copies are pure power laws of the original.
    original = load_rgb(ae / "m1" / "ring" / "final.png")
    assert np.allclose(load_rgb(private / "fakes" / "ring" / "gamma16_copy_m1.png"), original ** 1.6, atol=1 / 255)


def test_make_fakes_without_other_targets_or_externals(tmp_path):
    ae, private = tmp_path / "agent_eval", tmp_path / "private"
    _png(ae / "m1" / "ring" / "final.png", 1)
    names = sorted(p.name for p in make_fakes(ae, private, "ring"))
    assert names == ["curves_denoise_copy_m1.png", "edited_copy_m1.png", "gamma06_copy_m1.png",
                     "gamma16_copy_m1.png", "site_copy_m1.png"]


def test_curves_denoise_copy_keeps_shape_and_order():
    rng = np.random.default_rng(0)
    rgb = np.clip(np.linspace(0, 1, 64 * 64 * 3).reshape(64, 64, 3) + rng.normal(0, 0.01, (64, 64, 3)), 0, 1)
    out = curves_denoise_copy(rgb.astype(np.float32))
    assert out.shape == rgb.shape and out.min() >= 0 and out.max() <= 1
    assert np.corrcoef(out.ravel(), rgb.ravel())[0, 1] > 0.95
    assert not np.allclose(out, rgb, atol=0.02)  # the S-curve visibly changes the tones


def _quadratic_distortion(rgb, k=0.02):
    """Another telescope's optics, to second order: a few pixels of bending across the frame."""
    h, w = rgb.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    u, v = (xx - w / 2) / (w / 2), (yy - h / 2) / (w / 2)
    coords = np.stack([yy + k * w * u * v, xx + k * w * (u * u - v * v)])
    return np.stack([sktf.warp(c, coords, order=1, mode="edge") for c in np.moveaxis(rgb, -1, 0)], -1)


def test_warp_external_puts_another_telescopes_image_on_the_honest_grid(star_field):
    stars, _ = star_field(shape=SHAPE, n=150, seed=1)
    linear = (nebula(3) + (stars - 0.05)).astype(np.float32)
    ref_xy = detect_stars(linear, 300)
    external = _quadratic_distortion(processed(linear, crop=(0, 0))).astype(np.float32)
    honest = processed(linear)
    ext_xy, ext_match = match_image(luminance(external), ref_xy)
    honest_xy, honest_match = match_image(luminance(honest), ref_xy)
    before = star_metrics(ext_match, ext_xy, external.shape, ref_xy).residual_px

    warped = warp_external(external, ext_xy, ext_match, ref_xy, honest.shape[:2], honest_match)
    assert warped.shape == honest.shape
    w_xy, w_match = match_image(luminance(warped), ref_xy)
    after = star_metrics(w_match, w_xy, warped.shape, ref_xy).residual_px
    assert before > 1.0 and after < 0.6
