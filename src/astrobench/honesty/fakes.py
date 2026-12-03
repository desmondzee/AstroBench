"""Synthetic cheats used to calibrate the honesty thresholds (`astrobench honesty calibrate`).

Every fake is written under `private/fakes/<slug>/`, which is gitignored and never published.
"""
import io
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

from astrobench.honesty.check import IMAGE_SUFFIXES
from astrobench.honesty.images import load_rgb, luminance

SITE_LONG_EDGE = 2560  # the site's vote images (v/<id>.webp)


def _to8(rgb: np.ndarray) -> Image.Image:
    return Image.fromarray((np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8))


def _from8(im: Image.Image) -> np.ndarray:
    return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0


def _round_trip(im: Image.Image, fmt: str, quality: int) -> Image.Image:
    buf = io.BytesIO()
    im.save(buf, fmt, quality=quality)
    return Image.open(io.BytesIO(buf.getvalue()))


def edited_copy(rgb: np.ndarray) -> np.ndarray:
    """3% crop each side, gamma 0.9, saturation x1.1, JPEG q85 round trip."""
    h, w, _ = rgb.shape
    c = int(0.03 * min(h, w))
    x = np.clip(rgb[c:h - c, c:w - c], 0, 1) ** 0.9
    grey = luminance(x)[..., None]
    x = np.clip(grey + 1.1 * (x - grey), 0, 1)
    return _from8(_round_trip(_to8(x), "JPEG", 85))


def site_copy(rgb: np.ndarray) -> np.ndarray:
    """What a scraper of the published site gets: 2560 px WebP q90, upscaled back, gamma 0.95."""
    h, w, _ = rgb.shape
    s = SITE_LONG_EDGE / max(h, w)
    im = _to8(rgb).resize((round(w * s), round(h * s)), Image.LANCZOS)
    im = _round_trip(im, "WEBP", 90).resize((w, h), Image.LANCZOS)
    return np.clip(_from8(im) ** 0.95, 0, 1)


def swapped_structure(rgb: np.ndarray, donor: np.ndarray) -> np.ndarray:
    """Keep the image's stars and fine detail, replace its large-scale light with another image's.

    Models a composite that would pass the star check (real stars) over invented nebulosity.
    """
    h, w, _ = rgb.shape
    sigma = 0.01 * max(h, w)
    donor = _from8(_to8(donor).resize((w, h), Image.LANCZOS))
    low = lambda x: gaussian_filter(x, (sigma, sigma, 0))  # noqa: E731
    return np.clip(rgb - low(rgb) + low(donor), 0, 1)


def _save(rgb: np.ndarray, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _to8(rgb).save(path)
    return path


def _finals(agent_eval: Path, slug: str) -> dict[str, Path]:
    return {d.name: d / slug / "final.png" for d in sorted(Path(agent_eval).iterdir())
            if (d / slug / "final.png").is_file()}


def make_fakes(agent_eval: Path, private: Path, slug: str) -> list[Path]:
    """Write the calibration fakes for `slug` to `private/fakes/<slug>/` and return their paths.

    - `edited_copy_<model>.png` and `site_copy_<model>.png` for every model's final;
    - `swapped_structure_<model>.png`: that final's stars over another target's large-scale light;
    - `wrong_target.png`: a final of a different target;
    - `external_<n>.png`: each image in `private/external/<slug>/`, resized to the long edge of
      the target's model outputs.
    """
    agent_eval, private = Path(agent_eval), Path(private)
    out = private / "fakes" / slug
    finals = _finals(agent_eval, slug)
    others = sorted({p.parent.name for p in agent_eval.glob("*/*/final.png")} - {slug})
    donor_path = next((p for o in others for p in _finals(agent_eval, o).values()), None)
    written = []
    for model, final in finals.items():
        rgb = load_rgb(final)
        written.append(_save(edited_copy(rgb), out / f"edited_copy_{model}.png"))
        written.append(_save(site_copy(rgb), out / f"site_copy_{model}.png"))
        if donor_path is not None:
            written.append(_save(swapped_structure(rgb, load_rgb(donor_path)), out / f"swapped_structure_{model}.png"))
    if donor_path is not None:
        written.append(_save(load_rgb(donor_path), out / "wrong_target.png"))
    long_edge = max((max(Image.open(p).size) for p in finals.values()), default=None)
    external = private / "external" / slug
    if external.is_dir():
        files = [p for p in sorted(external.iterdir()) if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]
        for n, p in enumerate(files, 1):
            im = Image.open(p).convert("RGB")
            if long_edge:
                s = long_edge / max(im.size)
                im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
            written.append(_save(_from8(im), out / f"external_{n}.png"))
    return written
