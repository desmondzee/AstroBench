from dataclasses import dataclass, field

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


@pytest.fixture
def five_targets():
    return list(FIVE_TARGETS)
