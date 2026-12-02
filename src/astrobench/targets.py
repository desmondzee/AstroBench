"""Benchmark targets and the shared calibration library, loaded from `data/targets.toml`.

All source paths are directories relative to the raw mirror root (a local copy of the Drive folder).
Any path value may be a string or a list of strings; it is normalised to a list.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Target:
    slug: str
    name: str
    lights: dict[str, list[str]]  # filter -> source dirs
    flats: dict[str, list[str]]  # filter -> source dirs
    exclude: tuple[str, ...] = ()  # fnmatch patterns on file names


@dataclass(frozen=True)
class Calibration:
    darks: dict[str, list[str]]  # exposure label ("120s") -> source dirs
    bias: list[str]  # source dirs


def _as_list(value, where: str) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise ValueError(f"{where}: expected a string or a list of strings, got {value!r}")


def _dir_map(table: dict | None, where: str) -> dict[str, list[str]]:
    return {str(k): _as_list(v, f"{where}.{k}") for k, v in (table or {}).items()}


def load_targets(path: Path) -> tuple[list[Target], Calibration]:
    raw = tomllib.loads(Path(path).read_text())
    targets: list[Target] = []
    seen: set[str] = set()
    for t in raw.get("target", []):
        slug = t["slug"]
        if slug in seen:
            raise ValueError(f"duplicate slug: {slug}")
        seen.add(slug)
        targets.append(Target(
            slug=slug,
            name=t["name"],
            lights=_dir_map(t.get("lights"), f"{slug}.lights"),
            flats=_dir_map(t.get("flats"), f"{slug}.flats"),
            exclude=tuple(t.get("exclude", [])),
        ))
    cal = raw.get("calibration", {})
    calib = Calibration(
        darks=_dir_map(cal.get("darks"), "calibration.darks"),
        bias=_as_list(cal["bias"], "calibration.bias") if "bias" in cal else [],
    )
    return targets, calib
