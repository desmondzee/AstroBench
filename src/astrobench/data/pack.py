"""Copy raw FITS frames from the local Drive mirror into the clean dataset layout.

Layout: `<slug>/lights/<filter>/<file>`, `<slug>/flats/<filter>/<file>`,
`calibration/darks/<label>/<file>`, `calibration/bias/<file>`, plus `manifest.json`.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from astrobench.targets import Calibration, Target

FITS_SUFFIXES = {".fit", ".fits"}


@dataclass(frozen=True)
class PackedFile:
    dest: str  # relative to dest_root
    source: str  # relative to source_root
    sha256: str
    size: int


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _source_files(source_root: Path, rel_dir: str, exclude: tuple[str, ...]) -> list[Path]:
    d = source_root / rel_dir
    if not d.is_dir():
        raise FileNotFoundError(f"source dir not found: {d}")
    out = []
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.suffix.lower() not in FITS_SUFFIXES:
            continue
        if p.stat().st_size == 0:
            continue
        if any(fnmatch.fnmatch(p.name, pat) for pat in exclude):
            continue
        out.append(p)
    return out


def _copy_group(source_root: Path, dest_root: Path, dest_dir: str, source_dirs: list[str],
                exclude: tuple[str, ...], hashes: dict[str, str]) -> list[PackedFile]:
    """Copy every FITS file of `source_dirs` into `dest_dir`. `hashes` maps dest rel path -> sha256
    for files already written in this run (used to resolve name collisions)."""
    packed = []
    (dest_root / dest_dir).mkdir(parents=True, exist_ok=True)
    for rel_dir in source_dirs:
        for src in _source_files(source_root, rel_dir, exclude):
            digest = sha256_file(src)
            n = 0
            while True:
                name = src.name if n == 0 else f"{src.stem}__{n}{src.suffix}"
                rel = f"{dest_dir}/{name}"
                if rel not in hashes:
                    break
                if hashes[rel] == digest:
                    rel = None  # identical bytes already packed
                    break
                n += 1
            if rel is None:
                continue
            shutil.copy2(src, dest_root / rel)
            hashes[rel] = digest
            packed.append(PackedFile(rel, src.relative_to(source_root).as_posix(), digest,
                                     src.stat().st_size))
    return packed


def pack_dataset(source_root: Path, dest_root: Path, targets: list[Target],
                 calib: Calibration) -> list[PackedFile]:
    source_root, dest_root = Path(source_root), Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    files: list[PackedFile] = []
    for t in targets:
        for kind, groups in (("lights", t.lights), ("flats", t.flats)):
            for filt, dirs in groups.items():
                files += _copy_group(source_root, dest_root, f"{t.slug}/{kind}/{filt}", dirs,
                                     t.exclude, hashes)
    for label, dirs in calib.darks.items():
        files += _copy_group(source_root, dest_root, f"calibration/darks/{label}", dirs, (), hashes)
    files += _copy_group(source_root, dest_root, "calibration/bias", calib.bias, (), hashes)
    (dest_root / "manifest.json").write_text(
        json.dumps([asdict(f) for f in files], indent=2) + "\n")
    return files
