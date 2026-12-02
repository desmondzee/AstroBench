"""CLI subcommands for astrobench.runner. Add subparsers here; each sets func=<callable(args) -> int>."""
import argparse


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("runner", help="runner commands")
    cmds = parser.add_subparsers(dest="runner_cmd", required=True)
    _ = cmds  # subcommands are added by later tasks
