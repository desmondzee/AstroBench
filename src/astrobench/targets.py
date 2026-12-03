"""Benchmark targets and the shared calibration library, loaded from `data/targets.toml`.

All source paths are directories relative to the raw mirror root (a local copy of the Drive folder).
Any path value may be a string or a list of strings; it is normalised to a list.

Only raw frames may be packed, so paths through processed-data folders (process/, clean/, pixinsight/,
masters/, jpeg/, _duplicates/) or pp_/r_ (preprocessed/registered) names are rejected, as are paths that
could escape the mirror or the dataset layout.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import PurePosixPath, Path

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # filter names / dark labels become dir names
FORBIDDEN_SEGMENTS = frozenset({"process", "clean", "pixinsight", "masters", "jpeg", "_duplicates"})
PROCESSED_PREFIXES = ("pp_", "r_")  # PixInsight/DSS preprocessed and registered frames


@dataclass(frozen=True)
class Target:
    slug: str
    name: str
    lights: dict[str, list[str]]  # filter -> source dirs
    flats: dict[str, list[str]]  # filter -> source dirs
    exclude: tuple[str, ...] = ()  # fnmatch patterns on file names
    blurb: str = ""  # one line for the website


@dataclass(frozen=True)
class Calibration:
    darks: dict[str, list[str]]  # exposure label ("120s") -> source dirs
    bias: list[str]  # source dirs


def check_source_path(path: str, where: str) -> str:
    """Raise ValueError unless `path` is a safe relative path to raw frames."""
    if not path or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path):
        raise ValueError(f"{where}: source path must be relative and non-empty, got {path!r}")
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if ".." in parts:
        raise ValueError(f"{where}: source path must not contain '..': {path!r}")
    for part in parts:
        if part.lower() in FORBIDDEN_SEGMENTS:
            raise ValueError(f"{where}: {path!r} goes through {part!r}; only raw subs may be packed")
        if part.startswith(PROCESSED_PREFIXES):
            raise ValueError(f"{where}: {path!r} has a preprocessed/registered ({part[:3]!r}) name")
    return path


def _as_list(value, where: str) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list) and all(isinstance(v, str) for v in value):
        values = list(value)
    else:
        raise ValueError(f"{where}: expected a string or a list of strings, got {value!r}")
    return [check_source_path(v, where) for v in values]


def _dir_map(table: dict | None, where: str) -> dict[str, list[str]]:
    out = {}
    for k, v in (table or {}).items():
        if not GROUP_RE.match(str(k)):
            raise ValueError(f"{where}: invalid group name {k!r} (must match {GROUP_RE.pattern})")
        out[str(k)] = _as_list(v, f"{where}.{k}")
    return out


def _blurb(value, slug: str) -> str:
    if not isinstance(value, str) or "\n" in value:
        raise ValueError(f"{slug}.blurb: expected a one-line string, got {value!r}")
    return value.strip()


def load_targets(path: Path) -> tuple[list[Target], Calibration]:
    raw = tomllib.loads(Path(path).read_text())
    targets: list[Target] = []
    seen: set[str] = set()
    for t in raw.get("target", []):
        slug = t["slug"]
        if not isinstance(slug, str) or not SLUG_RE.match(slug):
            raise ValueError(f"invalid slug {slug!r}: must match {SLUG_RE.pattern}")
        if slug in seen:
            raise ValueError(f"duplicate slug: {slug}")
        seen.add(slug)
        targets.append(Target(
            slug=slug,
            name=t["name"],
            lights=_dir_map(t.get("lights"), f"{slug}.lights"),
            flats=_dir_map(t.get("flats"), f"{slug}.flats"),
            exclude=tuple(t.get("exclude", [])),
            blurb=_blurb(t.get("blurb", ""), slug),
        ))
    cal = raw.get("calibration", {})
    calib = Calibration(
        darks=_dir_map(cal.get("darks"), "calibration.darks"),
        bias=_as_list(cal["bias"], "calibration.bias") if "bias" in cal else [],
    )
    return targets, calib
