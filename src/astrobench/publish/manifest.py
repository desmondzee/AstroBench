"""Turn `agent_eval/` results into the site's public manifest, its private vote index and the media files.

Layout under the media root (served from MEDIA_BASE_URL):
    v/<vote id>.webp, z/<vote id>.webp      vote (2560 px) and zoom (full size) images, pass runs only
    h/<hero id>.webp                        model-neutral copy of a pass run's display image
    runs/<model>/<target>/final.webp        display image (1600 px)
    runs/<model>/<target>/raw.webp          raw frame stretched and warped into the output's geometry
    runs/<model>/<target>/i/<n>.webp        up to 40 intermediates (1280 px)
    runs/<model>/transcript.json            reduced, scrubbed transcript
    targets/<slug>/raw-<filter>.webp        one stretched raw light per filter
"""
import json
import shutil
import sys
import tomllib
from pathlib import Path

import numpy as np

from astrobench.honesty.images import load_rgb
from astrobench.honesty.refstack import filter_dirs, first_light, prepare_frame
from astrobench.honesty.stars import Match
from astrobench.publish.derive import (
    DISPLAY_LONG_EDGE,
    DISPLAY_QUALITY,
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
    vote_id,
    write_derivative,
)
from astrobench.runner.collect import INTERMEDIATE_SUFFIXES, scrub_text
from astrobench.runner.workspace import render_instruction
from astrobench.targets import load_targets

TEXT_CAP = 2000
HONESTY_STATUSES = ("pass", "review", "fail")
MANAGED_DIRS = ("v", "z", "h", "runs", "targets")  # pruned of files this build did not write


def _log(msg: str) -> None:
    print(f"[publish] {msg}", file=sys.stderr, flush=True)


# --- transcripts ---------------------------------------------------------------------------------------------

def _cap(text: str) -> str:
    return text if len(text) <= TEXT_CAP else text[:TEXT_CAP - 1] + "…"


def _clean(value):
    """Scrub and cap every string in a JSON value."""
    if isinstance(value, str):
        return _cap(scrub_text(value))
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    return value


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
    Tool results become their own `tool` step after the call that produced them.
    """
    steps = []
    for step in atif.get("steps", []):
        role = step.get("source", "unknown")
        if role == "system":
            continue
        tools = [{"name": str(call.get("function_name", "tool")), "args": _clean(call.get("arguments"))}
                 for call in step.get("tool_calls") or []]
        steps.append({"role": role, "text": _clean(_content_text(step.get("message"))), "tools": tools})
        results = (step.get("observation") or {}).get("results") or []
        output = "\n\n".join(t for t in (_content_text(r.get("content")) for r in results) if t)
        if output:
            steps.append({"role": "tool", "text": _clean(output), "tools": []})
    return steps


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


def _intermediates(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    files = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()
             and p.suffix.lower() in INTERMEDIATE_SUFFIXES]
    return sorted(files, key=lambda p: p.relative_to(folder).as_posix())


# --- build ---------------------------------------------------------------------------------------------------

class _Media:
    """The media root; remembers every path written so stale files can be pruned afterwards."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.written: set[Path] = set()

    def path(self, rel: str) -> Path:
        path = self.root / rel
        self.written.add(path)
        return path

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


def _target_previews(packed: Path, slug: str, media: _Media, dark_cache: dict) -> tuple[list[str], np.ndarray | None]:
    """Write one stretched raw light per filter; return their paths and the stretched geometry frame."""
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
        stretched = autostretch(prepare_frame(light, packed, dark_cache))
        if geometry is None:  # the first filter's first light fixes the reference geometry
            geometry = stretched
        rel = f"targets/{slug}/raw-{filt.name}.webp"
        write_derivative(stretched, media.path(rel), DISPLAY_LONG_EDGE, RAW_QUALITY)
        paths.append(rel)
    return paths, geometry


def _match(honesty: dict | None, geometry: np.ndarray, where: str) -> Match | None:
    if not honesty or not honesty.get("match"):
        return None
    ref_shape = honesty.get("ref_shape")
    if ref_shape and tuple(ref_shape) != geometry.shape:
        _log(f"{where}: honesty reference shape {tuple(ref_shape)} differs from the packed frame "
             f"{geometry.shape}; raw preview left unwarped")
        return None
    return Match.from_json(honesty["match"])


def _write_intermediates(folder: Path, base: str, media: _Media) -> list[str]:
    out = []
    for path in sample_evenly(_intermediates(folder)):
        rel = f"{base}/i/{len(out)}.webp"
        try:
            write_derivative(load_rgb(path), media.path(rel), INTERMEDIATE_LONG_EDGE, INTERMEDIATE_QUALITY)
        except Exception as e:
            media.written.discard(media.root / rel)
            _log(f"{base}: skipping unreadable intermediate {path.name} ({type(e).__name__}: {e})")
            continue
        out.append(rel)
    return out


def _publish_run(agent_eval: Path, model: str, target: str, info: dict | None, geometry: np.ndarray | None,
                 packed: Path, media: _Media, salt: str, vote_index: dict) -> dict:
    run_dir = agent_eval / model / target
    final = run_dir / "final.png"
    honesty = _read_json(run_dir / "honesty.json")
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
        rgb = load_rgb(final)
        run["display"] = f"{base}/final.webp"
        run["width"], run["height"] = write_derivative(rgb, media.path(run["display"]), DISPLAY_LONG_EDGE,
                                                       DISPLAY_QUALITY)
        if geometry is not None:
            run["raw"] = f"{base}/raw.webp"
            raw_preview(packed, target, _match(honesty, geometry, base), rgb.shape[:2], media.path(run["raw"]),
                        stretched=geometry)
        if status == "pass":
            vid = vote_id(model, target, salt)
            w, h = write_derivative(rgb, media.path(f"v/{vid}.webp"), VOTE_LONG_EDGE, VOTE_QUALITY)
            write_derivative(rgb, media.path(f"z/{vid}.webp"), None, ZOOM_QUALITY)
            vote_index[vid] = {"model": model, "target": target, "w": w, "h": h}
            run["hero"] = f"h/{hero_id(model, target, salt)}.webp"
            hero = media.path(run["hero"])
            hero.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(media.root / run["display"], hero)
        del rgb
    _log(f"{model}/{target}: {status}{' (' + ', '.join(reasons) + ')' if reasons else ''}")
    return run


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    tmp.replace(path)


def build(agent_eval: Path, packed: Path, out_data: Path, out_media: Path, salt: str,
          targets_toml: Path = Path("data/targets.toml")) -> None:
    """Write `out_data/manifest.json` (public), `out_data/vote-index.json` (server only) and the media files."""
    if not salt or not salt.strip():
        raise ValueError("a non-empty vote id salt is required")
    agent_eval, packed, out_data = Path(agent_eval), Path(packed), Path(out_data)
    targets, _ = load_targets(Path(targets_toml))
    models = _models(agent_eval)
    instruction = render_instruction((agent_eval / "instruction.md").read_text(), targets)

    media = _Media(out_media)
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
        _write_json(media.path(transcripts[slug]), reduce_transcript(_read_json(source)))

    manifest = {
        "targets": target_entries,
        "models": [{
            "slug": slug,
            "label": entry["label"],
            "lab": entry["lab"],
            "estCostUsd": run_json.get("est_cost_usd"),
            "activeS": float(run_json.get("active_s") or 0.0),
            "exitStatus": run_json.get("exit_status"),
        } for slug, entry, run_json in models],
        "runs": runs,
        "instructionMd": instruction,
        "transcripts": transcripts,
    }
    _write_json(out_data / "manifest.json", manifest)
    _write_json(out_data / "vote-index.json", vote_index)
    removed = media.prune()
    _log(f"wrote {len(runs)} runs, {len(vote_index)} vote images; pruned {removed} stale media files")
