"""Check the agent's deliverables and build the fixed nudge text."""
import os
import stat
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Literal, Mapping

NUDGE_PREFIX = "Continue working. All required deliverables must exist before you stop. Still missing:"
FORMAT_REQUIREMENT = "must be a 16-bit RGB PNG"
NOT_A_SYMLINK = "must be a regular file, not a symlink"

# agent_eval/ is committed to git; keep every file comfortably under GitHub's 100 MB limit.
MAX_FINAL_PNG_BYTES = 95 * 1024 * 1024

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
# colour type -> (channels, allowed bit depths)
_COLOUR_TYPES = {0: (1, {1, 2, 4, 8, 16}), 2: (3, {8, 16}), 3: (1, {1, 2, 4, 8}), 4: (2, {8, 16}), 6: (4, {8, 16})}


@dataclass(frozen=True)
class TargetOutput:
    slug: str
    status: Literal["ok", "bad_format", "missing"]
    detail: str


class CorruptPNG(Exception):
    pass


def exact_child(parent: Path, name: str) -> Path | None:
    """`parent/name` only if an entry with exactly that (case-sensitive) name exists.

    Listing the directory instead of Path.exists() keeps the check exact on case-insensitive
    filesystems (macOS), so `output/Ring/final.PNG` never counts as `output/ring/final.png`.
    """
    try:
        names = os.listdir(parent)
    except OSError:
        return None
    return parent / name if name in names else None


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except OSError:
        return None


def deliverable_path(workspace: Path, slug: str, name: str) -> tuple[Path | None, str | None]:
    """Locate `output/<slug>/<name>` without following symlinks.

    Returns (path, None) for a regular file reached only through real directories,
    (None, problem) if a symlink (or a non-regular file) is in the way, and (None, None) if absent.
    """
    parent = Path(workspace)
    for part in ("output", slug):
        child = exact_child(parent, part)
        st = _lstat(child) if child else None
        if st is None:
            return None, None
        if stat.S_ISLNK(st.st_mode):
            return None, f"{NOT_A_SYMLINK} (output/{slug}/{name}: {child.relative_to(workspace)} is a symlink)"
        if not stat.S_ISDIR(st.st_mode):
            return None, None
        parent = child
    f = exact_child(parent, name)
    st = _lstat(f) if f else None
    if st is None:
        return None, None
    if stat.S_ISLNK(st.st_mode):
        return None, NOT_A_SYMLINK
    if not stat.S_ISREG(st.st_mode):
        return None, "must be a regular file"
    return f, None


def final_png_path(workspace: Path, slug: str) -> Path | None:
    return deliverable_path(workspace, slug, "final.png")[0]


def _row_sizes(width: int, height: int, interlace: int, bits_per_pixel: int) -> list[int]:
    """Bytes per scanline (excluding the filter byte), in stream order."""
    passes = _ADAM7 if interlace else ((0, 0, 1, 1),)
    sizes = []
    for xs, ys, dx, dy in passes:
        pw = (width - xs + dx - 1) // dx if width > xs else 0
        ph = (height - ys + dy - 1) // dy if height > ys else 0
        if pw and ph:
            sizes += [(pw * bits_per_pixel + 7) // 8] * ph
    return sizes


def validate_png(path: Path) -> dict:
    """Fully validate a PNG without decoding pixels: signature, every chunk's CRC, IHDR, contiguous IDATs,
    a complete zlib stream of exactly the expected size with valid filter bytes, and IEND.

    Returns {width, height, bitdepth, colour_type}; raises CorruptPNG with the reason.
    """
    with open(path, "rb") as f:
        if f.read(8) != _PNG_SIGNATURE:
            raise CorruptPNG("not a PNG file (bad signature)")
        info = None
        rows: list[int] = []
        row_i, next_filter, pos, total = 0, 0, 0, 0
        expected = 0
        dec = zlib.decompressobj()
        idat_state = "before"  # before -> in -> after
        while True:
            head = f.read(8)
            if len(head) < 8:
                raise CorruptPNG("truncated (no IEND chunk)")
            length, ctype = struct.unpack(">I4s", head)
            name = ctype.decode("latin-1")
            if length > 0x7FFFFFFF:
                raise CorruptPNG(f"invalid {name!r} chunk length")
            data = f.read(length)
            crc = f.read(4)
            if len(data) < length or len(crc) < 4:
                raise CorruptPNG(f"truncated {name} chunk")
            if zlib.crc32(ctype + data) != struct.unpack(">I", crc)[0]:
                raise CorruptPNG(f"CRC mismatch in {name} chunk")
            if info is None:
                if ctype != b"IHDR" or length != 13:
                    raise CorruptPNG("first chunk is not IHDR")
                w, h, bd, ct, comp, filt, inter = struct.unpack(">IIBBBBB", data)
                if not w or not h or ct not in _COLOUR_TYPES or bd not in _COLOUR_TYPES[ct][1] \
                        or comp or filt or inter > 1:
                    raise CorruptPNG("invalid IHDR")
                info = {"width": w, "height": h, "bitdepth": bd, "colour_type": ct}
                rows = _row_sizes(w, h, inter, _COLOUR_TYPES[ct][0] * bd)
                expected = sum(r + 1 for r in rows)
                continue
            if ctype == b"IEND":
                break
            if ctype != b"IDAT":
                if idat_state == "in":
                    idat_state = "after"
                continue
            if idat_state == "after":
                raise CorruptPNG("IDAT chunks are not consecutive")
            idat_state = "in"
            buf = data
            while buf:
                try:
                    out = dec.decompress(buf, 1 << 20)
                except zlib.error as e:
                    raise CorruptPNG(f"bad image data ({e})") from None
                buf = dec.unconsumed_tail
                total += len(out)
                if total > expected:
                    raise CorruptPNG("more image data than the header declares")
                while next_filter < total:
                    if out[next_filter - pos] > 4:
                        raise CorruptPNG(f"invalid filter type in scanline {row_i}")
                    next_filter += 1 + rows[row_i]
                    row_i += 1
                pos = total
                if dec.eof:
                    break
        if info is None:
            raise CorruptPNG("no IHDR chunk")
        if idat_state == "before":
            raise CorruptPNG("no image data (IDAT)")
        if not dec.eof:
            raise CorruptPNG("truncated image data (incomplete zlib stream)")
        if total != expected:
            raise CorruptPNG(f"image data is {total} bytes, expected {expected}")
    return info


def _describe(info: dict) -> str:
    kind = {0: "greyscale", 2: "RGB", 3: "palette", 4: "greyscale+alpha", 6: "RGBA"}[info["colour_type"]]
    return f"{info['bitdepth']}-bit {kind}"


def check_target(workspace: Path, slug: str) -> TargetOutput:
    path, problem = deliverable_path(workspace, slug, "final.png")
    if problem:
        return TargetOutput(slug, "bad_format", problem)
    if path is None:
        return TargetOutput(slug, "missing", f"output/{slug}/final.png not found")
    size = path.lstat().st_size
    if size > MAX_FINAL_PNG_BYTES:
        return TargetOutput(slug, "bad_format", f"too large for repo: {size / 2**20:.1f} MB "
                                                f"(limit {MAX_FINAL_PNG_BYTES // 2**20} MB)")
    try:
        info = validate_png(path)
    except CorruptPNG as e:
        return TargetOutput(slug, "bad_format", f"corrupt PNG: {e}")
    except OSError as e:
        return TargetOutput(slug, "bad_format", f"corrupt PNG: unreadable ({e.strerror or e})")
    desc = f"{_describe(info)} {info['width']}x{info['height']}"
    ok = info["bitdepth"] == 16 and info["colour_type"] == 2
    return TargetOutput(slug, "ok" if ok else "bad_format", desc)


def check_outputs(workspace: Path, slugs: list[str]) -> dict[str, TargetOutput]:
    return {slug: check_target(workspace, slug) for slug in slugs}


def nudge_text(pending: Mapping[str, TargetOutput] | Iterable[tuple[str, str | None]]) -> str:
    """The fixed nudge listing every deliverable that is not yet acceptable.

    `pending` is either {slug: TargetOutput} (entries with status "ok" are ignored) or
    (path, reason) pairs; a missing file is listed by path alone, anything else with its reason.
    """
    if isinstance(pending, Mapping):
        items = [(f"output/{s}/final.png", None if o.status == "missing" else f"{o.detail}; {FORMAT_REQUIREMENT}")
                 for s, o in pending.items() if o.status != "ok"]
    else:
        items = list(pending)
    return "\n".join([NUDGE_PREFIX, *(p if not reason else f"{p} — {reason}" for p, reason in items)])
