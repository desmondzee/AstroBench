import numpy as np
import pytest


def make_star_field(shape=(600, 900), n=150, seed=0, fwhm=3.0):
    """Synthetic sky: Gaussian stars with log-uniform fluxes on a flat background plus noise.

    Returns (image, xy): xy is (n, 2) float x,y positions sorted by flux descending.
    """
    rng = np.random.default_rng(seed)
    h, w = shape
    margin = 12
    xy = np.column_stack([rng.uniform(margin, w - margin, n), rng.uniform(margin, h - margin, n)])
    flux = np.exp(rng.uniform(np.log(0.3), np.log(30.0), n))
    order = np.argsort(-flux)
    xy, flux = xy[order], flux[order]
    sigma = fwhm / 2.3548
    img = np.full(shape, 0.05)
    r = int(np.ceil(5 * sigma))
    for (x, y), f in zip(xy, flux):
        x0, y0 = int(round(x)), int(round(y))
        xs = np.arange(max(x0 - r, 0), min(x0 + r + 1, w))
        ys = np.arange(max(y0 - r, 0), min(y0 + r + 1, h))
        gx = np.exp(-((xs - x) ** 2) / (2 * sigma**2))
        gy = np.exp(-((ys - y) ** 2) / (2 * sigma**2))
        img[np.ix_(ys, xs)] += f / (2 * np.pi * sigma**2) * np.outer(gy, gx)
    img += rng.normal(0.0, 0.005, shape)
    return img.astype(np.float32), xy


@pytest.fixture
def star_field():
    """The star-field generator itself, so tests can call it with their own arguments."""
    return make_star_field
