import hashlib

import boto3
import pytest
from botocore.stub import ANY, Stubber

from astrobench.cli import main
from astrobench.publish.upload import upload


def _client():
    return boto3.client("s3", region_name="auto", endpoint_url="https://example.invalid",
                        aws_access_key_id="test", aws_secret_access_key="test")


def _etag(data: bytes) -> str:
    return '"' + hashlib.md5(data).hexdigest() + '"'


@pytest.fixture
def media(tmp_path):
    root = tmp_path / "media"
    files = {
        "v/aaa.webp": b"same",
        "z/aaa.webp": b"changed locally",
        "runs/m/t/final.webp": b"new file",
        "runs/m/transcript.json": b"[]",
        "h/big.webp": b"multipart",
    }
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    (root / ".DS_Store").write_bytes(b"junk")
    return root


def _listing(stubber, contents, prefix="round1/"):
    stubber.add_response("list_objects_v2", {"Contents": contents, "IsTruncated": False, "KeyCount": len(contents)},
                         {"Bucket": "b", "Prefix": prefix})


def test_upload_sends_only_new_or_changed_files(media):
    client = _client()
    with Stubber(client) as stubber:
        _listing(stubber, [
            {"Key": "round1/v/aaa.webp", "ETag": _etag(b"same"), "Size": 4},
            {"Key": "round1/z/aaa.webp", "ETag": _etag(b"old"), "Size": len(b"changed locally")},
            # Multipart ETags are not MD5s: an equal size counts as unchanged.
            {"Key": "round1/h/big.webp", "ETag": '"0123456789abcdef0123456789abcdef-2"', "Size": len(b"multipart")},
            {"Key": "round1/stale.webp", "ETag": _etag(b"x"), "Size": 1},
        ])
        for key, ctype in [("round1/runs/m/t/final.webp", "image/webp"),
                           ("round1/runs/m/transcript.json", "application/json"),
                           ("round1/z/aaa.webp", "image/webp")]:
            stubber.add_response("put_object", {"ETag": '"x"'},
                                 {"Bucket": "b", "Key": key, "Body": ANY, "ContentType": ctype,
                                  "CacheControl": ANY})
        summary = upload(client, media, "b", "round1")
        stubber.assert_no_pending_responses()
    assert sorted(summary.uploaded) == ["round1/runs/m/t/final.webp", "round1/runs/m/transcript.json",
                                        "round1/z/aaa.webp"]
    assert summary.unchanged == 2
    assert summary.remote_only == ["round1/stale.webp"]


def test_upload_prune_deletes_only_stale_managed_objects(media):
    client = _client()
    with Stubber(client) as stubber:
        _listing(stubber, [
            {"Key": "round1/v/aaa.webp", "ETag": _etag(b"same"), "Size": 4},
            {"Key": "round1/v/old-vote.webp", "ETag": _etag(b"x"), "Size": 1},
            {"Key": "round1/runs/m/t/i/39.webp", "ETag": _etag(b"x"), "Size": 1},
            {"Key": "round1/notes/keep.txt", "ETag": _etag(b"x"), "Size": 1},  # not a managed prefix
            {"Key": "round1/vote.webp", "ETag": _etag(b"x"), "Size": 1},  # looks like v/ but is not under it
        ])
        for _ in range(4):  # the four new or changed local files
            stubber.add_response("put_object", {"ETag": '"x"'})
        stubber.add_response("delete_objects", {"Deleted": [{"Key": "round1/runs/m/t/i/39.webp"},
                                                            {"Key": "round1/v/old-vote.webp"}]},
                             {"Bucket": "b", "Delete": {"Objects": [{"Key": "round1/runs/m/t/i/39.webp"},
                                                                    {"Key": "round1/v/old-vote.webp"}],
                                                        "Quiet": True}})
        summary = upload(client, media, "b", "round1", prune=True)
        stubber.assert_no_pending_responses()
    assert summary.deleted == ["round1/runs/m/t/i/39.webp", "round1/v/old-vote.webp"]
    assert summary.remote_only == ["round1/notes/keep.txt", "round1/vote.webp"]


def test_upload_prune_refuses_without_local_managed_files(tmp_path):
    empty = tmp_path / "media"
    (empty / "other").mkdir(parents=True)
    (empty / "other" / "x.txt").write_text("not a managed file")
    client = _client()
    with Stubber(client) as stubber:  # no responses queued: any API call would fail the test
        with pytest.raises(ValueError, match="refusing to prune"):
            upload(client, empty, "b", "round1", prune=True)
        stubber.assert_no_pending_responses()


def test_upload_without_prune_deletes_nothing(media):
    client = _client()
    with Stubber(client) as stubber:
        _listing(stubber, [{"Key": "round1/v/old-vote.webp", "ETag": _etag(b"x"), "Size": 1}])
        for _ in range(5):
            stubber.add_response("put_object", {"ETag": '"x"'})
        summary = upload(client, media, "b", "round1")
        stubber.assert_no_pending_responses()  # no delete_objects call was queued, and none was made
    assert summary.deleted == [] and summary.remote_only == ["round1/v/old-vote.webp"]


def test_upload_dry_run_sends_nothing(media):
    client = _client()
    with Stubber(client) as stubber:
        _listing(stubber, [], prefix="")
        summary = upload(client, media, "b", "", dry_run=True)
        stubber.assert_no_pending_responses()
    assert len(summary.uploaded) == 5 and summary.unchanged == 0


def test_upload_cli_requires_bucket_and_endpoint(media):
    with pytest.raises(SystemExit):
        main(["publish", "upload", "--media", str(media)])
