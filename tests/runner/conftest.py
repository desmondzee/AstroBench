from dataclasses import dataclass, field
from pathlib import Path

import png
import pytest


@dataclass(frozen=True)
class FakeTarget:
    """Stand-in for astrobench.targets.Target: the runner only needs .slug and .name."""

    slug: str
    name: str
    lights: dict = field(default_factory=dict)
    flats: dict = field(default_factory=dict)
    exclude: tuple = ()


FIVE_TARGETS = [
    FakeTarget("california", "California Nebula (NGC 1499)"),
    FakeTarget("eagle", "Eagle Nebula (M16)"),
    FakeTarget("pleiades", "Pleiades (M45)"),
    FakeTarget("m82", "Cigar Galaxy (M82)"),
    FakeTarget("ring", "Ring Nebula (M57)"),
]


def write_png(path: Path, bitdepth: int = 16, greyscale: bool = False, alpha: bool = False,
              size: tuple[int, int] = (4, 3)) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    planes = (1 if greyscale else 3) + (1 if alpha else 0)
    maxval = (1 << bitdepth) - 1
    rows = [[(x * 7 + y * 3) % (maxval + 1) for x in range(w * planes)] for y in range(h)]
    with open(path, "wb") as f:
        png.Writer(w, h, bitdepth=bitdepth, greyscale=greyscale, alpha=alpha).write(f, rows)
    return path


@pytest.fixture
def five_targets():
    return list(FIVE_TARGETS)


@pytest.fixture
def png_writer():
    return write_png
