"""CLI subcommands for astrobench.runner. Add subparsers here; each sets func=<callable(args) -> int>."""
import argparse
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TargetRef:
    slug: str
    name: str


def load_target_refs(path: Path) -> list[TargetRef]:
    """Read only `[[target]] slug/name` from data/targets.toml (the runner needs nothing else)."""
    with open(path, "rb") as f:
        doc = tomllib.load(f)
    return [TargetRef(t["slug"], t["name"]) for t in doc.get("target", [])]


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("runner", help="runner commands")
    cmds = parser.add_subparsers(dest="runner_cmd", required=True)
    _ = cmds  # subcommands are added by later tasks
