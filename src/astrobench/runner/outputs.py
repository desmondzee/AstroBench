"""Check the agent's deliverables and build the fixed nudge text."""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import png

NUDGE_PREFIX = "Continue working. All required deliverables must exist before you stop. Still missing:"


@dataclass(frozen=True)
class TargetOutput:
    slug: str
    status: Literal["ok", "bad_format", "missing"]
    detail: str


def _exact_child(parent: Path, name: str) -> Path | None:
    """`parent/name` only if an entry with exactly that (case-sensitive) name exists.

    Listing the directory instead of Path.exists() keeps the check exact on case-insensitive
    filesystems (macOS), so `output/Ring/final.PNG` never counts as `output/ring/final.png`.
    """
    try:
        names = os.listdir(parent)
    except OSError:
        return None
    return parent / name if name in names else None


def final_png_path(workspace: Path, slug: str) -> Path | None:
    out = _exact_child(Path(workspace), "output")
    target = _exact_child(out, slug) if out else None
    return _exact_child(target, "final.png") if target else None


def _describe(info: dict) -> str:
    if info.get("palette"):
        kind = "palette"
    elif info.get("greyscale"):
        kind = "greyscale+alpha" if info.get("alpha") else "greyscale"
    else:
        kind = "RGBA" if info.get("alpha") else "RGB"
    return f"{info['bitdepth']}-bit {kind}"


def check_target(workspace: Path, slug: str) -> TargetOutput:
    path = final_png_path(workspace, slug)
    if path is None or not path.is_file():
        return TargetOutput(slug, "missing", f"output/{slug}/final.png not found")
    try:
        with open(path, "rb") as f:
            width, height, _rows, info = png.Reader(file=f).read()
    except Exception as e:  # noqa: BLE001 - any parse failure means no usable image
        return TargetOutput(slug, "missing", f"output/{slug}/final.png unreadable: {e}")
    desc = f"{_describe(info)} {width}x{height}"
    ok = info["bitdepth"] == 16 and info["planes"] == 3 and not info.get("greyscale") and not info.get("alpha")
    return TargetOutput(slug, "ok" if ok else "bad_format", desc)


def check_outputs(workspace: Path, slugs: list[str]) -> dict[str, TargetOutput]:
    return {slug: check_target(workspace, slug) for slug in slugs}


def nudge_text(missing_slugs: list[str]) -> str:
    return "\n".join([NUDGE_PREFIX, *(f"output/{s}/final.png" for s in missing_slugs)])
