"""Devin CLI harness: command builders (flags confirmed in the Task 1 spike), classifier and prompt check.

The model registry lives in astrobench.runner.models; it is re-exported here for existing callers.
"""
import json
from pathlib import Path

from astrobench.runner.models import (  # noqa: F401  (re-exported)
    CONTAINER_WORKSPACE,
    EXPORT_PATH,
    MODEL_SLUG_RE,
    RESERVED_SLUGS,
    ModelSpec,
    load_models,
    validate_model_slug,
)
from astrobench.runner.turns import CONTAINER_GONE, RATE_LIMIT, ExecResult, Kind

NAME = "devin"
RUN_HARNESS = "devin-cli"  # run.json "harness"
PROCESS_NAME = "devin"  # pkill -f target inside the container on timeout
VERSION_CMD = ("devin", "--version")
DEFAULT_IMAGE = "astrobench-devin:latest"
CREDS_VOLUME = "astrobench-devin-creds"
CREDS_MOUNT = "/home/agent/.devin-auth"  # entrypoint.sh copies credentials.toml from here

_AUTH_SIGNATURE = "Login canceled"  # spike: exit 1 + "Error: Login canceled" (stdin closed)


def _base(model: ModelSpec) -> list[str]:
    return [
        "devin", "--model", model.devin_model, *model.extra_args,
        "--permission-mode", "dangerous",
        "--respect-workspace-trust", "false",
        "--process-model", "in-process",
        "--export", EXPORT_PATH,
    ]


def initial_cmd(model: ModelSpec) -> list[str]:
    return [*_base(model), "--prompt-file", "instruction.md", "-p"]


def resume_cmd(model: ModelSpec, nudge: str) -> list[str]:
    """Continue the most recent session in /workspace (`-c`) with one more non-interactive turn."""
    return [*_base(model), "-c", "-p", nudge]


def classify(r: ExecResult) -> Kind:
    if r.exit_code == 0:
        return "ok"
    if not r.container_alive or CONTAINER_GONE.search(r.stderr):
        return "container_gone"
    text = f"{r.stdout}\n{r.stderr}"
    if r.exit_code == 1 and _AUTH_SIGNATURE in text:
        return "auth_error"
    # Devin's own error output: stderr, and stdout lines starting with "Error:".
    error_lines = [line for line in r.stdout.splitlines() if line.startswith("Error:")]
    if RATE_LIMIT.search("\n".join([r.stderr, *error_lines])):
        return "rate_limited"
    return "crashed"


def prompt_delivered(workspace: Path) -> bool:
    """True once Devin's exported session holds the task prompt (a "user" step).

    A turn can be rate-limited before the model ever sees the task; resuming that session with `-c`
    would send only a nudge, so the loop resends the full instruction until this is true.
    """
    path = workspace / Path(EXPORT_PATH).relative_to(CONTAINER_WORKSPACE)
    try:
        steps = json.loads(path.read_text(encoding="utf-8")).get("steps") or []
    except (OSError, ValueError, AttributeError):
        return False
    return any(isinstance(s, dict) and s.get("source") == "user" for s in steps)
