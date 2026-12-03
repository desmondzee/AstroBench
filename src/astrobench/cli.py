"""`astrobench` command line. Subcommand groups register themselves via `register(subparsers)`."""
import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="astrobench")
    sub = parser.add_subparsers(dest="group", required=True)
    from astrobench.data import commands as data_commands
    from astrobench.honesty import commands as honesty_commands
    from astrobench.publish import commands as publish_commands
    from astrobench.runner import commands as runner_commands

    data_commands.register(sub)
    runner_commands.register(sub)
    honesty_commands.register(sub)
    publish_commands.register(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)
