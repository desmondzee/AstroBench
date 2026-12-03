"""Copy a finished run's deliverables and logs into agent_eval/<model>/ and write run.json."""
import json
import re
import shutil
from pathlib import Path
from typing import Any

from astrobench.runner.devin import EXPORT_PATH, CONTAINER_WORKSPACE, ModelSpec
from astrobench.runner.loop import RunResult
from astrobench.runner.outputs import exact_child
from astrobench.runner.usage import Usage, estimate_cost

# Devin prints "Logged in as <email>" on startup; never publish account emails.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
REDACTED = "<redacted-email>"

_DATASET_RE = re.compile(r"Hugging Face: `([^`]+)`.*?revision `([^`]+)`", re.DOTALL)

# Where the export lands on the host side of the workspace bind mount.
TRANSCRIPT_REL = Path(EXPORT_PATH).relative_to(CONTAINER_WORKSPACE)


def scrub_emails(text: str) -> str:
    return EMAIL_RE.sub(REDACTED, text)


def parse_dataset(data_md: str) -> dict | None:
    """`{repo, revision}` from the rendered data.md line 'Hugging Face: `<repo>` (dataset), revision `<rev>`'."""
    m = _DATASET_RE.search(data_md)
    return {"repo": m.group(1), "revision": m.group(2)} if m else None


def _copy_tree_no_symlinks(src: Path, dst: Path) -> None:
    """Copy regular files only. Agent-made symlinks are skipped: on the host they could point anywhere."""
    dst.mkdir(parents=True, exist_ok=True)
    for entry in src.iterdir():
        if entry.is_symlink():
            continue
        if entry.is_dir():
            _copy_tree_no_symlinks(entry, dst / entry.name)
        elif entry.is_file():
            shutil.copy2(entry, dst / entry.name)


def _copy_deliverables(workspace: Path, dest: Path, slug: str) -> None:
    out = exact_child(workspace, "output")
    src = exact_child(out, slug) if out else None
    if src is None or src.is_symlink() or not src.is_dir():
        return
    for name in ("final.png", "notes.md"):
        f = exact_child(src, name)
        if f is not None and not f.is_symlink() and f.is_file():
            (dest / slug).mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest / slug / name)
    inter = exact_child(src, "intermediates")
    if inter is not None and not inter.is_symlink() and inter.is_dir():
        _copy_tree_no_symlinks(inter, dest / slug / "intermediates")


def _stdout_log(result: RunResult) -> str:
    parts = []
    for i, a in enumerate(result.attempts, 1):
        parts.append(
            f"=== attempt {i}: {a.action} | exit {a.exit_code} | {a.kind} | {a.elapsed_s:.1f}s"
            f"{' | TIMED OUT' if a.timed_out else ''} ===\n"
            f"$ {' '.join(a.cmd)}\n--- stdout ---\n{a.stdout}\n--- stderr ---\n{a.stderr}\n"
        )
    return scrub_emails("\n".join(parts))


def collect(workspace: Path, dest_root: Path, model: ModelSpec, result: RunResult, usage: Usage,
            meta: dict[str, Any], overwrite: bool = False) -> Path:
    workspace = Path(workspace)
    dest = Path(dest_root) / model.slug
    if dest.exists():
        if not overwrite:
            raise FileExistsError(f"{dest} already exists; pass overwrite=True to replace it")
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    for slug in result.outputs:
        _copy_deliverables(workspace, dest, slug)

    log = dest / "log"
    log.mkdir()
    transcript = workspace / TRANSCRIPT_REL
    if transcript.is_file() and not transcript.is_symlink():
        (log / "transcript.json").write_text(scrub_emails(transcript.read_text(errors="replace")))
    (log / "stdout.txt").write_text(_stdout_log(result))

    run = {
        "model_slug": model.slug,
        "devin_model": model.devin_model,
        "extra_args": list(model.extra_args),
        "harness": "devin-cli",
        "devin_version": meta.get("devin_version"),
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
        "targets": {s: {"status": o.status, "detail": o.detail} for s, o in result.outputs.items()},
        "dataset": meta.get("dataset"),
        "attempts": [
            {"action": a.action, "exit_code": a.exit_code, "kind": a.kind,
             "elapsed_s": a.elapsed_s, "timed_out": a.timed_out}
            for a in result.attempts
        ],
    }
    for k, v in meta.items():  # extra context (workspace name, cap, ...) without clobbering the above
        run.setdefault(k, v)
    (dest / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    return dest
