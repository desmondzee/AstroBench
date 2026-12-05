import json
import os

import pytest

from astrobench.runner import collect as collect_mod
from astrobench.runner import outputs
from astrobench.runner.collect import collect, parse_dataset, scrub_emails, scrub_log, scrub_secrets, scrub_text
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
    assert run["targets"]["ring"] == {"status": "ok", "detail": "16-bit RGB 4x3", "skipped_intermediates": []}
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
    assert "Logged in as" not in log
    assert log.count("<redacted-email>") == 1 and "working..." in log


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


def test_scrub_emails_url_encoded():
    assert scrub_emails("https://x.io/?u=jane.doe%40example.com&y=1") == "https://x.io/?u=<redacted-email>&y=1"
    assert scrub_emails("JANE%40EXAMPLE.COM") == "<redacted-email>"


def test_scrub_log_drops_account_lines():
    text = "start\nLogged in as Jane Doe\n  Organization: Acme Corp\nworking\n"
    assert scrub_log(text) == "start\nworking\n"


def test_scrub_secrets():
    tok = "sk-" + "A1b2_C3d4-" * 3
    assert tok not in scrub_secrets(f"windsurf_api_key = {tok}")
    assert "windsurf_api_key" in scrub_secrets("windsurf_api_key = abc")
    assert "abc" not in scrub_secrets("windsurf_api_key = abc")
    for line in (f"api_key: {tok}", f'"token": "{tok}"', f"key={tok}", f'\\"api_key\\": \\"{tok}\\"',
                 f"Authorization uses {tok}"):
        out = scrub_secrets(line)
        assert tok not in out and "<redacted-secret>" in out, line
    assert scrub_secrets("key = short") == "key = short"
    assert scrub_secrets("monkeypatch the session_token later") == "monkeypatch the session_token later"


def test_collect_scrubs_secrets_and_org_from_transcript(tmp_path, ws):
    tok = "ws-" + "x" * 30
    (ws / ".astrobench" / "transcript.json").write_text(json.dumps(
        {"steps": [{"message": f"cat creds: windsurf_api_key = {tok}"},
                   {"message": "Organization: Acme Corp"}]}))
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(1, 1, 0), META)
    t = (out / "log" / "transcript.json").read_text()
    assert tok not in t and "Acme" not in t
    json.loads(t)


def test_collect_does_not_copy_symlinked_final_png_and_reports_bad_format(tmp_path, ws, png_writer):
    final = ws / "output" / "ring" / "final.png"
    final.unlink()
    png_writer(ws / "stack" / "ring.png")
    os.symlink("../../stack/ring.png", final)
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws, slugs=("ring",), status="complete"),
                  Usage(0, 0, 0), META)
    run = json.loads((out / "run.json").read_text())
    assert run["targets"]["ring"]["status"] == "bad_format"
    assert "not a symlink" in run["targets"]["ring"]["detail"]
    assert not (out / "ring" / "final.png").exists()


def test_collect_status_agrees_with_files_even_if_result_is_stale(tmp_path, ws):
    stale = _result(ws, slugs=("ring",), status="complete")  # computed while final.png was fine
    final = ws / "output" / "ring" / "final.png"
    final.write_bytes(final.read_bytes()[:-20])
    out = collect(ws, tmp_path / "dest", SPEC, stale, Usage(0, 0, 0), META)
    run = json.loads((out / "run.json").read_text())
    assert run["targets"]["ring"]["status"] == "bad_format"


def test_collect_skips_symlinked_target_dir(tmp_path, ws, png_writer):
    png_writer(ws / "elsewhere" / "final.png")
    os.symlink(ws / "elsewhere", ws / "output" / "m82")
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    run = json.loads((out / "run.json").read_text())
    assert run["targets"]["m82"]["status"] == "bad_format" and not (out / "m82").exists()


def test_collect_does_not_copy_oversized_final_png(tmp_path, ws, monkeypatch):
    size = (ws / "output" / "ring" / "final.png").stat().st_size
    monkeypatch.setattr(outputs, "MAX_FINAL_PNG_BYTES", size - 1)
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    run = json.loads((out / "run.json").read_text())
    assert run["targets"]["ring"]["status"] == "bad_format"
    assert "too large for repo" in run["targets"]["ring"]["detail"]
    assert not (out / "ring" / "final.png").exists() and (out / "ring" / "notes.md").exists()


def test_collect_filters_intermediates(tmp_path, ws, monkeypatch):
    inter = ws / "output" / "ring" / "intermediates"
    (inter / "sub").mkdir()
    for name in ("a.jpg", "b.JPEG", "c.webp", "d.gif", "sub/e.png"):
        (inter / name).write_bytes(b"img")
    (inter / "stack.fits").write_bytes(b"x" * 10)
    (inter / "cube.npy").write_bytes(b"x")
    (inter / "huge.png").write_bytes(b"x" * 1001)
    monkeypatch.setattr(collect_mod, "MAX_INTERMEDIATE_BYTES", 1000)
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    copied = sorted(p.relative_to(out / "ring" / "intermediates").as_posix()
                    for p in (out / "ring" / "intermediates").rglob("*") if p.is_file())
    assert copied == ["a.jpg", "b.JPEG", "c.webp", "d.gif", "stack_preview.png", "sub/e.png"]
    skipped = {s["name"]: s for s in json.loads((out / "run.json").read_text())["targets"]["ring"][
        "skipped_intermediates"]}
    assert set(skipped) == {"stack.fits", "cube.npy", "huge.png"}
    assert skipped["stack.fits"]["size"] == 10 and "not an image" in skipped["stack.fits"]["reason"]
    assert "too large" in skipped["huge.png"]["reason"]


def test_collect_caps_intermediate_count(tmp_path, ws, monkeypatch):
    inter = ws / "output" / "ring" / "intermediates"
    for i in range(5):
        (inter / f"p{i}.png").write_bytes(b"img")
    monkeypatch.setattr(collect_mod, "MAX_INTERMEDIATE_FILES", 3)
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    copied = [p for p in (out / "ring" / "intermediates").iterdir()]
    assert len(copied) == 3
    skipped = json.loads((out / "run.json").read_text())["targets"]["ring"]["skipped_intermediates"]
    assert len(skipped) == 3 and all("limit" in s["reason"] for s in skipped)


def test_collect_records_symlinked_intermediates_as_skipped(tmp_path, ws):
    secret = tmp_path / "secret.png"
    secret.write_text("host file")
    os.symlink(secret, ws / "output" / "ring" / "intermediates" / "link.png")
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META)
    assert not (out / "ring" / "intermediates" / "link.png").exists()
    skipped = json.loads((out / "run.json").read_text())["targets"]["ring"]["skipped_intermediates"]
    assert skipped == [{"name": "link.png", "size": None, "reason": "symlink"}]


def test_collect_uses_given_log_text(tmp_path, ws):
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(0, 0, 0), META,
                  log_text="old log\nLogged in as x@y.com\n")
    assert (out / "log" / "stdout.txt").read_text() == "old log\n"


# --- harnesses ---

DEVIN_RUN_KEYS = ["model_slug", "devin_model", "cli_model", "extra_args", "harness", "devin_version", "cli_version",
                  "image", "started_at", "ended_at", "exit_status", "active_s", "pauses", "nudges", "infra_retries",
                  "usage", "prices_per_mtok", "est_cost_usd", "targets", "dataset", "attempts"]


def test_devin_run_json_keeps_its_fields_and_gains_cli_fields(tmp_path, ws):
    out = collect(ws, tmp_path / "dest", SPEC, _result(ws), Usage(2_000_000, 100_000, 1_000_000), META)
    run = json.loads((out / "run.json").read_text())
    assert list(run) == DEVIN_RUN_KEYS
    assert (run["harness"], run["devin_model"], run["cli_model"]) == ("devin-cli", "claude-opus-5-5-medium",
                                                                     "claude-opus-5-5-medium")
    assert run["devin_version"] == run["cli_version"] == "3000.16.11"
    assert run["prices_per_mtok"] == {"input": 4.0, "cached_input": 0.2, "output": 20.0}
    assert run["est_cost_usd"] == pytest.approx(6.2) and run["image"] == "astrobench-devin:latest"


AGY_SPEC = ModelSpec("g", None, (), harness="agy", cli_model="gemini-4-neon-medium")


def test_agy_run_json(tmp_path, ws):
    meta = {**META, "cli_version": "1.5.24", "image": "astrobench-agy:latest"}
    del meta["devin_version"]
    meta["devin_model"] = "stale"  # Devin-only keys from meta never leak into an agy run.json
    out = collect(ws, tmp_path / "dest", AGY_SPEC, _result(ws), Usage(39158, 298, 30403), meta)
    run = json.loads((out / "run.json").read_text())
    assert run["harness"] == "antigravity-cli" and run["cli_model"] == "gemini-4-neon-medium"
    assert run["cli_version"] == "1.5.24" and run["image"] == "astrobench-agy:latest"
    assert "devin_model" not in run and "devin_version" not in run
    assert run["est_cost_usd"] is None
    assert run["prices_per_mtok"] == {"input": None, "cached_input": None, "output": None}
    assert run["usage"] == {"input_tokens": 39158, "output_tokens": 298, "cached_tokens": 30403, "credits": None}


def test_agy_transcript_and_log_are_scrubbed(tmp_path, ws):
    from astrobench.runner import agy
    from astrobench.runner.loop import ExecResult

    tok = "sk-" + "Z9y8_X7w6-" * 3
    stdout = "".join(json.dumps(e) + "\n" for e in [
        {"event": "step_update", "step_update": {"conversation_id": "c", "step_index": 0, "state": "DONE",
                                                 "step_type": "user_input"}},
        {"event": "step_update", "step_update": {
            "conversation_id": "c", "step_index": 1, "state": "DONE", "step_type": "tool",
            "tool_info": {"name": "run_command", "parameters": {"CommandLine": "cat ~/.config"},
                          "output": f"account: jane.doe@example.com\napi_key = {tok}"}}}])
    (ws / ".astrobench" / "transcript.json").unlink()
    cmd = ["agy", "--model", "gemini-4-neon-medium", "-p", "task"]
    agy.record_turn(ws, cmd, ExecResult(0, stdout, "", 1.0))
    agy.write_transcript(ws, AGY_SPEC, "1.5.24")
    result = RunResult("complete", 1.0, [], 0, check_outputs(ws, ["ring"]),
                       [Attempt("initial", cmd, 0, "ok", 1.0, False, stdout, "")])
    out = collect(ws, tmp_path / "dest", AGY_SPEC, result, Usage(0, 0, 0), {"cli_version": "1.5.24"})
    transcript = (out / "log" / "transcript.json").read_text()
    log = (out / "log" / "stdout.txt").read_text()
    for text in (transcript, log):
        assert "jane.doe@example.com" not in text and tok not in text
    assert json.loads(transcript)["steps"][1]["tool_calls"][0]["function_name"] == "run_command"


# --- Google OAuth credentials (agy login) ---

ACCESS = "ya29.a0AfB_byC" + "x1Y2z3" * 20
REFRESH = "1//0gAbCdEfGhIjKlMnOpQrStUvWxYz-" + "q" * 40
SECRET = "GOCSPX-" + "AbCdEf123_-" * 3
JWT = ("eyJhbGciOiJSUzI1NiIsImtpZCI6ImFiYyJ9."
       "eyJlbWFpbCI6ImphbmUuZG9lQGV4YW1wbGUuY29tIiwic3ViIjoiMTIzIn0."
       "c2lnbmF0dXJlLWJ5dGVzLWhlcmUtb2stbG9uZw")


@pytest.mark.parametrize("text", [
    f"Authorization: {ACCESS}", f"refresh {REFRESH} ok", f"client {SECRET}", f"id {JWT}",
    f"access_token={ACCESS}", f'"refresh_token": "{REFRESH}"', f"id_token: {JWT}",
])
def test_scrub_secrets_google_oauth(text):
    out = scrub_secrets(text)
    for tok in (ACCESS, REFRESH, SECRET, JWT, JWT.split(".")[1]):
        assert tok not in out
    assert "<redacted-secret>" in out


def test_scrub_secrets_google_oauth_keeps_ordinary_text():
    for text in ("see https://example.org/1//page", "ya29 is a string", "the access_token is in the file",
                 "id_token = short", "a.b.c and eyJ alone"):
        assert scrub_secrets(text) == text


def test_collect_scrubs_google_credentials_in_an_agy_tool_output(tmp_path, ws):
    from astrobench.runner import agy
    from astrobench.runner.loop import ExecResult

    creds = json.dumps({"access_token": ACCESS, "refresh_token": REFRESH, "client_secret": SECRET,
                        "id_token": JWT, "token_type": "Bearer"})
    stdout = json.dumps({"event": "step_update", "step_update": {
        "conversation_id": "c", "step_index": 1, "state": "DONE", "step_type": "tool",
        "tool_info": {"name": "run_command", "parameters": {"CommandLine": "cat ~/.config/agy/creds.json"},
                      "output": creds}}}) + "\n"
    cmd = ["agy", "-p", "task"]
    agy.record_turn(ws, cmd, ExecResult(0, stdout, "", 1.0))
    agy.write_transcript(ws, AGY_SPEC, "1.5.24")
    result = RunResult("complete", 1.0, [], 0, check_outputs(ws, ["ring"]),
                       [Attempt("initial", cmd, 0, "ok", 1.0, False, stdout, "")])
    out = collect(ws, tmp_path / "dest", AGY_SPEC, result, Usage(0, 0, 0), {"cli_version": "1.5.24"})
    for text in ((out / "log" / "transcript.json").read_text(), (out / "log" / "stdout.txt").read_text()):
        for tok in (ACCESS, REFRESH, SECRET, JWT.split(".")[1], "jane.doe"):
            assert tok not in text
    json.loads((out / "log" / "transcript.json").read_text())


# Every runner scrub pattern is linear: 100K-char adversarial inputs (agy stdout logs can be tens of MB).
N_PERF = 100_000
RUNNER_PERF = [
    "-eyJ" * (N_PERF // 4), "eyJ" * (N_PERF // 3), "eyJa." * (N_PERF // 5), "eyJa.!" * (N_PERF // 6),
    "eyJ" + "a" * N_PERF + ".", "ya29." * (N_PERF // 5), "-ya29.a" * (N_PERF // 7), "ya29.a!" * (N_PERF // 7),
    "1//" * (N_PERF // 3), "-1//a" * (N_PERF // 5), "-GOCSPX-" * (N_PERF // 8), "access_token" + '"' * N_PERF,
    "id_token:" + " " * N_PERF, "refresh_token=" * (N_PERF // 14), 'id_token="' + '"' * N_PERF + "x",
    "a" * N_PERF, "a@" + "a." * (N_PERF // 2), "%40a." * (N_PERF // 5), "Organization:" + " " * N_PERF,
    "windsurf_api_key" + "\\" * N_PERF, "token:" + '"' * N_PERF, "sk-" * (N_PERF // 3),
]


@pytest.mark.parametrize("i", range(len(RUNNER_PERF)))
def test_runner_scrub_is_linear_on_adversarial_input(i):
    import time

    text = RUNNER_PERF[i]
    start = time.perf_counter()
    scrub_text(text)
    scrub_log(text)
    assert time.perf_counter() - start < 1.0, i
