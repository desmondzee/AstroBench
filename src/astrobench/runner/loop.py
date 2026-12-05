"""Drive one agent session: initial turn, then resume with fixed nudges until every deliverable is a
valid 16-bit RGB PNG (missing and bad-format targets are both nudged).

The harness (Devin CLI or Antigravity CLI, from the model's `harness`) supplies the commands, the turn
classifier and the prompt-delivered check; the loop itself is the same for every harness.
Active time is the sum of the turns' wall time; rate-limit pauses are not counted.
"""
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from astrobench.runner.devin import classify, prompt_delivered  # noqa: F401  (Devin's; re-exported)
from astrobench.runner.harness import harness_for
from astrobench.runner.models import ModelSpec
from astrobench.runner.outputs import TargetOutput, check_outputs, nudge_text
from astrobench.runner.turns import ExecResult, Executor, Kind  # noqa: F401  (re-exported)

ExitStatus = Literal["complete", "incomplete", "safety_cap", "infra_error", "rate_limit_exhausted", "recollected"]

# Used only to resume after a rate-limit pause when no deliverable is missing.
CONTINUE_TEXT = "Continue where you left off."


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
    record_errors: list[str] = field(default_factory=list)  # post-turn hook failures (agy stream record)


def run_model(model: ModelSpec, workspace: Path, executor: Executor, slugs: list[str],
              safety_cap_s: float = 36000, max_nudges: int = 5, pause_s: float = 1800,
              max_pauses: int = 48, sleep: Callable[[float], None] = time.sleep) -> RunResult:
    """Run the session to completion, the nudge limit, the safety cap, or an infrastructure failure.

    max_pauses bounds rate-limit waiting (default 48 x 30 min = 24 h); beyond it the run ends as
    "rate_limit_exhausted" (e.g. credits used up): not a model DNF, and not retried automatically.
    The run is "complete" only if every target is ok; otherwise it is nudged up to max_nudges times.
    """
    h = harness_for(model)
    cmd, action = h.initial_cmd(model, workspace), "initial"
    active = 0.0
    nudges = 0
    pauses: list[dict] = []
    attempts: list[Attempt] = []

    record_errors: list[str] = []

    def finish(status: ExitStatus) -> RunResult:
        return RunResult(status, active, pauses, nudges, check_outputs(workspace, slugs), attempts, record_errors)

    while True:
        r = executor.run(cmd, timeout_s=safety_cap_s - active)
        active += r.elapsed_s
        try:
            h.after_turn(workspace, cmd, r)
        except OSError as e:  # never lose the run over its record; the turn's output is still in attempts
            record_errors.append(f"turn {len(attempts) + 1}: {type(e).__name__}: {e}")
            print(f"[astrobench] warning: could not record turn {len(attempts) + 1}: {e}", file=sys.stderr,
                  flush=True)
        kind = h.recheck(executor, r, h.classify(r))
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
            if h.prompt_delivered(workspace):
                cmd = h.resume_cmd(model, nudge_text(pending) if pending else CONTINUE_TEXT)
                action = "resume_after_pause"
            else:
                cmd, action = h.initial_cmd(model, workspace), "initial"
            continue

        # "ok" or "crashed": the turn ended; check deliverables and nudge if any are missing or invalid.
        if not pending:
            return finish("complete")
        if nudges >= max_nudges:
            return finish("incomplete")
        nudges += 1
        cmd, action = h.resume_cmd(model, nudge_text(pending)), "nudge"
