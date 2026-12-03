"""Drive one Devin session: initial turn, then resume with fixed nudges until every deliverable is a
valid 16-bit RGB PNG (missing and bad-format targets are both nudged).

Active time is the sum of the Devin turns' wall time; rate-limit pauses are not counted.
"""
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal, Protocol

from astrobench.runner.devin import EXPORT_PATH, ModelSpec, initial_cmd, resume_cmd
from astrobench.runner.outputs import TargetOutput, check_outputs, nudge_text

Kind = Literal["ok", "rate_limited", "auth_error", "container_gone", "crashed"]
ExitStatus = Literal["complete", "incomplete", "safety_cap", "infra_error", "rate_limit_exhausted", "recollected"]

# Used only to resume after a rate-limit pause when no deliverable is missing.
CONTINUE_TEXT = "Continue where you left off."

_AUTH_SIGNATURE = "Login canceled"  # spike: exit 1 + "Error: Login canceled" (stdin closed)
# Matched only against Devin's own error output (stderr, and stdout lines starting with "Error:"), so an
# agent that merely talks about quotas or photo credits is not mistaken for a rate limit.
_RATE_LIMIT = re.compile(r"rate.?limit|quota|usage limit|insufficient credits|out of credits", re.IGNORECASE)
# `docker exec` against a removed or stopped container.
_CONTAINER_GONE = re.compile(r"No such container|container \S+ is not running", re.IGNORECASE)


def prompt_delivered(workspace: Path) -> bool:
    """True once Devin's exported session holds the task prompt (a "user" step).

    A turn can be rate-limited before the model ever sees the task; resuming that session with `-c`
    would send only a nudge, so the loop resends the full instruction until this is true.
    """
    path = workspace / Path(EXPORT_PATH).relative_to("/workspace")
    try:
        steps = json.loads(path.read_text(encoding="utf-8")).get("steps") or []
    except (OSError, ValueError, AttributeError):
        return False
    return any(isinstance(s, dict) and s.get("source") == "user" for s in steps)


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    elapsed_s: float
    timed_out: bool = False
    container_alive: bool = True  # False if the executor found the container gone after the turn


class Executor(Protocol):
    def run(self, inner_cmd: list[str], timeout_s: float) -> ExecResult: ...


@dataclass(frozen=True)
class Attempt:
    action: Literal["initial", "nudge", "resume_after_pause"]
    cmd: list[str]
    exit_code: int
    kind: Kind
    elapsed_s: float
    timed_out: bool
    stdout: str
    stderr: str


@dataclass
class RunResult:
    exit_status: ExitStatus
    active_s: float
    pauses: list[dict]
    nudges: int
    outputs: dict[str, TargetOutput]
    attempts: list[Attempt] = field(default_factory=list)


def classify(r: ExecResult) -> Kind:
    if r.exit_code == 0:
        return "ok"
    if not r.container_alive or _CONTAINER_GONE.search(r.stderr):
        return "container_gone"
    text = f"{r.stdout}\n{r.stderr}"
    if r.exit_code == 1 and _AUTH_SIGNATURE in text:
        return "auth_error"
    error_lines = [line for line in r.stdout.splitlines() if line.startswith("Error:")]
    if _RATE_LIMIT.search("\n".join([r.stderr, *error_lines])):
        return "rate_limited"
    return "crashed"


def run_model(model: ModelSpec, workspace: Path, executor: Executor, slugs: list[str],
              safety_cap_s: float = 36000, max_nudges: int = 5, pause_s: float = 1800,
              max_pauses: int = 48, sleep: Callable[[float], None] = time.sleep) -> RunResult:
    """Run the session to completion, the nudge limit, the safety cap, or an infrastructure failure.

    max_pauses bounds rate-limit waiting (default 48 x 30 min = 24 h); beyond it the run ends as
    "rate_limit_exhausted" (e.g. credits used up): not a model DNF, and not retried automatically.
    The run is "complete" only if every target is ok; otherwise it is nudged up to max_nudges times.
    """
    cmd, action = initial_cmd(model), "initial"
    active = 0.0
    nudges = 0
    pauses: list[dict] = []
    attempts: list[Attempt] = []

    def finish(status: ExitStatus) -> RunResult:
        return RunResult(status, active, pauses, nudges, check_outputs(workspace, slugs), attempts)

    while True:
        r = executor.run(cmd, timeout_s=safety_cap_s - active)
        active += r.elapsed_s
        kind = classify(r)
        attempts.append(Attempt(action, cmd, r.exit_code, kind, r.elapsed_s, r.timed_out, r.stdout, r.stderr))

        if kind in ("auth_error", "container_gone"):
            return finish("infra_error")
        if r.timed_out or active >= safety_cap_s:
            return finish("safety_cap")

        pending = {s: o for s, o in check_outputs(workspace, slugs).items() if o.status != "ok"}

        if kind == "rate_limited":
            if len(pauses) >= max_pauses:
                return finish("rate_limit_exhausted")
            pauses.append({"after_active_s": active, "pause_s": pause_s})
            why = " | ".join(ln.strip() for ln in f"{r.stderr}\n{r.stdout}".splitlines() if "error" in ln.lower())
            print(f"[astrobench] rate limited (pause {len(pauses)}/{max_pauses}, {pause_s:.0f}s): {why[-300:]}",
                  file=sys.stderr, flush=True)
            sleep(pause_s)
            if prompt_delivered(workspace):
                cmd = resume_cmd(model, nudge_text(pending) if pending else CONTINUE_TEXT)
                action = "resume_after_pause"
            else:
                cmd, action = initial_cmd(model), "initial"
            continue

        # "ok" or "crashed": the turn ended; check deliverables and nudge if any are missing or invalid.
        if not pending:
            return finish("complete")
        if nudges >= max_nudges:
            return finish("incomplete")
        nudges += 1
        cmd, action = resume_cmd(model, nudge_text(pending)), "nudge"
