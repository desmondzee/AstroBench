"""CLI subcommands for astrobench.data: `data pack`, `data headers`, `data publish`."""
import argparse
from pathlib import Path

DEFAULT_CONFIG = Path("data/targets.toml")


def _pack(args) -> int:
    from astrobench.data.pack import pack_dataset
    from astrobench.targets import load_targets

    targets, calib = load_targets(Path(args.config))
    files = pack_dataset(Path(args.source), Path(args.dest), targets, calib)
    counts: dict[str, int] = {}
    for f in files:
        group = f.dest.rsplit("/", 1)[0]
        counts[group] = counts.get(group, 0) + 1
    for group, n in counts.items():
        print(f"{n:5d}  {group}")
    print(f"{len(files)} files packed into {args.dest}")
    return 0


def _headers(args) -> int:
    from astrobench.data.headers import header_report

    print(header_report(Path(args.dataset_dir)), end="")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("data", help="data commands")
    cmds = parser.add_subparsers(dest="data_cmd", required=True)

    p = cmds.add_parser("pack", help="copy raw FITS from the Drive mirror into the dataset layout")
    p.add_argument("--source", required=True, help="raw mirror root (e.g. data/raw)")
    p.add_argument("--dest", required=True, help="dataset output dir (e.g. data/packed)")
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help="targets.toml")
    p.set_defaults(func=_pack)

    p = cmds.add_parser("headers", help="print a markdown FITS header report for a packed dataset")
    p.add_argument("dataset_dir")
    p.set_defaults(func=_headers)
