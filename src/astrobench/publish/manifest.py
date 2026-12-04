"""Turn `agent_eval/` results into the site's public manifest, its private vote index and the media files.

The media root (default `site/media/`) is private: it ships inside the site's deployment and the site serves
it through route handlers at `/media/...`, never as static files, because everything under `runs/` names its
model and must stay hidden from a visitor until they have voted. Layout under the media root:
    v/<vote id>.webp, z/<vote id>.webp      vote (2560 px) and zoom (full size) images, pass runs only   [anyone]
    h/<hero id>.webp                        model-neutral re-encode of a pass run's image (2048 px)       [anyone]
    targets/<slug>/raw-<filter>.webp        one stretched raw light per filter                            [anyone]
    runs/<model>/<target>/final.webp        display image (1600 px)                                      [after voting]
    runs/<model>/<target>/raw.webp          raw frame stretched and warped into the output's geometry    [after voting]
    runs/<model>/<target>/i/<n>.webp        up to 40 intermediates (1280 px)                             [after voting]
    runs/<model>/transcript.json            reduced, scrubbed transcript                                 [after voting]

A derivative is regenerated only when the fingerprint of its sources (path and content hash) or its
parameters changed since the last build. The fingerprints live in `<media>/.build-state.json`,
as salted hashes so the file links no vote or hero id to a model. `force=True` regenerates everything.
"""
import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image

from astrobench.honesty.check import verdict_is_current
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
    MAX_MEDIA_BYTES,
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
from astrobench.publish.scrub import (REDACTED, Scrubber, argv_redactions, clean, cut_safely,
                                      load_exact_secrets, patterns)
from astrobench.runner.collect import INTERMEDIATE_SUFFIXES
from astrobench.runner.workspace import render_instruction
from astrobench.targets import load_targets

TEXT_CAP = 2000
MAX_NOTES_CHARS = 100_000
NOTES_READ_MARGIN = 65_536  # read past the cap so the exact pass sees a secret that straddles it
HONESTY_STATUSES = ("pass", "review", "fail")
MIN_SALT_LENGTH = 32
MIN_SALT_DISTINCT = 16
# token_urlsafe, not token_hex: 64 hex digits miss at least one of the 16 hex symbols about 1 time in 4.
SALT_HINT = 'uv run python -c "import secrets; print(secrets.token_urlsafe(32))"'
STATE_FILE = ".build-state.json"  # hidden: `publish upload` skips dotfiles


def _log(msg: str) -> None:
    print(f"[publish] {msg}", file=sys.stderr, flush=True)


def check_salt(salt: str | None) -> None:
    """Raise ValueError unless `salt` is long enough that vote ids cannot be guessed from model/target names."""
    salt = (salt or "").strip()
    if len(salt) < MIN_SALT_LENGTH or len(set(salt)) < MIN_SALT_DISTINCT:
        raise ValueError(f"the vote id salt must be at least {MIN_SALT_LENGTH} characters with at least "
                         f"{MIN_SALT_DISTINCT} distinct ones; generate one with: {SALT_HINT}")


def check_media_root(out_media: Path) -> None:
    """Raise ValueError if `out_media` resolves to the site's `site/public/` folder or inside it, where Next.js
    would serve every file as a static asset to anyone, model-labelled ones included. The site serves media
    only through its route handlers."""
    parts = Path(out_media).resolve().parts
    if any(parts[i:i + 2] == ("site", "public") for i in range(len(parts) - 1)):
        raise ValueError(f"refusing to write media under site/public/ ({out_media}): files there are served "
                         "to anyone, before they vote; use the private site/media/ (the default)")


# --- transcripts ---------------------------------------------------------------------------------------------

ROLES = ("user", "agent")  # published as is; any other non-system source becomes "other"


def _content_text(content, scrub: Scrubber) -> str:
    """ATIF message/observation content as scrubbed display text: a string, or typed parts. Each part is
    scrubbed on its own (structured parts as data, before they are serialised), so a JSON string part is
    still parsed whole. Several parts are also read as argv (`["mysql", "-p", "x"]`), and their joined text is
    pattern-scrubbed again, for context that spans parts (`password:` in one, the value in the next). The
    caller caps the joined text."""
    if content is None:
        return ""
    parts = content if isinstance(content, list) else [content]
    raw = [part if isinstance(part, str) else part.get("text") if isinstance(part, dict) else None
           for part in parts]
    keeps = argv_redactions(raw) if len(parts) > 1 else [None] * len(parts)  # parts that read as argv
    texts = []
    for part, keep in zip(parts, keeps):
        if keep is not None:
            texts.append(scrub.string(keep) + REDACTED)
        elif isinstance(part, str):
            texts.append(scrub.string(part))
        elif isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(scrub.string(part["text"]))
        elif isinstance(part, dict) and "image" in str(part.get("type", "")):
            texts.append("[image]")
        else:
            texts.append(json.dumps(scrub.value(part), ensure_ascii=False))
    joined = "\n".join(texts)
    return patterns(cut_safely(joined, scrub.window)) if len(texts) > 1 else joined


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def reduce_transcript(atif, scrubber: Scrubber | None = None) -> list[dict]:
    """ATIF transcript -> `[{role, text, tools: [{name, args}]}]`, scrubbed, every string capped at 2000 chars.

    Harness `system` steps (the CLI's own prompts and reminders) are dropped, as is hidden reasoning.
    Tool results become their own `tool` step after the call that produced them. Roles are reduced to
    user/agent/other; tool names, args (structurally) and text all go through the scrubber. Malformed
    input (wrong types, missing fields, bare strings for calls) is coerced or skipped, never raised on.
    """
    scrub = scrubber or Scrubber(cap=TEXT_CAP)
    steps = []
    for step in _as_list(_as_dict(atif).get("steps")):
        if not isinstance(step, dict):
            continue
        source = step.get("source")
        if source == "system":
            continue
        tools = []
        for call in _as_list(step.get("tool_calls")):
            if isinstance(call, dict):
                tools.append({"name": scrub.string(str(call.get("function_name") or "tool")),
                              "args": scrub.value(call.get("arguments"))})
            else:
                tools.append({"name": "tool", "args": scrub.value(call)})
        steps.append({"role": source if source in ROLES else "other",
                      "text": scrub.capped(_content_text(step.get("message"), scrub)), "tools": tools})
        results = _as_list(_as_dict(step.get("observation")).get("results"))
        texts = [_content_text(r.get("content") if isinstance(r, dict) else r, scrub) for r in results]
        output = "\n\n".join(t for t in texts if t)
        if output:
            steps.append({"role": "tool", "text": scrub.capped(output), "tools": []})
    return steps


# --- inputs --------------------------------------------------------------------------------------------------

def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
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
    if not verdict_is_current(final.parent, final):
        # Written by an older check, or for a different image: never publish it, and never carry a human
        # decision over to an image it was not made about.
        return "review", ["not_checked"], None
    status = honesty.get("status")
    if status not in HONESTY_STATUSES:
        raise ValueError(f"{final.parent / 'honesty.json'}: unknown status {status!r}")
    return status, [str(r) for r in honesty.get("reasons") or []], (honesty.get("decision") or {}).get("reason")


def _intermediates(folder: Path) -> list[Path]:
    """Intermediate images, sorted by relative path."""
    if not folder.is_dir():
        return []
    files = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()
             and p.suffix.lower() in INTERMEDIATE_SUFFIXES]
    return sorted(files, key=lambda p: p.relative_to(folder).as_posix())


# --- build ---------------------------------------------------------------------------------------------------

def _content_hash(path: Path) -> str:
    if not path.exists():
        return "-"
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "blake2b").hexdigest()


def _fits(path: Path) -> bool:
    """The file exists and is small enough to serve (an older build may have left a larger one)."""
    return path.is_file() and path.stat().st_size <= MAX_MEDIA_BYTES


class _Media:
    """The media root: claims every path written or kept (so stale files can be pruned afterwards) and keeps
    each derivative's source fingerprint in a sidecar, so unchanged derivatives are not regenerated."""

    def __init__(self, root: Path, salt: str, force: bool = False):
        self.root = Path(root)
        self.salt = salt
        self.force = force
        self.written: set[Path] = set()
        try:
            self.old_state = json.loads((self.root / STATE_FILE).read_text())
        except (OSError, ValueError):
            self.old_state = {}
        self.new_state: dict[str, str] = {}
        self._hashes: dict[Path, str] = {}  # each source is hashed at most once per build

    def path(self, rel: str) -> Path:
        path = self.root / rel
        self.written.add(path)
        return path

    def fingerprint(self, rel: str, sources, params: str = "") -> str:
        """A salted hash of the sources and parameters of `rel` (salted, so the sidecar links nothing)."""
        parts = []
        for source in map(Path, sources):
            if source not in self._hashes:
                self._hashes[source] = _content_hash(source)
            parts.append(f"{source}:{self._hashes[source]}")
        text = "\0".join([self.salt, rel, params, *parts])
        return hashlib.sha256(text.encode()).hexdigest()

    def fresh(self, rel: str, *sources: Path, params: str = "") -> bool:
        """Claim `rel`; True if it exists, fits the size cap and was made from these exact sources and parameters."""
        path = self.path(rel)
        fp = self.fingerprint(rel, sources, params)
        self.new_state[rel] = fp
        return not self.force and _fits(path) and self.old_state.get(rel) == fp

    def save_state(self) -> None:
        _write_text(self.root / STATE_FILE, json.dumps(self.new_state, indent=0, sort_keys=True) + "\n")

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
        if media.fresh(rel, light, params=f"{DISPLAY_LONG_EDGE}:{RAW_QUALITY}"):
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
    files = sample_evenly(_intermediates(folder))
    # The set is fingerprinted as a whole (every sampled file), with the number of images it produced.
    key = f"{base}/i/"
    fp = media.fingerprint(key, files, f"{INTERMEDIATE_LONG_EDGE}:{INTERMEDIATE_QUALITY}")
    recorded, _, count = media.old_state.get(key, "").partition(":")
    kept = [f"{base}/i/{n}.webp" for n in range(int(count))] if count.isdigit() else []
    if not media.force and recorded == fp and all(_fits(media.root / rel) for rel in kept):
        media.new_state[key] = f"{fp}:{len(kept)}"
        for rel in kept:
            media.path(rel)
        return kept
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
    media.new_state[key] = f"{fp}:{len(out)}"
    return out


def _size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


class _UnreadableFinal(Exception):
    pass


def _read_notes(path: Path, scrubber: Scrubber) -> str:
    if not path.is_file():
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(MAX_NOTES_CHARS + NOTES_READ_MARGIN)
    if len(text) > MAX_NOTES_CHARS:
        # Literal secrets are replaced on more than is kept, so one that straddles the cut goes whole; the
        # cut drops the line or token at the limit, and the pattern scrub then sees no partial secret.
        text = cut_safely(scrubber.exact_pass(clean(text)), MAX_NOTES_CHARS, "\n\n*[notes truncated]*")
    return scrubber.string(text)


def _publish_run(agent_eval: Path, model: str, target: str, info: dict | None, geometry: _Geometry | None,
                 packed: Path, media: _Media, salt: str, vote_index: dict, scrubber: Scrubber) -> dict:
    run_dir = agent_eval / model / target
    claimed, state = set(media.written), dict(media.new_state)
    try:
        return _publish_run_media(agent_eval, model, target, info, geometry, packed, media, salt, vote_index,
                                  scrubber)
    except _UnreadableFinal as e:
        # The agent's final.png passed the runner's checks but cannot be decoded: publish it as unusable.
        media.written, media.new_state = claimed, state  # files written for it are pruned at the end
        vote_index.pop(vote_id(model, target, salt), None)
        _log(f"{model}/{target}: final.png unreadable ({e}); published as bad_format")
        return {"model": model, "target": target, "status": "bad_format", "display": "", "raw": "",
                "intermediates": _write_intermediates(run_dir / "intermediates", f"runs/{model}/{target}", media),
                "notes": _read_notes(run_dir / "notes.md", scrubber), "width": 0, "height": 0,
                "reasons": [], "decisionReason": None}


def _publish_run_media(agent_eval: Path, model: str, target: str, info: dict | None, geometry: _Geometry | None,
                       packed: Path, media: _Media, salt: str, vote_index: dict, scrubber: Scrubber) -> dict:
    run_dir = agent_eval / model / target
    final = run_dir / "final.png"
    honesty_path = run_dir / "honesty.json"
    honesty = _read_json(honesty_path)
    status, reasons, decision_reason = run_status(info, final, honesty)
    base = f"runs/{model}/{target}"
    run = {
        "model": model, "target": target, "status": status, "display": "", "raw": "",
        "intermediates": _write_intermediates(run_dir / "intermediates", base, media),
        "notes": _read_notes(run_dir / "notes.md", scrubber),
        "width": 0, "height": 0, "reasons": reasons, "decisionReason": decision_reason,
    }
    if status in HONESTY_STATUSES:
        rgb = None

        def image() -> np.ndarray:  # the full-size final, decoded once and only if some derivative needs it
            nonlocal rgb
            if rgb is None:
                try:
                    rgb = load_rgb(final)
                except Exception as e:
                    raise _UnreadableFinal(f"{type(e).__name__}: {e}") from e
            return rgb

        run["display"] = f"{base}/final.webp"
        if not media.fresh(run["display"], final, params=f"{DISPLAY_LONG_EDGE}:{DISPLAY_QUALITY}"):
            write_derivative(image(), media.path(run["display"]), DISPLAY_LONG_EDGE, DISPLAY_QUALITY)
        run["width"], run["height"] = _size(media.root / run["display"])
        if geometry is not None:
            run["raw"] = f"{base}/raw.webp"
            if not media.fresh(run["raw"], final, honesty_path, geometry.light,
                               params=f"{DISPLAY_LONG_EDGE}:{RAW_QUALITY}"):
                try:
                    out_shape = image().shape[:2] if rgb is not None else _size(final)[::-1]
                except OSError as e:
                    raise _UnreadableFinal(f"{type(e).__name__}: {e}") from e
                frame = geometry.stretched()
                raw_preview(packed, target, _match(honesty, frame.shape, base), out_shape, media.path(run["raw"]),
                            stretched=frame)
        if status == "pass":
            vid = vote_id(model, target, salt)
            if not media.fresh(f"v/{vid}.webp", final, params=f"{VOTE_LONG_EDGE}:{VOTE_QUALITY}"):
                write_derivative(image(), media.path(f"v/{vid}.webp"), VOTE_LONG_EDGE, VOTE_QUALITY)
            if not media.fresh(f"z/{vid}.webp", final, params=f"full:{ZOOM_QUALITY}"):
                write_derivative(image(), media.path(f"z/{vid}.webp"), None, ZOOM_QUALITY)
            w, h = _size(media.root / f"v/{vid}.webp")
            vote_index[vid] = {"model": model, "target": target, "w": w, "h": h}
            # Re-encoded at its own size and quality, so its bytes (and ETag) never match the public display file.
            run["hero"] = f"h/{hero_id(model, target, salt)}.webp"
            if not media.fresh(run["hero"], final, params=f"{HERO_LONG_EDGE}:{HERO_QUALITY}"):
                write_derivative(image(), media.path(run["hero"]), HERO_LONG_EDGE, HERO_QUALITY)
        rgb = None
    _log(f"{model}/{target}: {status}{' (' + ', '.join(reasons) + ')' if reasons else ''}")
    return run


def _write_text(path: Path, text: str) -> None:
    """Atomic write: a temp file in the same folder, then `os.replace`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(clean(text).encode("utf-8"))  # lone surrogates cannot be written as UTF-8
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json(path: Path, value, scrubber: Scrubber | None = None) -> None:
    _write_text(path, _serialised(value, scrubber))


def _serialised(value, scrubber: Scrubber | None = None) -> str:
    text = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    return scrubber.serialised(text) if scrubber else text


def _write_transcript(path: Path, steps: list[dict], scrubber: Scrubber) -> None:
    """Write a reduced transcript of at most MAX_MEDIA_BYTES, dropping its last steps (with a note) to fit."""
    text = _serialised(steps, scrubber)
    total = len(steps)
    while len(clean(text).encode("utf-8")) > MAX_MEDIA_BYTES and steps:
        size = len(clean(text).encode("utf-8"))
        steps = steps[:min(len(steps) - 1, int(len(steps) * MAX_MEDIA_BYTES / size * 0.95))]
        note = {"role": "other", "text": f"[transcript truncated: {total - len(steps)} more steps not shown]",
                "tools": []}
        text = _serialised([*steps, note], scrubber)
    if len(steps) < total:
        _log(f"{path.parent.name}: transcript cut to {len(steps)} of {total} steps to stay under "
             f"{MAX_MEDIA_BYTES} bytes")
    _write_text(path, text)


def build(agent_eval: Path, packed: Path, out_data: Path, out_media: Path, salt: str,
          targets_toml: Path = Path("data/targets.toml"), force: bool = False,
          redact_file: Path | None = None) -> None:
    """Write `out_data/manifest.json` (public), `out_data/vote-index.json` (server only) and the media files.

    `redact_file` lists literal secrets (one per line) to remove from every published string, on top of
    WINDSURF_API_KEY / DEVIN_API_KEY from the environment and the structural scrubber.
    """
    check_salt(salt)
    check_media_root(out_media)
    exact = load_exact_secrets(redact_file)
    scrubber = Scrubber(exact, cap=TEXT_CAP)  # transcripts: every string capped
    notes_scrubber = Scrubber(exact)  # notes are shown whole
    agent_eval, packed, out_data = Path(agent_eval), Path(packed), Path(out_data)
    targets, _ = load_targets(Path(targets_toml))
    models = _models(agent_eval)
    instruction = render_instruction((agent_eval / "instruction.md").read_text(), targets)

    media = _Media(out_media, salt, force=force)
    vote_index: dict = {}
    runs, target_entries, dark_cache = [], [], {}
    for target in targets:
        previews, geometry = _target_previews(packed, target.slug, media, dark_cache)
        target_entries.append({"slug": target.slug, "name": target.name, "description": target.blurb,
                               "rawPreviews": previews})
        for slug, _, run_json in models:
            info = (run_json.get("targets") or {}).get(target.slug)
            runs.append(_publish_run(agent_eval, slug, target.slug, info, geometry, packed, media, salt, vote_index,
                                     notes_scrubber))
        del geometry

    transcripts = {}
    for slug, _, _ in models:
        source = agent_eval / slug / "log" / "transcript.json"
        if not source.is_file():
            _log(f"{slug}: no log/transcript.json; transcript not published")
            continue
        try:
            atif = json.loads(source.read_text(encoding="utf-8", errors="replace"))
        except (ValueError, RecursionError) as e:
            _log(f"{slug}: log/transcript.json is not valid JSON ({type(e).__name__}); transcript not published")
            continue
        transcripts[slug] = f"runs/{slug}/transcript.json"
        _write_transcript(media.path(transcripts[slug]), reduce_transcript(atif, scrubber), scrubber)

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
    _write_json(out_data / "manifest.json", manifest, scrubber)
    _write_json(out_data / "vote-index.json", vote_index)
    media.save_state()
    removed = media.prune()
    _log(f"wrote {len(runs)} runs, {len(vote_index)} vote images; pruned {removed} stale media files")
