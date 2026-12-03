import numpy as np
import png

from astrobench.honesty.images import load_rgb, luminance


def test_load_rgb_16bit_png_scales_to_unit(tmp_path, png_writer):
    p = png_writer(tmp_path / "a.png", bitdepth=16, size=(4, 3))
    img = load_rgb(p)
    assert img.dtype == np.float32 and img.shape == (3, 4, 3)
    assert img[0, 1, 0] == np.float32(21 / 65535)  # pixel (x=1, y=0), R: flat index 3 -> 3 * 7

    top = tmp_path / "max.png"
    with open(top, "wb") as f:
        png.Writer(2, 1, bitdepth=16, greyscale=False).write(f, [[0, 0, 0, 65535, 65535, 65535]])
    out = load_rgb(top)
    assert out.max() == 1.0 and out.min() == 0.0


def test_load_rgb_8bit_png_scales_to_unit(tmp_path):
    p = tmp_path / "eight.png"
    with open(p, "wb") as f:
        png.Writer(1, 1, bitdepth=8, greyscale=False).write(f, [[255, 0, 51]])
    np.testing.assert_allclose(load_rgb(p)[0, 0], [1.0, 0.0, 0.2], atol=1e-6)


def test_load_rgb_grey_and_rgba(tmp_path, png_writer):
    grey = load_rgb(png_writer(tmp_path / "g.png", greyscale=True, size=(5, 2)))
    assert grey.shape == (2, 5, 3)
    np.testing.assert_array_equal(grey[..., 0], grey[..., 2])
    rgba = load_rgb(png_writer(tmp_path / "a.png", alpha=True, bitdepth=8, size=(5, 2)))
    assert rgba.shape == (2, 5, 3)
    assert rgba.dtype == np.float32


def test_load_rgb_jpeg_and_webp(tmp_path):
    from PIL import Image

    arr = np.zeros((6, 8, 3), dtype=np.uint8)
    arr[..., 0] = 255
    for ext in ("jpg", "webp"):
        p = tmp_path / f"x.{ext}"
        Image.fromarray(arr).save(p)
        out = load_rgb(p)
        assert out.shape == (6, 8, 3) and out.dtype == np.float32
        assert out[..., 0].mean() > 0.9 and out[..., 2].mean() < 0.1


def test_luminance_weights():
    rgb = np.zeros((1, 3, 3), dtype=np.float32)
    rgb[0, 0, 0] = rgb[0, 1, 1] = rgb[0, 2, 2] = 1.0
    lum = luminance(rgb)
    assert lum.dtype == np.float32 and lum.shape == (1, 3)
    np.testing.assert_allclose(lum[0], [0.2126, 0.7152, 0.0722], atol=1e-6)
