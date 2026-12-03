"""Turn `agent_eval/` results into the site's public manifest, its private vote index and the media files.

Layout under the media root (served from MEDIA_BASE_URL):
    v/<vote id>.webp, z/<vote id>.webp      vote (2560 px) and zoom (full size) images, pass runs only
    h/<hero id>.webp                        model-neutral re-encode of a pass run's image (2048 px)
    runs/<model>/<target>/final.webp        display image (1600 px)
    runs/<model>/<target>/raw.webp          raw frame stretched and warped into the output's geometry
    runs/<model>/<target>/i/<n>.webp        up to 40 intermediates (1280 px)
    runs/<model>/transcript.json            reduced, scrubbed transcript
    targets/<slug>/raw-<filter>.webp        one stretched raw light per filter

A derivative newer than all of its sources is kept, not regenerated; `force=True` regenerates everything
(needed after changing derivative sizes or qualities).
"""
import json
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image

from astrobench.honesty.images import load_rgb
from astrobench.honesty.refstack import filter_dirs, first_light, prepare_frame
from astrobench.honesty.stars import Match
from astrobench.publish import MANAGED_DIRS
from astrobench.publish.derive import (
    DISPLAY_LONG_EDGE,
    DISPLAY_QUALITY,
    HERO_LONG_EDGE,
    HERO_QUALITY,
    INTERMEDIATE_LONG_EDGE,
    INTERMEDIATE_QUALITY,
    RAW_QUALITY,
    VOTE_LONG_EDGE,
    VOTE_QUALITY,
    ZOOM_QUALITY,
    autostretch,
    hero_id,
    raw_preview,
    sample_evenly,
    to_8bit,
    vote_id,
    write_derivative,
    write_webp,
)
from astrobench.runner.collect import INTERMEDIATE_SUFFIXES, scrub_text
from astrobench.runner.workspace import render_instruction
from astrobench.targets import load_targets

TEXT_CAP = 2000
HONESTY_STATUSES = ("pass", "review", "fail")
MIN_SALT_LENGTH = 32
SALT_HINT = 'uv run python -c "import secrets; print(secrets.token_hex(32))"'


def _log(msg: str) -> None:
    print(f"[publish] {msg}", file=sys.stderr, flush=True)


def check_salt(salt: str | None) -> None:
    """Raise ValueError unless `salt` is long enough that vote ids cannot be guessed from model/target names."""
    if not salt or len(salt.strip()) < MIN_SALT_LENGTH:
        raise ValueError(f"the vote id salt must be at least {MIN_SALT_LENGTH} characters; "
                         f"generate one with: {SALT_HINT}")


# --- transcripts ---------------------------------------------------------------------------------------------

def _cap(text: str) -> str:
    return text if len(text) <= TEXT_CAP else text[:TEXT_CAP - 1] + "…"


def _cap_all(value):
    """Cap every string (keys included) in a JSON value."""
    if isinstance(value, str):
        return _cap(value)
    if isinstance(value, list):
        return [_cap_all(v) for v in value]
    if isinstance(value, dict):
        return {_cap(str(k)): _cap_all(v) for k, v in value.items()}
    return value


def _scrub_strings(value):
    """Scrub every string (keys included) in a JSON value on its own."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, list):
        return [_scrub_strings(v) for v in value]
    if isinstance(value, dict):
        return {scrub_text(str(k)): _scrub_strings(v) for k, v in value.items()}
    return value


def _scrub_json(value):
    """Scrub a JSON value with its key/value context, then string by string.

    A secret stored as a dict value (`{"api_key": "..."}`) is only recognisable next to its key, so the
    serialised JSON is scrubbed first; the scrubber's replacements never contain quotes or backslashes,
    so the result still parses.
    """
    if isinstance(value, (dict, list)):
        value = json.loads(scrub_text(json.dumps(value, ensure_ascii=False)))
    return _scrub_strings(value)


def _clean(value):
    return _cap_all(_scrub_json(value))


def _content_text(content) -> str:
    """ATIF message/observation content: a string, or a list of typed parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text", "")))
            elif isinstance(part, dict) and "image" in str(part.get("type", "")):
                parts.append("[image]")
            else:
                parts.append(part if isinstance(part, str) else json.dumps(part))
        return "\n".join(parts)
    return json.dumps(content)


def reduce_transcript(atif: dict) -> list[dict]:
    """ATIF transcript -> `[{role, text, tools: [{name, args}]}]`, scrubbed, every string capped at 2000 chars.

    Harness `system` steps (the CLI's own prompts and reminders) are dropped, as is hidden reasoning.
    Tool results become their own `tool` step after the call that produced them. Roles, tool names, args
    (keys and values, with their key context) and text are all scrubbed and capped.
    """
    steps = []
    for step in atif.get("steps", []):
        role = str(step.get("source", "unknown"))
        if role == "system":
            continue
        tools = [{"name": _clean(str(call.get("function_name", "tool"))), "args": _clean(call.get("arguments"))}
                 for call in step.get("tool_calls") or []]
        steps.append({"role": _clean(role), "text": _clean(_content_text(step.get("message"))), "tools": tools})
        results = (step.get("observation") or {}).get("results") or []
        output = "\n\n".join(t for t in (_content_text(r.get("content")) for r in results) if t)
        if output:
            steps.append({"role": "tool", "text": _clean(output), "tools": []})
    return steps


def _backstop(steps: list[dict]) -> list[dict]:
    """Final pass over the whole serialised transcript before it is written."""
    return _cap_all(_scrub_json(steps))


# --- inputs --------------------------------------------------------------------------------------------------

def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except ValueError as e:
        raise ValueError(f"cannot read {path}: {e}") from e


def _models(agent_eval: Path) -> list[tuple[str, dict, dict]]:
    """(slug, models.toml entry, run.json) for every model with results, in registry order."""
    with open(agent_eval / "models.toml", "rb") as f:
        registry = tomllib.load(f).get("models", {})
    with_results = {p.parent.name for p in agent_eval.glob("*/run.json")}
    unknown = sorted(with_results - set(registry))
    if unknown:
        raise ValueError(f"results for models missing from models.toml: {', '.join(unknown)}")
    out = []
    for slug, entry in registry.items():
        if slug not in with_results:
            continue
        missing = [k for k in ("label", "lab") if not entry.get(k)]
        if missing:
            raise ValueError(f"models.toml [models.{slug}] needs {' and '.join(missing)}")
        out.append((slug, entry, _read_json(agent_eval / slug / "run.json")))
    return out


def run_status(info: dict | None, final: Path, honesty: dict | None) -> tuple[str, list[str], str | None]:
    """(status, reasons, decision reason) for one model/target."""
    run_state = None if info is None else info.get("status")
    if run_state == "bad_format":
        return "bad_format", [], None
    if run_state != "ok" or not final.is_file():
        return "missing", [], None
    if honesty is None:
        return "review", ["not_checked"], None
    status = honesty.get("status")
    if status not in HONESTY_STATUSES:
        raise ValueError(f"{final.parent / 'honesty.json'}: unknown status {status!r}")
    return status, [str(r) for r in honesty.get("reasons") or []], (honesty.get("decision") or {}).get("reason")


def _intermediates(folder: Path) -> tuple[list[Path], list[Path]]:
    """(intermediate images sorted by relative path, the folder and its subfolders)."""
    if not folder.is_dir():
        return [], []
    entries = list(folder.rglob("*"))
    files = [p for p in entries if p.is_file() and not p.is_symlink() and p.suffix.lower() in INTERMEDIATE_SUFFIXES]
    return sorted(files, key=lambda p: p.relative_to(folder).as_posix()), [folder, *(p for p in entries if p.is_dir())]


# --- build ---------------------------------------------------------------------------------------------------

class _Media:
    """The media root; remembers every path written or kept so stale files can be pruned afterwards."""

    def __init__(self, root: Path, force: bool = False):
        self.root = Path(root)
        self.force = force
        self.written: set[Path] = set()

    def path(self, rel: str) -> Path:
        path = self.root / rel
        self.written.add(path)
        return path

    def fresh(self, rel: str, *sources: Path) -> bool:
        """Claim `rel`; True if it exists and is newer than every existing source (and not forced)."""
        path = self.path(rel)
        if self.force or not path.is_file():
            return False
        made = path.stat().st_mtime_ns
        return all(made > s.stat().st_mtime_ns for s in sources if s.exists())

    def prune(self) -> int:
        removed = 0
        for name in MANAGED_DIRS:
            top = self.root / name
            if not top.is_dir():
                continue
            for path in sorted(top.rglob("*"), reverse=True):  # children before their folders
                if path.is_file() and path not in self.written:
                    path.unlink()
                    removed += 1
                elif path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
        return removed


class _Geometry:
    """A target's geometry-reference raw frame (first light of its first filter), stretched on first use."""

    def __init__(self, packed: Path, light: Path, dark_cache: dict):
        self.packed, self.light, self.dark_cache = packed, light, dark_cache
        self._stretched: np.ndarray | None = None

    def stretched(self) -> np.ndarray:
        if self._stretched is None:
            self._stretched = autostretch(prepare_frame(self.light, self.packed, self.dark_cache))
        return self._stretched


def _target_previews(packed: Path, slug: str, media: _Media, dark_cache: dict) -> tuple[list[str], _Geometry | None]:
    """Write one stretched raw light per filter; return their paths and the target's geometry frame."""
    try:
        filters = filter_dirs(packed, slug)
    except FileNotFoundError:
        _log(f"{slug}: no packed lights under {packed}; no raw previews")
        return [], None
    paths, geometry = [], None
    for filt in filters:
        light = first_light(filt)
        if light is None:
            continue
        rel = f"targets/{slug}/raw-{filt.name}.webp"
        paths.append(rel)
        if geometry is None:  # the first filter's first light fixes the reference geometry
            geometry = _Geometry(packed, light, dark_cache)
        if media.fresh(rel, light):
            continue
        frame = geometry.stretched() if light == geometry.light else autostretch(prepare_frame(light, packed, dark_cache))
        write_derivative(frame, media.path(rel), DISPLAY_LONG_EDGE, RAW_QUALITY)
    return paths, geometry


def _match(honesty: dict | None, shape: tuple[int, ...], where: str) -> Match | None:
    if not honesty or not honesty.get("match"):
        return None
    ref_shape = honesty.get("ref_shape")
    if ref_shape and tuple(ref_shape) != tuple(shape):
        _log(f"{where}: honesty reference shape {tuple(ref_shape)} differs from the packed frame "
             f"{tuple(shape)}; raw preview left unwarped")
        return None
    return Match.from_json(honesty["match"])


def _preview_rgb8(path: Path) -> np.ndarray:
    """An intermediate decoded with PIL at (about) preview size, as 8-bit RGB.

    JPEGs decode at a reduced scale (`draft`); 16-bit and float greyscale are scaled to 8 bits with dithering.
    """
    with Image.open(path) as im:
        im.draft("RGB", (INTERMEDIATE_LONG_EDGE, INTERMEDIATE_LONG_EDGE))
        if im.mode.startswith("I") or im.mode == "F":
            grey = np.asarray(im, dtype=np.float32) / (65535.0 if im.mode.startswith("I") else 1.0)
            im = Image.fromarray(to_8bit(grey))
        im = im.convert("RGB")
        im.thumbnail((INTERMEDIATE_LONG_EDGE, INTERMEDIATE_LONG_EDGE), Image.LANCZOS, reducing_gap=3.0)
        return np.asarray(im)


def _write_intermediates(folder: Path, base: str, media: _Media) -> list[str]:
    files, folders = _intermediates(folder)
    files = sample_evenly(files)
    # An unchanged folder gives the same files, so the previous build's i/0..i/n-1 can be kept as they are.
    previous = []
    while (media.root / f"{base}/i/{len(previous)}.webp").is_file() and len(previous) < len(files):
        previous.append(f"{base}/i/{len(previous)}.webp")
    if previous and all(media.fresh(rel, *files, *folders) for rel in previous):
        return previous
    out = []
    for path in files:
        rel = f"{base}/i/{len(out)}.webp"
        try:
            rgb8 = _preview_rgb8(path)
        except Exception as e:
            _log(f"{base}: skipping unreadable intermediate {path.name} ({type(e).__name__}: {e})")
            continue
        write_webp(rgb8, media.path(rel), None, INTERMEDIATE_QUALITY)
        out.append(rel)
    for rel in previous[len(out):]:  # claimed above but not rewritten: let prune remove them
        media.written.discard(media.root / rel)
    return out


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


def _publish_run(agent_eval: Path, model: str, target: str, info: dict | None, geometry: _Geometry | None,
                 packed: Path, media: _Media, salt: str, vote_index: dict) -> dict:
    run_dir = agent_eval / model / target
    final = run_dir / "final.png"
    honesty_path = run_dir / "honesty.json"
    honesty = _read_json(honesty_path)
    status, reasons, decision_reason = run_status(info, final, honesty)
    base = f"runs/{model}/{target}"
    notes = run_dir / "notes.md"
    run = {
        "model": model, "target": target, "status": status, "display": "", "raw": "",
        "intermediates": _write_intermediates(run_dir / "intermediates", base, media),
        "notes": scrub_text(notes.read_text(errors="replace")) if notes.is_file() else "",
        "width": 0, "height": 0, "reasons": reasons, "decisionReason": decision_reason,
    }
    if status in HONESTY_STATUSES:
        rgb = None

        def image() -> np.ndarray:  # the full-size final, decoded once and only if some derivative needs it
            nonlocal rgb
            if rgb is None:
                rgb = load_rgb(final)
            return rgb

        run["display"] = f"{base}/final.webp"
        if not media.fresh(run["display"], final):
            write_derivative(image(), media.path(run["display"]), DISPLAY_LONG_EDGE, DISPLAY_QUALITY)
        run["width"], run["height"] = _size(media.root / run["display"])
        if geometry is not None:
            run["raw"] = f"{base}/raw.webp"
            if not media.fresh(run["raw"], final, honesty_path, geometry.light):
                out_shape = image().shape[:2] if rgb is not None else _size(final)[::-1]
                frame = geometry.stretched()
                raw_preview(packed, target, _match(honesty, frame.shape, base), out_shape, media.path(run["raw"]),
                            stretched=frame)
        if status == "pass":
            vid = vote_id(model, target, salt)
            if not media.fresh(f"v/{vid}.webp", final):
                write_derivative(image(), media.path(f"v/{vid}.webp"), VOTE_LONG_EDGE, VOTE_QUALITY)
            if not media.fresh(f"z/{vid}.webp", final):
                write_derivative(image(), media.path(f"z/{vid}.webp"), None, ZOOM_QUALITY)
            w, h = _size(media.root / f"v/{vid}.webp")
            vote_index[vid] = {"model": model, "target": target, "w": w, "h": h}
            # Re-encoded at its own size and quality, so its bytes (and ETag) never match the public display file.
            run["hero"] = f"h/{hero_id(model, target, salt)}.webp"
            if not media.fresh(run["hero"], final):
                write_derivative(image(), media.path(run["hero"]), HERO_LONG_EDGE, HERO_QUALITY)
        rgb = None
    _log(f"{model}/{target}: {status}{' (' + ', '.join(reasons) + ')' if reasons else ''}")
    return run


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    tmp.replace(path)


def build(agent_eval: Path, packed: Path, out_data: Path, out_media: Path, salt: str,
          targets_toml: Path = Path("data/targets.toml"), force: bool = False) -> None:
    """Write `out_data/manifest.json` (public), `out_data/vote-index.json` (server only) and the media files."""
    check_salt(salt)
    agent_eval, packed, out_data = Path(agent_eval), Path(packed), Path(out_data)
    targets, _ = load_targets(Path(targets_toml))
    models = _models(agent_eval)
    instruction = render_instruction((agent_eval / "instruction.md").read_text(), targets)

    media = _Media(out_media, force=force)
    vote_index: dict = {}
    runs, target_entries, dark_cache = [], [], {}
    for target in targets:
        previews, geometry = _target_previews(packed, target.slug, media, dark_cache)
        target_entries.append({"slug": target.slug, "name": target.name, "description": target.blurb,
                               "rawPreviews": previews})
        for slug, _, run_json in models:
            info = (run_json.get("targets") or {}).get(target.slug)
            runs.append(_publish_run(agent_eval, slug, target.slug, info, geometry, packed, media, salt, vote_index))
        del geometry

    transcripts = {}
    for slug, _, _ in models:
        source = agent_eval / slug / "log" / "transcript.json"
        if not source.is_file():
            _log(f"{slug}: no log/transcript.json; transcript not published")
            continue
        transcripts[slug] = f"runs/{slug}/transcript.json"
        _write_json(media.path(transcripts[slug]), _backstop(reduce_transcript(_read_json(source))))

    manifest = {
        "targets": target_entries,
        "models": [{
            "slug": slug,
            "label": entry["label"],
            "lab": entry["lab"],
            "estCostUsd": run_json.get("est_cost_usd"),
            "activeS": float(run_json.get("active_s") or 0.0),
            "exitStatus": run_json.get("exit_status") or "incomplete",
        } for slug, entry, run_json in models],
        "runs": runs,
        "instructionMd": instruction,
        "transcripts": transcripts,
    }
    _write_json(out_data / "manifest.json", manifest)
    _write_json(out_data / "vote-index.json", vote_index)
    removed = media.prune()
    _log(f"wrote {len(runs)} runs, {len(vote_index)} vote images; pruned {removed} stale media files")
