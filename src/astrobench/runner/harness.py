"""The agent harnesses (CLIs) the runner can drive, behind one interface.

A harness supplies the turn commands, how to read a turn's outcome (plus an optional second look, e.g. a
quota check, after a crashed turn), whether the task prompt has reached the model, a hook run after every
turn, the step that leaves an ATIF transcript, and where that transcript is. Container details (process to
kill on timeout, version command, image, credentials volume) come with it.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from astrobench.runner import agy, devin
from astrobench.runner.models import CONTAINER_WORKSPACE, EXPORT_PATH, ModelSpec
from astrobench.runner.turns import ExecResult, Executor, Kind


@dataclass(frozen=True)
class Harness:
    name: str  # models.toml `harness`
    run_harness: str  # run.json `harness`
    process_name: str
    version_cmd: tuple[str, ...]
    default_image: str
    creds_volume: str
    creds_mount: str
    initial_cmd: Callable[[ModelSpec, Path], list[str]]  # (model, host workspace)
    resume_cmd: Callable[[ModelSpec, str], list[str]]
    classify: Callable[[ExecResult], Kind]
    recheck: Callable[[Executor, ExecResult, Kind], Kind]  # may re-classify a turn by asking the container
    prompt_delivered: Callable[[Path], bool]
    after_turn: Callable[[Path, list[str], ExecResult], None]  # (host workspace, cmd, result)
    finalize: Callable[[Path, ModelSpec, str | None], object]  # (host workspace, model, cli version)
    transcript_path: Callable[[Path], Path]  # host path of the run's ATIF transcript
    known_version: str | None = None  # CLI version the harness was checked against (warn if different)


def _noop(*_args) -> None:
    return None


def _same_kind(executor: Executor, r: ExecResult, kind: Kind) -> Kind:
    return kind


def _devin_transcript(workspace: Path) -> Path:
    return Path(workspace) / Path(EXPORT_PATH).relative_to(CONTAINER_WORKSPACE)


DEVIN = Harness(
    name=devin.NAME, run_harness=devin.RUN_HARNESS, process_name=devin.PROCESS_NAME,
    version_cmd=devin.VERSION_CMD, default_image=devin.DEFAULT_IMAGE,
    creds_volume=devin.CREDS_VOLUME, creds_mount=devin.CREDS_MOUNT,
    initial_cmd=lambda model, workspace: devin.initial_cmd(model),
    resume_cmd=devin.resume_cmd,
    classify=devin.classify,
    recheck=_same_kind,
    prompt_delivered=devin.prompt_delivered,
    after_turn=_noop,  # Devin writes its own export (--export)
    finalize=_noop,
    transcript_path=_devin_transcript,
)

AGY = Harness(
    name=agy.NAME, run_harness=agy.RUN_HARNESS, process_name=agy.PROCESS_NAME,
    version_cmd=agy.VERSION_CMD, default_image=agy.DEFAULT_IMAGE,
    creds_volume=agy.CREDS_VOLUME, creds_mount=agy.CREDS_MOUNT,
    initial_cmd=lambda model, workspace: agy.initial_cmd(model, agy.read_instruction(workspace)),
    resume_cmd=agy.resume_cmd,
    classify=agy.classify,
    recheck=agy.quota_exhausted,
    prompt_delivered=agy.prompt_delivered,
    after_turn=agy.record_turn,
    finalize=agy.write_transcript,
    transcript_path=agy.transcript_path,  # runner-owned, outside the workspace bind mount
    known_version=agy.KNOWN_GOOD_VERSION,
)

HARNESSES = {h.name: h for h in (DEVIN, AGY)}


def harness_for(model: ModelSpec) -> Harness:
    try:
        return HARNESSES[model.harness]
    except KeyError:
        raise ValueError(f"model {model.slug!r}: unknown harness {model.harness!r}") from None
