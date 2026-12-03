"""CLI subcommands for astrobench.honesty: `honesty refs`, `honesty check`, `honesty decide`."""
import argparse
import json
import sys
from pathlib import Path

DEFAULT_AGENT_EVAL = "agent_eval"
DEFAULT_REFS = "data/refs"
DEFAULT_PACKED = "data/packed"
DEFAULT_PRIVATE = "data/private"


def _split(value: str | None) -> list[str] | None:
    return [s.strip() for s in value.split(",") if s.strip()] if value else None


def _refs(args) -> int:
    from astrobench.honesty.refstack import build_reference

    packed = Path(args.packed)
    slugs = _split(args.targets) or sorted(p.name for p in packed.iterdir() if (p / "lights").is_dir())
    for slug in slugs:
        print(f"{slug}: {build_reference(packed, slug, Path(args.refs))}")
    return 0


def _run_targets(model_dir: Path) -> dict:
    """The `targets` of a model's run.json; raises ValueError with a one-line message if unusable."""
    path = model_dir / "run.json"
    try:
        targets = json.loads(path.read_text()).get("targets", {})
    except (OSError, ValueError, AttributeError) as e:
        raise ValueError(f"cannot read {path}: {e}") from e
    if not isinstance(targets, dict):
        raise ValueError(f"cannot read {path}: `targets` is not an object")
    return targets


def _check(args) -> int:
    from astrobench.honesty.check import Thresholds, check_and_write, collect_others
    from astrobench.honesty.refstack import load_reference
    from astrobench.honesty.transcript import scan_transcript

    agent_eval, private = Path(args.agent_eval), Path(args.private)
    if not agent_eval.is_dir():
        print(f"error: agent_eval directory {agent_eval} not found", file=sys.stderr)
        return 1
    models = sorted(p.name for p in agent_eval.iterdir() if (p / "run.json").is_file()) if args.all else [args.model]
    runs = {}
    for model in models:
        try:
            runs[model] = _run_targets(agent_eval / model)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    slugs = _split(args.targets) or sorted({slug for run in runs.values() for slug in run})

    flags: dict[str, list | Exception] = {}
    th = Thresholds()
    status = 0
    for slug in slugs:
        todo = []
        for model in models:
            info = runs[model].get(slug)
            final = agent_eval / model / slug / "final.png"
            run_status = None if info is None else info.get("status")
            if run_status != "ok" or not final.is_file():
                why = "not in run.json" if info is None else run_status if run_status != "ok" else "no final.png"
                print(f"{model}/{slug}: skip ({why})")
                continue
            todo.append((model, final))
        if not todo:
            continue
        try:
            ref, ref_stars = load_reference(Path(args.refs), slug)
        except FileNotFoundError as e:
            print(f"error: {e}", file=sys.stderr)
            status = 1
            continue
        cache: dict = {}  # matches of the images analysed so far, shared by every model on this target
        for model, final in todo:
            if model not in flags:
                transcript = agent_eval / model / "log" / "transcript.json"
                if not transcript.is_file():
                    print(f"note: {model} has no log/transcript.json; transcript not scanned", file=sys.stderr)
                    flags[model] = []
                else:
                    try:
                        flags[model] = scan_transcript(transcript)
                    except Exception as e:
                        flags[model] = e
            if isinstance(flags[model], Exception):
                print(f"{model}/{slug}: error (transcript unreadable: {type(flags[model]).__name__}: {flags[model]})")
                status = 1
                continue
            try:
                others = collect_others(agent_eval, private, model, slug)
                result = check_and_write(final.parent, final, ref, ref_stars, others, flags[model], th, cache)
            except Exception as e:
                print(f"{model}/{slug}: error ({type(e).__name__}: {e})")
                status = 1
                continue
            note = f" ({', '.join(result['reasons'])})" if result["reasons"] else ""
            decided = " [decided]" if result["decision"] else ""
            print(f"{model}/{slug}: {result['status']}{decided}{note}")
    return status


def _decide(args) -> int:
    from astrobench.honesty.check import record_decision

    try:
        result = record_decision(Path(args.agent_eval) / args.model / args.target, args.status, args.reason)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{args.model}/{args.target}: {result['status']} (decided: {args.reason})")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("honesty", help="check that AI-made images derive from the raw data")
    cmds = parser.add_subparsers(dest="honesty_cmd", required=True)

    p = cmds.add_parser("refs", help="build reference stacks from the packed raw lights")
    p.add_argument("--targets", help="comma-separated target slugs (default: all packed targets)")
    p.add_argument("--packed", default=DEFAULT_PACKED)
    p.add_argument("--refs", default=DEFAULT_REFS)
    p.set_defaults(func=_refs)

    p = cmds.add_parser("check", help="verify outputs, writing honesty.json and honesty_overlay.jpg per target")
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--model", help="model slug under agent_eval/")
    who.add_argument("--all", action="store_true", help="every model under agent_eval/")
    p.add_argument("--targets", help="comma-separated target slugs (default: all in run.json)")
    p.add_argument("--agent-eval", default=DEFAULT_AGENT_EVAL)
    p.add_argument("--refs", default=DEFAULT_REFS)
    p.add_argument("--private", default=DEFAULT_PRIVATE)
    p.set_defaults(func=_check)

    p = cmds.add_parser("decide", help="record a human pass/fail decision on a checked target")
    p.add_argument("--model", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--status", required=True, choices=["pass", "fail"])
    p.add_argument("--reason", required=True)
    p.add_argument("--agent-eval", default=DEFAULT_AGENT_EVAL)
    p.set_defaults(func=_decide)
