"""CLI subcommands for astrobench.publish: `publish build | upload`."""
import argparse
import os
import sys
from pathlib import Path

SALT_ENV = "VOTE_ID_SALT"


def _build(args) -> int:
    from astrobench.publish.manifest import build, check_salt

    salt = os.environ.get(SALT_ENV, "")
    try:
        check_salt(salt)
    except ValueError as e:
        print(f"error: set {SALT_ENV} to the round's secret salt (vote image ids are derived from it): {e}",
              file=sys.stderr)
        return 2
    try:
        build(Path(args.agent_eval), Path(args.packed), Path(args.out_data), Path(args.out_media), salt,
              targets_toml=Path(args.targets_toml), force=args.force,
              redact_file=Path(args.redact_file) if args.redact_file else None)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {Path(args.out_data) / 'manifest.json'}, {Path(args.out_data) / 'vote-index.json'} "
          f"and media under {args.out_media}")
    return 0


def _upload(args) -> int:
    import boto3

    from astrobench.publish.upload import upload

    media = Path(args.media)
    if not media.is_dir():
        print(f"error: media directory {media} not found; run `astrobench publish build` first", file=sys.stderr)
        return 1
    client = boto3.client("s3", endpoint_url=args.endpoint, region_name=args.region)
    try:
        summary = upload(client, media, args.bucket, args.prefix, dry_run=args.dry_run, prune=args.prune)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    verb = "would upload" if args.dry_run else "uploaded"
    print(f"{verb} {len(summary.uploaded)} files, {summary.unchanged} unchanged")
    if summary.deleted:
        print(f"{'would delete' if args.dry_run else 'deleted'} {len(summary.deleted)} stale objects")
    if summary.remote_only:
        print(f"{len(summary.remote_only)} objects under the prefix are not in {media} (left in place"
              f"{'' if args.prune else '; --prune deletes stale ones under the managed folders'})")
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser("publish", help="build the website's manifest and media (and optionally upload the media)")
    cmds = parser.add_subparsers(dest="publish_cmd", required=True)

    p = cmds.add_parser("build", help=f"write site data and web media from agent_eval/ (needs {SALT_ENV})")
    p.add_argument("--agent-eval", default="agent_eval")
    p.add_argument("--packed", default="data/packed", help="packed raw data, for raw previews")
    p.add_argument("--targets-toml", default="data/targets.toml")
    p.add_argument("--out-data", default="site/data")
    p.add_argument("--out-media", default="site/media",
                   help="private media folder, shipped inside the site's deployment (never under public/)")
    p.add_argument("--redact-file", help="file of literal secrets, one per line, removed from every published "
                   "string (WINDSURF_API_KEY and DEVIN_API_KEY from the environment are always removed)")
    p.add_argument("--force", action="store_true",
                   help="regenerate every derivative, even those newer than their sources")
    p.set_defaults(func=_build)

    p = cmds.add_parser("upload", help="upload new or changed media files to an S3-compatible bucket (not used "
                        "by the Vercel deploy, where media ships inside the deployment; a bucket would make "
                        "model-labelled media public)")
    p.add_argument("--media", default="site/media")
    p.add_argument("--bucket", required=True)
    p.add_argument("--endpoint", required=True, help="S3 API endpoint, e.g. https://<account>.r2.cloudflarestorage.com")
    p.add_argument("--prefix", default="", help="key prefix inside the bucket")
    p.add_argument("--region", default="auto", help="'auto' for R2; the bucket's region for S3")
    p.add_argument("--dry-run", action="store_true", help="list what would be uploaded without uploading")
    p.add_argument("--prune", action="store_true",
                   help="delete remote objects under v/ z/ h/ runs/ targets/ that no longer exist locally")
    p.set_defaults(func=_upload)
