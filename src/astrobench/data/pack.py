"""Copy raw FITS frames from the local Drive mirror into the clean dataset layout.

Layout: `<slug>/lights/<filter>/<file>`, `<slug>/flats/<filter>/<file>`,
`calibration/darks/<label>/<file>`, `calibration/bias/<file>`, plus `manifest.json`.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from astrobench.targets import GROUP_RE, PROCESSED_PREFIXES, SLUG_RE, Calibration, Target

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


_COPY_SUFFIX = re.compile(r" \(\d+\)(?=\.[^.]+$)")  # "0000 (2).fits"


def _name_key(p: Path) -> tuple[str, bool, str]:
    """Sort by name, but put an original before its " (n)" copy so the original name is the one kept."""
    return (_COPY_SUFFIX.sub("", p.name), bool(_COPY_SUFFIX.search(p.name)), p.name)


def _source_files(source_root: Path, rel_dir: str, exclude: tuple[str, ...]) -> list[Path]:
    d = source_root / rel_dir
    if not d.is_dir():
        raise FileNotFoundError(f"source dir not found: {d}")
    out, processed = [], []
    for p in sorted(d.iterdir(), key=_name_key):
        if p.name.startswith("."):  # AppleDouble (._x.fits), .DS_Store, ...
            continue
        if not p.is_file() or p.suffix.lower() not in FITS_SUFFIXES:
            continue
        if p.stat().st_size == 0:
            continue
        if any(fnmatch.fnmatch(p.name, pat) for pat in exclude):
            continue
        if p.name.startswith(PROCESSED_PREFIXES):
            processed.append(p.name)
            continue
        out.append(p)
    if processed:
        raise ValueError(f"{d} contains preprocessed/registered frames ({', '.join(processed[:5])}"
                         f"{', ...' if len(processed) > 5 else ''}); only raw subs may be packed. "
                         "Point the config at a raw-only folder or add an exclude pattern.")
    return out


def _copy_group(source_root: Path, dest_root: Path, dest_dir: str, source_dirs: list[str],
                exclude: tuple[str, ...], hashes: dict[str, str]) -> list[PackedFile]:
    """Copy every FITS file of `source_dirs` into `dest_dir`. `hashes` maps dest rel path -> sha256
    for files already written in this run (used to resolve name collisions).

    A file whose bytes already exist in `dest_dir` is skipped whatever its name (e.g. "0000 (2).fits");
    different files with the same name are kept as name__1, name__2, ...
    """
    packed = []
    (dest_root / dest_dir).mkdir(parents=True, exist_ok=True)
    in_dir = {h for r, h in hashes.items() if r.rsplit("/", 1)[0] == dest_dir}
    for rel_dir in source_dirs:
        for src in _source_files(source_root, rel_dir, exclude):
            digest = sha256_file(src)
            if digest in in_dir:
                continue  # byte-identical copy already packed into this directory
            n = 0
            while True:
                name = src.name if n == 0 else f"{src.stem}__{n}{src.suffix}"
                rel = f"{dest_dir}/{name}"
                if rel not in hashes:
                    break
                n += 1
            in_dir.add(digest)
            shutil.copy2(src, dest_root / rel)
            hashes[rel] = digest
            packed.append(PackedFile(rel, src.relative_to(source_root).as_posix(), digest,
                                     src.stat().st_size))
    return packed


def pack_dataset(source_root: Path, dest_root: Path, targets: list[Target],
                 calib: Calibration) -> list[PackedFile]:
    source_root, dest_root = Path(source_root), Path(dest_root)
    for t in targets:  # these become directory names; never let them escape dest_root
        if not SLUG_RE.match(t.slug):
            raise ValueError(f"invalid slug {t.slug!r}")
        bad = [g for g in (*t.lights, *t.flats) if not GROUP_RE.match(g)]
        if bad:
            raise ValueError(f"{t.slug}: invalid group names {bad}")
    if bad := [g for g in calib.darks if not GROUP_RE.match(g)]:
        raise ValueError(f"calibration.darks: invalid group names {bad}")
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
