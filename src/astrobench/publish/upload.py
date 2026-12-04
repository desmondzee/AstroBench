"""Upload the media tree to an S3-compatible bucket (Cloudflare R2 or S3), sending only new or changed files.

Not part of the Vercel deploy: there the media folder (`site/media/`) ships inside the deployment and the site
serves it through route handlers, which keep model-labelled files (`runs/`) hidden until a visitor has voted.
A bucket serves every object to anyone, so uploading the whole tree would make those files public.
"""
import hashlib
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path

from astrobench.publish import MANAGED_DIRS

CACHE_CONTROL = "public, max-age=3600"
_CONTENT_TYPES = {".webp": "image/webp", ".json": "application/json"}


@dataclass
class UploadSummary:
    uploaded: list[str] = field(default_factory=list)
    unchanged: int = 0
    remote_only: list[str] = field(default_factory=list)  # not in the local tree, left in place
    deleted: list[str] = field(default_factory=list)  # removed by `prune` (or would be, on a dry run)


def _key(prefix: str, rel: str) -> str:
    prefix = prefix.strip("/")
    return f"{prefix}/{rel}" if prefix else rel


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def list_remote(client, bucket: str, prefix: str) -> dict[str, tuple[str, int]]:
    """key -> (ETag without quotes, size) for every object under `prefix`."""
    remote = {}
    kwargs = {"Bucket": bucket, "Prefix": _key(prefix, "") if prefix.strip("/") else ""}
    while True:
        page = client.list_objects_v2(**kwargs)
        for obj in page.get("Contents", []):
            remote[obj["Key"]] = (obj.get("ETag", "").strip('"'), int(obj.get("Size", -1)))
        if not page.get("IsTruncated"):
            return remote
        kwargs["ContinuationToken"] = page["NextContinuationToken"]


def _unchanged(path: Path, remote: tuple[str, int] | None) -> bool:
    if remote is None:
        return False
    etag, size = remote
    if size != path.stat().st_size:
        return False
    if "-" in etag:  # multipart ETag, not an MD5 of the content: size is all we can compare
        return True
    return etag == _md5(path)


def upload(client, media: Path, bucket: str, prefix: str, dry_run: bool = False, prune: bool = False) -> UploadSummary:
    """Put every file under `media` at `<prefix>/<relative path>` unless the bucket already has it.

    Single-request puts keep each object's ETag equal to its MD5, so the next run can compare them.
    With `prune`, remote objects under the build-managed folders (v/ z/ h/ runs/ targets/) that no longer
    exist locally are deleted; anything else under the prefix is only reported.
    """
    media = Path(media)
    if prune and not any((media / name).is_dir() and any(p.is_file() for p in (media / name).rglob("*"))
                         for name in MANAGED_DIRS):
        # An empty or wrong --media folder would otherwise delete every published object.
        raise ValueError(f"refusing to prune: {media} has no files under {', '.join(MANAGED_DIRS)}")
    remote = list_remote(client, bucket, prefix)
    summary = UploadSummary()
    local_keys = set()
    for path in sorted(p for p in media.rglob("*") if p.is_file() and not p.name.startswith(".")):
        key = _key(prefix, path.relative_to(media).as_posix())
        local_keys.add(key)
        if _unchanged(path, remote.get(key)):
            summary.unchanged += 1
            continue
        if not dry_run:
            content_type = _CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] \
                or "application/octet-stream"
            with open(path, "rb") as body:
                client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type,
                                  CacheControl=CACHE_CONTROL)
        summary.uploaded.append(key)

    stale = sorted(set(remote) - local_keys)
    managed = tuple(_key(prefix, f"{name}/") for name in MANAGED_DIRS)
    summary.deleted = [k for k in stale if k.startswith(managed)] if prune else []
    summary.remote_only = [k for k in stale if k not in set(summary.deleted)]
    if not dry_run:
        for start in range(0, len(summary.deleted), 1000):  # the API's per-request limit
            batch = summary.deleted[start:start + 1000]
            result = client.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in batch],
                                                                  "Quiet": True})
            if result.get("Errors"):
                failed = ", ".join(e.get("Key", "?") for e in result["Errors"][:5])
                raise RuntimeError(f"could not delete {len(result['Errors'])} objects (e.g. {failed})")
    return summary
