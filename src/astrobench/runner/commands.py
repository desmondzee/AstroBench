"""CLI subcommands for astrobench.runner. Add subparsers here; each sets func=<callable(args) -> int>.

`astrobench runner run --model <slug>`: fresh workspace -> container -> agent loop -> collect into
agent_eval/<slug>/. The model's `harness` in models.toml (Devin CLI by default, or the Antigravity CLI
`agy`) picks the CLI, the default image and the credentials volume. An infrastructure failure (auth, dead
container) is retried once in a brand-new workspace; the first workspace is left on disk and listed in
run.json `previous_attempts`.

`astrobench runner collect --model <slug> --workspace <path>`: re-collect an existing workspace.

Run long jobs inside tmux on the Docker host (see agent_eval/runner/RUNNING.md). SIGTERM and SIGHUP are
turned into SystemExit so the container is always removed.
"""
import argparse
import json
import re
import signal
import subprocess
import sys
import threading
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from astrobench.runner.collect import collect, parse_dataset
from astrobench.runner.docker import exec_cmd, start_container_cmd, stop_container_cmd
from astrobench.runner.docker_executor import DockerExecutor, cli_version
from astrobench.runner.harness import HARNESSES, harness_for
from astrobench.runner.loop import Attempt, RunResult, run_model
from astrobench.runner.models import EXPORT_PATH, load_models
from astrobench.runner.outputs import check_outputs
from astrobench.runner.usage import load_usage
from astrobench.runner.workspace import check_free_space, make_workspace, render_instruction

_HANDLED_SIGNALS = (signal.SIGTERM, signal.SIGHUP)
FAILED_EXIT_STATUSES = ("infra_error", "rate_limit_exhausted")


@dataclass(frozen=True)
class TargetRef:
    slug: str
    name: str


def load_target_refs(path: Path) -> list[TargetRef]:
    """Read only `[[target]] slug/name` from data/targets.toml (the runner needs nothing else)."""
    with open(path, "rb") as f:
        doc = tomllib.load(f)
    return [TargetRef(t["slug"], t["name"]) for t in doc.get("target", [])]


# --- seams patched in tests ---

def _docker(cmd: list[str], check: bool = True) -> None:
    subprocess.run(cmd, check=check, capture_output=True, text=True, stdin=subprocess.DEVNULL)


def _cli_version(container: str, version_cmd: tuple[str, ...]) -> str | None:
    return cli_version(container, version_cmd)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_repo_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / "agent_eval" / "models.toml").is_file():
            return d
    return Path(__file__).resolve().parents[3]


def _finalize(h, ws: Path, model, version: str | None) -> str | None:
    """Run the harness's transcript step; a failure is reported (and returned) instead of ending the run."""
    try:
        h.finalize(ws, model, version)
    except Exception as e:  # a conversion bug must never abort collection
        msg = f"transcript conversion failed: {type(e).__name__}: {e}"
        print(f"[astrobench] warning: {msg}", file=sys.stderr, flush=True)
        return msg
    return None


def _err(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def _raise_on_signal(signum, frame):
    raise SystemExit(128 + signum)


@contextmanager
def _signals_raise():
    """While active, SIGTERM/SIGHUP raise SystemExit (so `finally` blocks run) instead of killing us."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    old = {s: signal.signal(s, _raise_on_signal) for s in _HANDLED_SIGNALS}
    try:
        yield
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _remove_container(container: str) -> None:
    """Remove the container; a second SIGTERM/SIGHUP during cleanup must not interrupt it."""
    if threading.current_thread() is not threading.main_thread():
        _docker(stop_container_cmd(container), check=False)
        return
    old = {s: signal.signal(s, signal.SIG_IGN) for s in _HANDLED_SIGNALS}
    try:
        _docker(stop_container_cmd(container), check=False)
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _load_model(agent_eval: Path, slug: str):
    """(model, None) or (None, error message)."""
    try:
        models = load_models(agent_eval / "models.toml")
    except ValueError as e:
        return None, str(e)
    if slug not in models:
        return None, f"unknown model {slug!r}; known: {', '.join(sorted(models))}"
    return models[slug], None


def _check_dest(dest: Path, overwrite: bool) -> str | None:
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        return f"{dest} exists and is not a results directory; refusing to touch it"
    if dest.exists() and not overwrite:
        return f"{dest} already exists; pass --overwrite to replace it"
    return None


def _attempt_summary(ws: Path, started: datetime, result: RunResult) -> dict:
    return {
        "workspace": ws.name,
        "path": str(ws),
        "started_at": started.isoformat(),
        "exit_status": result.exit_status,
        "active_s": result.active_s,
        "attempts": [{"action": a.action, "exit_code": a.exit_code, "kind": a.kind,
                      "elapsed_s": a.elapsed_s, "timed_out": a.timed_out} for a in result.attempts],
    }


def run_command(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve() if args.repo_root else find_repo_root()
    agent_eval = repo / "agent_eval"

    model, err = _load_model(agent_eval, args.model)
    if err:
        return _err(err)

    targets_toml = repo / "data" / "targets.toml"
    if not targets_toml.is_file():
        return _err(f"{targets_toml} not found")
    targets = load_target_refs(targets_toml)
    if args.targets:
        wanted = [s.strip() for s in args.targets.split(",") if s.strip()]
        unknown = sorted(set(wanted) - {t.slug for t in targets})
        if unknown:
            return _err(f"unknown target(s) {unknown}; known: {[t.slug for t in targets]}")
        targets = [t for t in targets if t.slug in wanted]
    slugs = [t.slug for t in targets]

    dest = agent_eval / model.slug
    if err := _check_dest(dest, args.overwrite):
        return _err(err)

    data_md_path = agent_eval / "data.rendered.md"
    if not data_md_path.is_file():
        return _err(f"{data_md_path} not found; run `astrobench data publish` first")
    data_md = data_md_path.read_text()
    instruction = render_instruction((agent_eval / "instruction.md").read_text(), targets)

    runs_root = Path(args.runs_root).resolve() if args.runs_root else repo / "runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    check_free_space(runs_root)

    h = harness_for(model)
    image = args.image or h.default_image
    cap_s = args.cap_hours * 3600
    previous_attempts: list[dict] = []
    for attempt in range(2):
        started = _now()
        ws = make_workspace(runs_root, model.slug, instruction, data_md, started)
        container = f"astrobench-{ws.name}"
        print(f"[astrobench] workspace {ws}; container {container} "
              f"(if this process dies, remove it with: docker rm -f {container})", flush=True)
        version = None
        with _signals_raise():
            try:
                _docker(start_container_cmd(container, image, ws, creds_volume=h.creds_volume,
                                            creds_mount=h.creds_mount))
                _docker(exec_cmd(container, ["mkdir", "-p", str(Path(EXPORT_PATH).parent)]))
                version = _cli_version(container, h.version_cmd)
                if h.known_version and version != h.known_version:
                    print(f"[astrobench] warning: {h.name} version {version!r} differs from the checked "
                          f"{h.known_version!r}; its output format may have changed", file=sys.stderr, flush=True)
                executor = DockerExecutor(container, process_name=h.process_name)
                result = run_model(model, ws, executor, slugs, safety_cap_s=cap_s)
            finally:
                _remove_container(container)
        # Only infrastructure failures are retried; an exhausted rate limit would just fail again.
        if result.exit_status != "infra_error" or attempt == 1:
            break
        previous_attempts.append(_attempt_summary(ws, started, result))
        print(f"[astrobench] infrastructure error; keeping {ws} and retrying once in a fresh workspace",
              flush=True)
    ended = _now()

    transcript_error = _finalize(h, ws, model, version)  # agy: convert the turn stream into the transcript
    usage, usage_error = load_usage(h.transcript_path(ws))
    meta = {
        "cli_version": version,
        "image": image,
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
        "infra_retries": len(previous_attempts),
        "previous_attempts": previous_attempts,
        "dataset": parse_dataset(data_md),
        "safety_cap_s": cap_s,
        "workspace": ws.name,
    }
    if usage_error:
        meta["usage_error"] = usage_error
        print(f"[astrobench] warning: {usage_error}; recording zero usage", file=sys.stderr, flush=True)
    if result.record_errors:
        meta["record_errors"] = list(result.record_errors)
    if transcript_error:
        meta["transcript_error"] = transcript_error
    out = collect(ws, agent_eval, model, result, usage, meta, overwrite=args.overwrite)
    targets_json = json.loads((out / "run.json").read_text())["targets"]
    summary = ", ".join(f"{s}={o['status']}" for s, o in targets_json.items())
    print(f"[astrobench] {result.exit_status}: active {result.active_s:.0f}s, nudges {result.nudges}, "
          f"pauses {len(result.pauses)}; {summary}; results in {out}", flush=True)
    return 1 if result.exit_status in FAILED_EXIT_STATUSES else 0


_INSTRUCTION_TARGET = re.compile(r"^- `([a-z0-9][a-z0-9-]*)` — ", re.MULTILINE)
# run.json keys that collect() recomputes; everything else is carried over when re-collecting.
_RECOMPUTED = {"usage", "usage_error", "est_cost_usd", "targets", "workspace", "dataset", "transcript_error"}


def _read_json(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def collect_command(args: argparse.Namespace) -> int:
    """Re-collect an existing workspace into agent_eval/<model>/ (e.g. after a crash during collection)."""
    repo = Path(args.repo_root).resolve() if args.repo_root else find_repo_root()
    agent_eval = repo / "agent_eval"
    model, err = _load_model(agent_eval, args.model)
    if err:
        return _err(err)
    ws = Path(args.workspace).resolve()
    if not (ws / "output").is_dir():
        return _err(f"{ws} is not a run workspace (no output/ directory)")
    dest = agent_eval / model.slug
    if err := _check_dest(dest, args.overwrite):
        return _err(err)

    old = _read_json(dest / "run.json")
    if old is not None and old.get("workspace") != ws.name:
        old = None  # results of a different run
    old = old or {}
    log_text = None
    if old and (dest / "log" / "stdout.txt").is_file():
        log_text = (dest / "log" / "stdout.txt").read_text(errors="replace")

    if args.targets:
        slugs = [s.strip() for s in args.targets.split(",") if s.strip()]
    elif isinstance(old.get("targets"), dict) and old["targets"]:
        slugs = list(old["targets"])
    else:
        instruction = ws / "instruction.md"
        slugs = _INSTRUCTION_TARGET.findall(instruction.read_text()) if instruction.is_file() else []
        if not slugs and (repo / "data" / "targets.toml").is_file():
            slugs = [t.slug for t in load_target_refs(repo / "data" / "targets.toml")]
    if not slugs:
        return _err("could not determine the targets; pass --targets")

    attempts = [Attempt(a["action"], [], a["exit_code"], a["kind"], a["elapsed_s"], a["timed_out"], "", "")
                for a in old.get("attempts", []) if isinstance(a, dict)]
    result = RunResult(old.get("exit_status", "recollected"), float(old.get("active_s", 0.0)),
                       list(old.get("pauses", [])), int(old.get("nudges", 0)), check_outputs(ws, slugs),
                       attempts)
    h = harness_for(model)
    transcript_error = _finalize(h, ws, model, old.get("cli_version") or old.get("devin_version"))
    usage, usage_error = load_usage(h.transcript_path(ws))
    data_md = ws / "data.md"
    meta = {k: v for k, v in old.items() if k not in _RECOMPUTED}
    meta.update(workspace=ws.name, recollected_at=_now().isoformat(),
                dataset=parse_dataset(data_md.read_text()) if data_md.is_file() else old.get("dataset"))
    if usage_error:
        meta["usage_error"] = usage_error
    if transcript_error:
        meta["transcript_error"] = transcript_error
    out = collect(ws, agent_eval, model, result, usage, meta, overwrite=args.overwrite, log_text=log_text)
    print(f"[astrobench] re-collected {ws} into {out} (exit_status {result.exit_status})", flush=True)
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("runner", help="runner commands")
    cmds = parser.add_subparsers(dest="runner_cmd", required=True)

    run = cmds.add_parser("run", help="run one model over the benchmark in a fresh container")
    run.add_argument("--model", required=True, help="slug from agent_eval/models.toml")
    run.add_argument("--targets", help="comma-separated subset of target slugs (default: all)")
    run.add_argument("--cap-hours", type=float, default=10.0, help="safety cap on active time (default 10)")
    run.add_argument("--overwrite", action="store_true", help="replace an existing agent_eval/<model>/")
    run.add_argument("--runs-root", help="where workspaces are created (default: <repo>/runs)")
    defaults = ", ".join(f"{h.default_image} for {h.name}" for h in HARNESSES.values())
    run.add_argument("--image", default=None, help=f"agent image (default per harness: {defaults})")
    run.add_argument("--repo-root", help="repo root (default: found from the current directory)")
    run.set_defaults(func=run_command)

    col = cmds.add_parser("collect", help="re-collect an existing run workspace into agent_eval/<model>/")
    col.add_argument("--model", required=True, help="slug from agent_eval/models.toml")
    col.add_argument("--workspace", required=True, help="the run workspace (e.g. runs/<model>-<timestamp>)")
    col.add_argument("--targets", help="comma-separated target slugs (default: from an existing run.json "
                                       "for this workspace, else the workspace's instruction.md)")
    col.add_argument("--overwrite", action="store_true", help="replace an existing agent_eval/<model>/")
    col.add_argument("--repo-root", help="repo root (default: found from the current directory)")
    col.set_defaults(func=collect_command)
