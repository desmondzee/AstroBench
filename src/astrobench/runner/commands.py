"""CLI subcommands for astrobench.runner. Add subparsers here; each sets func=<callable(args) -> int>.

`astrobench runner run --model <slug>`: fresh workspace -> container -> Devin loop -> collect into
agent_eval/<slug>/. An infrastructure failure (e.g. auth) is retried once in a brand-new workspace.
"""
import argparse
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from astrobench.runner.collect import TRANSCRIPT_REL, collect, parse_dataset
from astrobench.runner.devin import EXPORT_PATH, load_models
from astrobench.runner.docker import DEFAULT_IMAGE, exec_cmd, start_container_cmd, stop_container_cmd
from astrobench.runner.docker_executor import DockerExecutor, devin_version
from astrobench.runner.loop import run_model
from astrobench.runner.usage import Usage, parse_usage
from astrobench.runner.workspace import check_free_space, make_workspace, render_instruction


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


def _devin_version(container: str) -> str | None:
    return devin_version(container)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_repo_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / "agent_eval" / "models.toml").is_file():
            return d
    return Path(__file__).resolve().parents[3]


def _err(msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return 2


def run_command(args: argparse.Namespace) -> int:
    repo = Path(args.repo_root).resolve() if args.repo_root else find_repo_root()
    agent_eval = repo / "agent_eval"

    models = load_models(agent_eval / "models.toml")
    if args.model not in models:
        return _err(f"unknown model {args.model!r}; known: {', '.join(sorted(models))}")
    model = models[args.model]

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
    if dest.exists() and not args.overwrite:
        return _err(f"{dest} already exists; pass --overwrite to replace it")

    data_md_path = agent_eval / "data.rendered.md"
    if not data_md_path.is_file():
        return _err(f"{data_md_path} not found; run `astrobench data publish` first")
    data_md = data_md_path.read_text()
    instruction = render_instruction((agent_eval / "instruction.md").read_text(), targets)

    runs_root = Path(args.runs_root).resolve() if args.runs_root else repo / "runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    check_free_space(runs_root)

    cap_s = args.cap_hours * 3600
    infra_retries = 0
    for attempt in range(2):
        started = _now()
        ws = make_workspace(runs_root, model.slug, instruction, data_md, started)
        container = f"astrobench-{ws.name}"
        print(f"[astrobench] workspace {ws}; container {container}", flush=True)
        try:
            _docker(start_container_cmd(container, args.image, ws))
            _docker(exec_cmd(container, ["mkdir", "-p", str(Path(EXPORT_PATH).parent)]))
            version = _devin_version(container)
            result = run_model(model, ws, DockerExecutor(container), slugs, safety_cap_s=cap_s)
        finally:
            _docker(stop_container_cmd(container), check=False)
        if result.exit_status != "infra_error" or attempt == 1:
            break
        infra_retries = 1
        print("[astrobench] infrastructure error; retrying once in a fresh workspace", flush=True)
    ended = _now()

    transcript = ws / TRANSCRIPT_REL
    usage = parse_usage(transcript) if transcript.is_file() else Usage(0, 0, 0)
    meta = {
        "devin_version": version,
        "image": args.image,
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
        "infra_retries": infra_retries,
        "dataset": parse_dataset(data_md),
        "safety_cap_s": cap_s,
        "workspace": ws.name,
    }
    out = collect(ws, agent_eval, model, result, usage, meta, overwrite=args.overwrite)
    summary = ", ".join(f"{s}={o.status}" for s, o in result.outputs.items())
    print(f"[astrobench] {result.exit_status}: active {result.active_s:.0f}s, nudges {result.nudges}, "
          f"pauses {len(result.pauses)}; {summary}; results in {out}", flush=True)
    return 1 if result.exit_status == "infra_error" else 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("runner", help="runner commands")
    cmds = parser.add_subparsers(dest="runner_cmd", required=True)

    run = cmds.add_parser("run", help="run one model over the benchmark in a fresh container")
    run.add_argument("--model", required=True, help="slug from agent_eval/models.toml")
    run.add_argument("--targets", help="comma-separated subset of target slugs (default: all)")
    run.add_argument("--cap-hours", type=float, default=10.0, help="safety cap on active time (default 10)")
    run.add_argument("--overwrite", action="store_true", help="replace an existing agent_eval/<model>/")
    run.add_argument("--runs-root", help="where workspaces are created (default: <repo>/runs)")
    run.add_argument("--image", default=DEFAULT_IMAGE, help=f"agent image (default {DEFAULT_IMAGE})")
    run.add_argument("--repo-root", help="repo root (default: found from the current directory)")
    run.set_defaults(func=run_command)
