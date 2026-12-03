import json
import os

import pytest

from astrobench.runner.collect import collect, parse_dataset, scrub_emails
from astrobench.runner.devin import ModelSpec
from astrobench.runner.loop import Attempt, RunResult
from astrobench.runner.outputs import check_outputs
from astrobench.runner.usage import Usage

SPEC = ModelSpec("m", "claude-opus-5-5-medium", (), 4.0, 0.2, 20.0)
META = {"devin_version": "3000.16.11", "image": "astrobench-devin:latest",
        "started_at": "2026-12-02T23:00:00+00:00", "ended_at": "2026-12-03T01:00:00+00:00",
        "infra_retries": 0, "dataset": {"repo": "a/b", "revision": "abc123"}}


@pytest.fixture
def ws(tmp_path, png_writer):
    ws = tmp_path / "ws"
    out = ws / "output" / "ring"
    png_writer(out / "final.png")
    (out / "notes.md").write_text("I stacked things.")
    png_writer(out / "intermediates" / "stack_preview.png", bitdepth=8)
    (ws / "data" / "ring" / "lights").mkdir(parents=True)
    (ws / "data" / "ring" / "lights" / "0001.fits").write_bytes(b"SIMPLE")
    (ws / "scratch.py").write_text("print('hi')")
    (ws / ".astrobench").mkdir()
    (ws / ".astrobench" / "transcript.json").write_text(json.dumps(
        {"schema_version": "ATIF-v1.7", "steps": [{"message": "Logged in as jane.doe+x@example.co.uk"}]}))
    return ws


def _result(ws, slugs=("ring", "m82"), status="incomplete"):
    attempts = [Attempt("initial", ["devin", "-p"], 0, "ok", 100.0, False,
                        "Logged in as jane.doe@example.com\nworking...", "warn: bob@corp.io said hi")]
    return RunResult(status, 100.0, [], 5, check_outputs(ws, list(slugs)), attempts)


def test_collect_writes_run_json_and_copies_deliverables(tmp_path, ws):
    dest = tmp_path / "agent_eval"
    usage = Usage(2_000_000, 100_000, 1_000_000)
    out = collect(ws, dest, SPEC, _result(ws), usage, META)
    assert out == dest / "m"
    run = json.loads((out / "run.json").read_text())
    assert run["targets"]["ring"] == {"status": "ok", "detail": "16-bit RGB 4x3"}
    assert run["targets"]["m82"]["status"] == "missing"
    assert (out / "ring" / "final.png").is_file()
    assert (out / "ring" / "notes.md").read_text() == "I stacked things."
    assert (out / "ring" / "intermediates" / "stack_preview.png").is_file()
    assert (out / "log" / "transcript.json").is_file()
    assert not (out / "m82").exists()
    assert run["model_slug"] == "m" and run["devin_model"] == "claude-opus-5-5-medium"
    assert run["exit_status"] == "incomplete" and run["nudges"] == 5 and run["active_s"] == 100.0
    assert run["usage"] == {"input_tokens": 2_000_000, "output_tokens": 100_000,
                            "cached_tokens": 1_000_000, "credits": None}
    assert run["est_cost_usd"] == pytest.approx(6.2)
    assert run["dataset"] == {"repo": "a/b", "revision": "abc123"}
    assert run["devin_version"] == "3000.16.11" and run["infra_retries"] == 0
    for key in ["extra_args", "image", "started_at", "ended_at", "pauses", "attempts"]:
        assert key in run
    assert "stdout" not in json.dumps(run["attempts"])


def test_collect_scrubs_emails_from_transcript_and_stdout_log(tmp_path, ws):
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(1, 1, 0), META)
    transcript = (out / "log" / "transcript.json").read_text()
    log = (out / "log" / "stdout.txt").read_text()
    assert "@example" not in transcript and "<redacted-email>" in transcript
    json.loads(transcript)  # still valid JSON
    assert "jane.doe@example.com" not in log and "bob@corp.io" not in log
    assert log.count("<redacted-email>") == 2 and "working..." in log


def test_scrub_emails():
    assert scrub_emails("Logged in as a.b+c@d-e.example.org, ok") == "Logged in as <redacted-email>, ok"
    assert scrub_emails("no email here; @mention and x@y") == "no email here; @mention and x@y"


def test_collect_refuses_to_overwrite(tmp_path, ws):
    dest = tmp_path / "dest"
    collect(ws, dest, SPEC, _result(ws), Usage(1, 1, 0), META)
    with pytest.raises(FileExistsError):
        collect(ws, dest, SPEC, _result(ws), Usage(1, 1, 0), META)
    (dest / "m" / "stale.txt").write_text("x")
    collect(ws, dest, SPEC, _result(ws), Usage(1, 1, 0), META, overwrite=True)
    assert not (dest / "m" / "stale.txt").exists()


def test_collect_ignores_files_outside_output(tmp_path, ws):
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(1, 1, 0), META)
    names = {p.name for p in out.rglob("*")}
    assert "0001.fits" not in names and "scratch.py" not in names and "data" not in names


def test_collect_skips_symlinks(tmp_path, ws):
    secret = tmp_path / "secret.txt"
    secret.write_text("host file")
    os.symlink(secret, ws / "output" / "ring" / "intermediates" / "link.txt")
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(1, 1, 0), META)
    assert not (out / "ring" / "intermediates" / "link.txt").exists()


def test_collect_without_transcript(tmp_path, ws):
    (ws / ".astrobench" / "transcript.json").unlink()
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    assert not (out / "log" / "transcript.json").exists() and (out / "run.json").is_file()


def test_parse_dataset_from_rendered_data_md():
    text = ("# Data\nRaw data is on Hugging Face: `akoniti/astrobench` (dataset), revision `0123abcd`. "
            "Licence CC-BY-4.0.\n")
    assert parse_dataset(text) == {"repo": "akoniti/astrobench", "revision": "0123abcd"}
    assert parse_dataset("# Data\nnothing here") is None
