"""Drive one Devin session: initial turn, then resume with fixed nudges until all deliverables exist.

Active time is the sum of the Devin turns' wall time; rate-limit pauses are not counted.
"""
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal, Protocol

from astrobench.runner.devin import ModelSpec, initial_cmd, resume_cmd
from astrobench.runner.outputs import TargetOutput, check_outputs, nudge_text

Kind = Literal["ok", "rate_limited", "auth_error", "crashed"]
ExitStatus = Literal["complete", "incomplete", "safety_cap", "infra_error"]

# Used only to resume after a rate-limit pause when no deliverable is missing.
CONTINUE_TEXT = "Continue where you left off."

_AUTH_SIGNATURE = "Login canceled"  # spike: exit 1 + "Error: Login canceled" (stdin closed)
_RATE_LIMIT = re.compile(r"rate.?limit|quota|credit|usage limit", re.IGNORECASE)


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    elapsed_s: float
    timed_out: bool = False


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
    text = f"{r.stdout}\n{r.stderr}"
    if r.exit_code == 1 and _AUTH_SIGNATURE in text:
        return "auth_error"
    if _RATE_LIMIT.search(text):
        return "rate_limited"
    return "crashed"


def run_model(model: ModelSpec, workspace: Path, executor: Executor, slugs: list[str],
              safety_cap_s: float = 36000, max_nudges: int = 5, pause_s: float = 1800,
              max_pauses: int = 48, sleep: Callable[[float], None] = time.sleep) -> RunResult:
    """Run the session to completion, the nudge limit, the safety cap, or an infrastructure failure.

    max_pauses bounds rate-limit waiting (default 48 x 30 min = 24 h); beyond it the run is an
    infrastructure failure (e.g. credits exhausted), not a model DNF.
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

        if kind == "auth_error":
            return finish("infra_error")
        if r.timed_out or active >= safety_cap_s:
            return finish("safety_cap")

        missing = [s for s, o in check_outputs(workspace, slugs).items() if o.status == "missing"]

        if kind == "rate_limited":
            if len(pauses) >= max_pauses:
                return finish("infra_error")
            pauses.append({"after_active_s": active, "pause_s": pause_s})
            sleep(pause_s)
            cmd = resume_cmd(model, nudge_text(missing) if missing else CONTINUE_TEXT)
            action = "resume_after_pause"
            continue

        # "ok" or "crashed": the turn ended; check deliverables and nudge if any are missing.
        if not missing:
            return finish("complete")
        if nudges >= max_nudges:
            return finish("incomplete")
        nudges += 1
        cmd, action = resume_cmd(model, nudge_text(missing)), "nudge"
