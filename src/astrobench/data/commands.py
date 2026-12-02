"""CLI subcommands for astrobench.data. Add subparsers here; each sets func=<callable(args) -> int>."""
import argparse


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("data", help="data commands")
    cmds = parser.add_subparsers(dest="data_cmd", required=True)
    _ = cmds  # subcommands are added by later tasks
