"""Copy a finished run's deliverables and logs into agent_eval/<model>/ and write run.json."""
import json
import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any

from astrobench.runner import outputs
from astrobench.runner.harness import harness_for
from astrobench.runner.loop import RunResult
from astrobench.runner.models import CONTAINER_WORKSPACE, EXPORT_PATH, ModelSpec
from astrobench.runner.outputs import check_outputs, deliverable_path, exact_child
from astrobench.runner.usage import Usage, estimate_cost

# Devin prints "Logged in as <email>" / "Organization: <org>" on startup; never publish account details.
# The same scrubbing applies to every harness's transcript and stdout log.
# Starts only at the start of a run of local-part characters (as publish/scrub.py's _EMAIL), so a long run
# with no `@` is scanned once, not once per position; the leftmost match is the same.
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+(?:@|%40)"
                      r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}", re.IGNORECASE)
REDACTED = "<redacted-email>"
REDACTED_SECRET = "<redacted-secret>"
_ACCOUNT_LINE = re.compile(r"Logged in as|Organization:")
_ORG_VALUE = re.compile(r"(Organization:[ \t]*)[^\"\\\r\n]+")
_WINDSURF_KEY = re.compile(r"(windsurf_api_key[\\\"']*\s*[:=]\s*[\\\"']*)[^\s\\\"']+", re.IGNORECASE)
_KEYED_TOKEN = re.compile(r"((?:api[_-]?key|key|token)[\\\"']*\s*[:=]\s*[\\\"']*)[A-Za-z0-9_\-]{24,}",
                          re.IGNORECASE)
_PREFIXED_TOKEN = re.compile(r"\b(?:sk|ws)-[A-Za-z0-9_\-]{24,}")
# Google OAuth credentials (the agy login): ya29. access tokens, 1// refresh tokens, GOCSPX- client secrets,
# JWTs (id tokens; header.payload.signature, base64url, starting `eyJ`), and keyed *_token values.
# Every alternative starts only at the start of a token run (a lookbehind excluding the token's own
# characters), so each run is scanned once: linear time even on input like "-eyJ" * k.
_GOOGLE_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_.\-])ya29\.[A-Za-z0-9_.\-]{8,}"
    r"|(?<![\w/\-])1//[A-Za-z0-9_\-]{20,}"
    r"|(?<![A-Za-z0-9_\-])GOCSPX-[A-Za-z0-9_\-]+"
    r"|(?<![A-Za-z0-9_\-])eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"
)
_KEYED_OAUTH = re.compile(r"((?:access|refresh|id)_token[\\\"']*\s*[:=]\s*[\\\"']*)[^\s\"'\\,}]{16,}",
                          re.IGNORECASE)

INTERMEDIATE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_INTERMEDIATE_BYTES = 25 * 1024 * 1024
MAX_INTERMEDIATE_FILES = 200  # per target
MAX_SKIPPED_RECORDED = 1000  # per target, to keep run.json small

_DATASET_RE = re.compile(r"Hugging Face: `([^`]+)`.*?revision `([^`]+)`", re.DOTALL)

# Where the export lands on the host side of the workspace bind mount.
TRANSCRIPT_REL = Path(EXPORT_PATH).relative_to(CONTAINER_WORKSPACE)


def scrub_emails(text: str) -> str:
    return EMAIL_RE.sub(REDACTED, text)


def scrub_secrets(text: str) -> str:
    """Redact the Devin API key, Google OAuth tokens (agy) and long sk-/ws-style tokens after api_key/key/token."""
    text = _GOOGLE_TOKEN.sub(REDACTED_SECRET, text)  # before _KEYED_TOKEN, which would stop at a JWT's first dot
    text = _KEYED_OAUTH.sub(lambda m: m.group(1) + REDACTED_SECRET, text)
    text = _WINDSURF_KEY.sub(lambda m: m.group(1) + REDACTED_SECRET, text)
    text = _KEYED_TOKEN.sub(lambda m: m.group(1) + REDACTED_SECRET, text)
    return _PREFIXED_TOKEN.sub(REDACTED_SECRET, text)


def scrub_text(text: str) -> str:
    """Scrub emails, secrets and the organisation name; safe inside JSON strings."""
    return scrub_secrets(scrub_emails(_ORG_VALUE.sub(lambda m: m.group(1) + "<redacted>", text)))


def scrub_log(text: str) -> str:
    """For plain-text logs: drop account lines entirely, then scrub the rest."""
    kept = [line for line in text.splitlines(keepends=True) if not _ACCOUNT_LINE.search(line)]
    return scrub_text("".join(kept))


def parse_dataset(data_md: str) -> dict | None:
    """`{repo, revision}` from the rendered data.md line 'Hugging Face: `<repo>` (dataset), revision `<rev>`'."""
    m = _DATASET_RE.search(data_md)
    return {"repo": m.group(1), "revision": m.group(2)} if m else None


def _real_dir(path: Path | None) -> bool:
    try:
        return path is not None and stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _copy_intermediates(src: Path, dst: Path) -> list[dict]:
    """Copy image files only (no symlinks, size and count capped). Returns what was skipped."""
    skipped: list[dict] = []
    copied = 0

    def walk(d: Path, rel: str) -> None:
        nonlocal copied
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            name = f"{rel}{e.name}"
            if e.is_symlink():
                skipped.append({"name": name, "size": None, "reason": "symlink"})
            elif e.is_dir(follow_symlinks=False):
                walk(Path(e.path), f"{name}/")
            elif not e.is_file(follow_symlinks=False):
                skipped.append({"name": name, "size": None, "reason": "not a regular file"})
            else:
                size = e.stat(follow_symlinks=False).st_size
                suffix = Path(e.name).suffix.lower()
                if suffix not in INTERMEDIATE_SUFFIXES:
                    reason = f"not an image ({suffix or 'no extension'})"
                elif size > MAX_INTERMEDIATE_BYTES:
                    reason = f"too large (> {MAX_INTERMEDIATE_BYTES // 2**20} MB)"
                elif copied >= MAX_INTERMEDIATE_FILES:
                    reason = f"file limit reached ({MAX_INTERMEDIATE_FILES} per target)"
                else:
                    (dst / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(e.path, dst / name, follow_symlinks=False)
                    copied += 1
                    continue
                skipped.append({"name": name, "size": size, "reason": reason})

    walk(src, "")
    return skipped


def _copy_deliverables(workspace: Path, dest: Path, slug: str) -> list[dict]:
    """Copy final.png (only if a regular file within the size cap), notes.md and intermediates/.

    Mirrors outputs.check_target, so a target reported ok always has its final.png copied.
    """
    final, _ = deliverable_path(workspace, slug, "final.png")
    if final is not None and final.lstat().st_size <= outputs.MAX_FINAL_PNG_BYTES:
        (dest / slug).mkdir(parents=True, exist_ok=True)
        shutil.copy2(final, dest / slug / "final.png", follow_symlinks=False)
    notes, _ = deliverable_path(workspace, slug, "notes.md")
    if notes is not None:
        (dest / slug).mkdir(parents=True, exist_ok=True)
        shutil.copy2(notes, dest / slug / "notes.md", follow_symlinks=False)
    out = exact_child(Path(workspace), "output")
    target = exact_child(out, slug) if _real_dir(out) else None
    inter = exact_child(target, "intermediates") if _real_dir(target) else None
    return _copy_intermediates(inter, dest / slug / "intermediates") if _real_dir(inter) else []


def _target_entry(o, skipped: list[dict]) -> dict:
    entry = {"status": o.status, "detail": o.detail, "skipped_intermediates": skipped[:MAX_SKIPPED_RECORDED]}
    if len(skipped) > MAX_SKIPPED_RECORDED:
        entry["skipped_intermediates_total"] = len(skipped)
    return entry


def _stdout_log(result: RunResult) -> str:
    parts = []
    for i, a in enumerate(result.attempts, 1):
        parts.append(
            f"=== attempt {i}: {a.action} | exit {a.exit_code} | {a.kind} | {a.elapsed_s:.1f}s"
            f"{' | TIMED OUT' if a.timed_out else ''} ===\n"
            f"$ {' '.join(a.cmd)}\n--- stdout ---\n{a.stdout}\n--- stderr ---\n{a.stderr}\n"
        )
    return "\n".join(parts)


def collect(workspace: Path, dest_root: Path, model: ModelSpec, result: RunResult, usage: Usage,
            meta: dict[str, Any], overwrite: bool = False, log_text: str | None = None) -> Path:
    """Copy deliverables and logs into dest_root/<model.slug>/ and write run.json.

    Target statuses are re-checked from the workspace now, so run.json always matches what was copied.
    `log_text` replaces the stdout log built from result.attempts (used when re-collecting).
    """
    workspace = Path(workspace)
    dest = Path(dest_root) / model.slug
    if dest.exists():
        if not overwrite:
            raise FileExistsError(f"{dest} already exists; pass overwrite=True to replace it")
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    target_outputs = check_outputs(workspace, list(result.outputs))
    skipped = {slug: _copy_deliverables(workspace, dest, slug) for slug in target_outputs}

    h = harness_for(model)
    log = dest / "log"
    log.mkdir()
    transcript = h.transcript_path(workspace)  # Devin: workspace export; agy: runner-owned conversion
    if transcript.is_file() and not transcript.is_symlink():
        (log / "transcript.json").write_text(scrub_text(transcript.read_text(errors="replace")))
    (log / "stdout.txt").write_text(scrub_log(_stdout_log(result) if log_text is None else log_text))

    is_devin = h.name == "devin"
    cli_version = meta.get("cli_version", meta.get("devin_version"))
    run = {"model_slug": model.slug}
    if is_devin:
        run["devin_model"] = model.devin_model
    run.update({
        "cli_model": model.cli_model,
        "extra_args": list(model.extra_args),
        "harness": h.run_harness,
    })
    if is_devin:
        run["devin_version"] = cli_version
    run.update({
        "cli_version": cli_version,
        "image": meta.get("image"),
        "started_at": meta.get("started_at"),
        "ended_at": meta.get("ended_at"),
        "exit_status": result.exit_status,
        "active_s": result.active_s,
        "pauses": result.pauses,
        "nudges": result.nudges,
        "infra_retries": meta.get("infra_retries", 0),
        "usage": {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cached_tokens": usage.cached_tokens,
            "credits": usage.credits,
        },
        "prices_per_mtok": {
            "input": model.price_in_per_mtok,
            "cached_input": model.price_cached_per_mtok,
            "output": model.price_out_per_mtok,
        },
        "est_cost_usd": estimate_cost(usage, model),
        "targets": {s: _target_entry(o, skipped[s]) for s, o in target_outputs.items()},
        "dataset": meta.get("dataset"),
        "attempts": [
            {"action": a.action, "exit_code": a.exit_code, "kind": a.kind,
             "elapsed_s": a.elapsed_s, "timed_out": a.timed_out}
            for a in result.attempts
        ],
    })
    for k, v in meta.items():  # extra context (workspace name, cap, ...) without clobbering the above
        if not is_devin and k in ("devin_model", "devin_version"):
            continue  # Devin-only keys never describe another harness's run
        run.setdefault(k, v)
    (dest / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    return dest
