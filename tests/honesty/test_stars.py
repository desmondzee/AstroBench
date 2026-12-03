import numpy as np

from astrobench.honesty.stars import detect_stars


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
