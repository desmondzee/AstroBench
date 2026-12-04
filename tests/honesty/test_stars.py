import json

import numpy as np
import pytest
from skimage import transform as sktf

from astrobench.honesty.stars import Match, StarMetrics, detect_stars, find_transform, star_metrics


def test_detect_stars_recovers_field(star_field):
    img, xy = star_field()
    found = detect_stars(img)
    assert found.ndim == 2 and found.shape[1] == 2
    top = xy[:50]
    dist = np.hypot(top[:, None, 0] - found[None, :, 0], top[:, None, 1] - found[None, :, 1])
    assert (dist.min(axis=1) <= 1.5).mean() >= 0.9
    assert np.hypot(*(found[0] - xy[0])) <= 1.5


def test_detect_stars_caps_count(star_field):
    img, _ = star_field()
    assert len(detect_stars(img, 40)) == 40


# --- alignment and match metrics -------------------------------------------------------------

def _warp(img, forward, out_shape):
    """Warp img with `forward` (reference coords -> output coords, skimage convention)."""
    return sktf.warp(img, forward.inverse, output_shape=out_shape, order=1, mode="constant", cval=0.05)


def _assert_maps_back(match, out_xy, forward, n=50, tol=1.0):
    """match.apply must send output star positions to where `forward` came from."""
    out_xy = out_xy[:n]
    expected = forward.inverse(out_xy)
    err = np.hypot(*(match.apply(out_xy) - expected).T)
    assert np.median(err) < tol
    assert (err < tol).mean() >= 0.9


def test_find_transform_recovers_rotation_shift(star_field):
    img, ref_xy = star_field(seed=1)
    h, w = img.shape
    centre = np.array([w / 2, h / 2])
    forward = (
        sktf.SimilarityTransform(translation=-centre)
        + sktf.SimilarityTransform(rotation=np.deg2rad(30))
        + sktf.SimilarityTransform(translation=centre + (40, -25))
    )
    out = _warp(img, forward, img.shape)
    out_xy = detect_stars(out)
    match = find_transform(out_xy, w, ref_xy)
    assert match is not None and not match.mirrored
    assert match.n_inliers >= 8
    _assert_maps_back(match, out_xy, forward)


def test_find_transform_handles_mirror_and_rotation(star_field):
    img, ref_xy = star_field(seed=2)
    h, w = img.shape
    flipped = img[:, ::-1]
    # rotate the flipped image by 180 degrees about its centre
    out = np.ascontiguousarray(flipped[::-1, ::-1])
    out_xy = detect_stars(out)
    # reference (x, y) -> output (w-1-x flipped, then 180 rotation): (x, y) -> (x, h-1-y)
    forward = sktf.AffineTransform(matrix=np.array([[1, 0, 0], [0, -1, h - 1], [0, 0, 1.0]]))
    match = find_transform(out_xy, w, ref_xy)
    assert match is not None
    assert match.mirrored is True
    _assert_maps_back(match, out_xy, forward)


def test_find_transform_handles_half_scale(star_field):
    img, ref_xy = star_field(seed=3)
    out = sktf.rescale(img, 0.5, order=1, anti_aliasing=True, preserve_range=True).astype(np.float32)
    out_xy = detect_stars(out)
    # rescale maps pixel centres as x_out = (x + 0.5) * 0.5 - 0.5
    forward = sktf.AffineTransform(matrix=np.array([[0.5, 0, -0.25], [0, 0.5, -0.25], [0, 0, 1.0]]))
    match = find_transform(out_xy, out.shape[1], ref_xy)
    assert match is not None and not match.mirrored
    _assert_maps_back(match, out_xy, forward)
    assert np.sqrt(abs(np.linalg.det(match.matrix[:2, :2]))) == pytest.approx(2.0, rel=0.02)


def test_find_transform_empty_output_returns_none(star_field):
    _, ref_xy = star_field(shape=(600, 900), n=60, seed=1)
    assert find_transform(np.empty((0, 2)), 900, ref_xy) is None


def test_find_transform_too_few_points_returns_none(star_field):
    _, ref_xy = star_field(shape=(600, 900), n=60, seed=1)
    assert find_transform(ref_xy[:2], 900, ref_xy) is None
    assert find_transform(ref_xy, 900, ref_xy[:2]) is None


def test_find_transform_unrelated_field_returns_none_or_low_recall(star_field):
    _, ref_xy = star_field(seed=4)
    out, _ = star_field(seed=5)
    out_xy = detect_stars(out)
    match = find_transform(out_xy, out.shape[1], ref_xy)
    if match is not None:
        assert star_metrics(match, out_xy, out.shape, ref_xy).recall < 0.2


def test_recall_ignores_reference_stars_outside_footprint(star_field):
    img, ref_xy = star_field(seed=6)
    h, w = img.shape
    y0, y1 = int(h * 0.3), int(h * 0.7)
    x0, x1 = int(w * 0.3), int(w * 0.7)
    out = np.ascontiguousarray(img[y0:y1, x0:x1])
    out_xy = detect_stars(out)
    match = find_transform(out_xy, out.shape[1], ref_xy)
    assert match is not None
    metrics = star_metrics(match, out_xy, out.shape, ref_xy, n_ref=100)
    assert isinstance(metrics, StarMetrics)
    assert metrics.n_ref_in_footprint < 100
    assert metrics.recall >= 0.9


def test_precision_counts_fake_stars(star_field):
    img, ref_xy = star_field(seed=7)
    h, w = img.shape
    rng = np.random.default_rng(70)
    sigma = 3.0 / 2.3548
    fake = img.copy()
    yy, xx = np.mgrid[0:h, 0:w]
    for x, y in zip(rng.uniform(15, w - 15, 100), rng.uniform(15, h - 15, 100)):
        x0, y0 = int(x), int(y)
        sl = (slice(y0 - 10, y0 + 11), slice(x0 - 10, x0 + 11))
        fake[sl] += 20.0 / (2 * np.pi * sigma**2) * np.exp(
            -((xx[sl] - x) ** 2 + (yy[sl] - y) ** 2) / (2 * sigma**2)
        )
    out_xy = detect_stars(fake)
    match = find_transform(detect_stars(img), w, ref_xy)
    assert match is not None
    clean = star_metrics(match, detect_stars(img), img.shape, ref_xy)
    metrics = star_metrics(match, out_xy, fake.shape, ref_xy)
    assert clean.precision >= 0.9
    assert metrics.precision <= 0.6


def test_match_json_round_trip_and_apply():
    m = Match(matrix=np.array([[0.0, -1.0, 5.0], [1.0, 0.0, 2.0], [0.0, 0.0, 1.0]]), mirrored=True, n_inliers=12)
    m2 = Match.from_json(json.loads(json.dumps(m.to_json())))
    assert m2.mirrored is True and m2.n_inliers == 12
    assert np.allclose(m2.matrix, m.matrix)
    assert np.allclose(m.apply(np.array([[1.0, 0.0], [0.0, 3.0]])), [[5.0, 3.0], [2.0, 2.0]])


def test_match_image_falls_back_to_compact_detection(star_field, monkeypatch):
    from astrobench.honesty import stars

    img, ref_xy = star_field(seed=3)
    seen = []

    def fake_find(xy, width, ref):
        seen.append(len(seen))
        return None if len(seen) == 1 else Match(np.eye(3), False, 9 + len(seen))

    monkeypatch.setattr(stars, "find_transform", fake_find)
    xy, match = stars.match_image(img, ref_xy)
    assert len(seen) == len(stars.DETECTION_VARIANTS)  # never reached _GOOD_INLIERS, so all tried
    assert match.n_inliers == 9 + len(seen) and len(xy) > 0


def test_match_image_stops_at_a_strong_match(star_field):
    from astrobench.honesty.stars import match_image

    img, ref_xy = star_field(seed=4)
    xy, match = match_image(img, ref_xy)
    assert match is not None and match.n_inliers >= 8 and len(xy) > 0


def test_detect_stars_retries_without_deblending_on_overflow(star_field, monkeypatch):
    from astrobench.honesty import stars

    img, _ = star_field(seed=2)
    real, calls = stars.sep.extract, []

    def flaky(*args, **kwargs):
        calls.append(kwargs.get("deblend_nthresh"))
        if len(calls) == 1:
            raise Exception("object deblending overflow: limit of sub-objects reached while deblending.")
        return real(*args, **kwargs)

    monkeypatch.setattr(stars.sep, "extract", flaky)
    assert len(stars.detect_stars(img, 40)) == 40
    assert calls == [None, 1]


def test_recall_and_precision_use_the_same_reference_pixel_tolerance():
    """A coarse output (2 reference px per output px) whose stars sit 4 reference px off: neither
    recall nor precision counts them (the tolerance is in reference pixels for both)."""
    ref_xy = np.array([[100.0 + 40 * i, 100.0 + 30 * (i % 5)] for i in range(20)])
    match = Match(np.array([[2.0, 0, 0], [0, 2.0, 0], [0, 0, 1]]), False, 20)
    out_xy = (ref_xy + [4.0, 0.0]) / 2.0
    metrics = star_metrics(match, out_xy, (400, 600), ref_xy)
    assert metrics.n_ref_in_footprint == 20
    assert metrics.recall == 0.0 and metrics.precision == 0.0
    near = star_metrics(match, (ref_xy + [2.0, 0.0]) / 2.0, (400, 600), ref_xy)
    assert near.recall == 1.0 and near.precision == 1.0
