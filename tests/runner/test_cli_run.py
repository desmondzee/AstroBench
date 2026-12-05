import json
import os
import shutil
import signal
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from astrobench.cli import main
from astrobench.runner import commands
from astrobench.runner.loop import RunResult
from astrobench.runner.outputs import check_outputs

REPO = Path(__file__).resolve().parents[2]
TARGETS_TOML = """
[[target]]
slug = "eagle"
name = "Eagle Nebula (M16)"
[[target]]
slug = "ring"
name = "Ring Nebula (M57)"
"""
DATA_MD = "# Data\nRaw data is on Hugging Face: `akoniti/astrobench` (dataset), revision `rev42`.\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "agent_eval").mkdir()
    (tmp_path / "data").mkdir()
    for name in ["models.toml", "instruction.md"]:
        shutil.copy(REPO / "agent_eval" / name, tmp_path / "agent_eval" / name)
    (tmp_path / "agent_eval" / "data.rendered.md").write_text(DATA_MD)
    (tmp_path / "data" / "targets.toml").write_text(TARGETS_TOML)
    return tmp_path


class Harness:
    """Patches out Docker, the clock, disk checks and run_model; records what happened."""

    def __init__(self, monkeypatch, statuses, png_writer, transcript=None):
        self.docker_calls: list[list[str]] = []
        self.workspaces: list[Path] = []
        self.statuses = list(statuses)
        self.slugs_seen = None
        t0 = datetime(2026, 12, 2, 23, 0, 0, tzinfo=timezone.utc)
        self.ticks = (t0 + timedelta(minutes=i) for i in range(100))
        monkeypatch.setattr(commands, "_docker", lambda cmd, check=True: self.docker_calls.append(cmd))
        monkeypatch.setattr(commands, "_cli_version", lambda name, version_cmd: "3000.16.11")
        monkeypatch.setattr(commands, "_now", lambda: next(self.ticks))
        monkeypatch.setattr(commands, "check_free_space", lambda path, min_free_gb=50: None)
        monkeypatch.setattr(commands, "run_model", self.fake_run_model)
        self.png_writer = png_writer
        self.transcript = transcript

    def fake_run_model(self, model, workspace, executor, slugs, safety_cap_s):
        self.workspaces.append(workspace)
        self.slugs_seen = slugs
        self.cap = safety_cap_s
        status = self.statuses.pop(0)
        if status == "complete":
            for s in slugs:
                self.png_writer(workspace / "output" / s / "final.png")
        (workspace / ".astrobench").mkdir(exist_ok=True)
        (workspace / ".astrobench" / "transcript.json").write_text(self.transcript or json.dumps(
            {"schema_version": "ATIF-v1.7", "steps": [{"message": "Logged in as me@example.com"}],
             "final_metrics": {"total_prompt_tokens": 1000, "total_completion_tokens": 10,
                               "total_cached_tokens": 0}}))
        return RunResult(status, 42.0, [], 0, check_outputs(workspace, slugs), [])

    def started(self):
        return [c for c in self.docker_calls if c[:2] == ["docker", "run"]]

    def removed(self):
        return [c for c in self.docker_calls if c[:3] == ["docker", "rm", "-f"]]


def _run(repo, *extra):
    return main(["runner", "run", "--model", "swe-2-1-medium", "--repo-root", str(repo), *extra])


def test_cli_happy_path_collects_into_agent_eval(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    assert _run(repo, "--targets", "ring", "--cap-hours", "1") == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["exit_status"] == "complete" and run["infra_retries"] == 0
    assert run["targets"] == {"ring": {"status": "ok", "detail": "16-bit RGB 4x3", "skipped_intermediates": []}}
    assert run["dataset"] == {"repo": "akoniti/astrobench", "revision": "rev42"}
    assert run["devin_version"] == "3000.16.11" and run["image"] == "astrobench-devin:latest"
    assert run["usage"]["input_tokens"] == 1000
    assert h.slugs_seen == ["ring"] and h.cap == 3600
    ws = h.workspaces[0]
    assert ws.parent == repo / "runs"
    instruction = (ws / "instruction.md").read_text()
    assert "`ring`" in instruction and "`eagle`" not in instruction
    assert (ws / "data.md").read_text() == DATA_MD
    assert len(h.started()) == 1 and len(h.removed()) == 1
    assert "@example.com" not in (repo / "agent_eval" / "swe-2-1-medium" / "log" / "transcript.json").read_text()


def test_cli_retries_infra_error_once(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["infra_error", "complete"], png_writer)
    assert _run(repo) == 0
    assert len(h.workspaces) == 2 and h.workspaces[0] != h.workspaces[1]
    assert len(h.started()) == 2 and len(h.removed()) == 2
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["infra_retries"] == 1 and run["exit_status"] == "complete"
    assert h.slugs_seen == ["eagle", "ring"]


def test_cli_keeps_first_workspace_and_records_it_on_retry(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["infra_error", "complete"], png_writer)
    assert _run(repo) == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    first = h.workspaces[0]
    assert first.is_dir()
    assert run["workspace"] == h.workspaces[1].name
    assert [p["workspace"] for p in run["previous_attempts"]] == [first.name]
    assert run["previous_attempts"][0]["path"] == str(first)
    assert run["previous_attempts"][0]["exit_status"] == "infra_error"


def test_cli_does_not_retry_exhausted_rate_limits(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["rate_limit_exhausted"], png_writer)
    assert _run(repo) == 1
    assert len(h.workspaces) == 1
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["exit_status"] == "rate_limit_exhausted" and run["infra_retries"] == 0
    assert run["previous_attempts"] == []


@pytest.mark.parametrize("transcript", ['{"steps": [', "[]", '{"final_metrics": {"total_prompt_tokens": "x"}}'])
def test_cli_collects_even_if_usage_is_unparseable(repo, monkeypatch, png_writer, transcript):
    Harness(monkeypatch, ["complete"], png_writer, transcript=transcript)
    assert _run(repo) == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["usage"]["input_tokens"] == 0 and run["usage_error"]
    assert run["targets"]["ring"]["status"] == "ok"


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_cli_removes_container_on_sigterm_and_sighup(repo, monkeypatch, png_writer, sig):
    h = Harness(monkeypatch, [], png_writer)
    before = signal.getsignal(sig)

    def killed(*a, **k):
        os.kill(os.getpid(), sig)
        raise AssertionError("signal handler did not raise")

    monkeypatch.setattr(commands, "run_model", killed)
    with pytest.raises(SystemExit):
        _run(repo)
    assert len(h.removed()) == 1
    assert signal.getsignal(sig) == before


def test_cli_prints_container_name_and_cleanup_hint(repo, monkeypatch, png_writer, capsys):
    h = Harness(monkeypatch, ["complete"], png_writer)
    _run(repo)
    name = h.started()[0][h.started()[0].index("--name") + 1]
    assert f"docker rm -f {name}" in capsys.readouterr().out


def test_cli_refuses_reserved_and_invalid_model_slugs(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    (repo / "agent_eval" / "models.toml").write_text(
        '[models.runner]\ndevin_model = "x"\nprice_in_per_mtok = 0\nprice_cached_per_mtok = 0\n'
        'price_out_per_mtok = 0\n')
    assert main(["runner", "run", "--model", "runner", "--repo-root", str(repo), "--overwrite"]) == 2
    assert h.docker_calls == []


def test_cli_overwrite_refuses_a_file_in_place_of_the_result_dir(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    (repo / "agent_eval" / "swe-2-1-medium").write_text("not a result dir")
    assert _run(repo, "--overwrite") == 2
    assert h.docker_calls == [] and (repo / "agent_eval" / "swe-2-1-medium").is_file()


def _collect(repo, ws, *extra):
    return main(["runner", "collect", "--model", "swe-2-1-medium", "--workspace", str(ws),
                 "--repo-root", str(repo), *extra])


def _workspace(repo, png_writer, name="swe-2-1-medium-20261202-230000"):
    ws = repo / "runs" / name
    (ws / "output").mkdir(parents=True)
    (ws / "instruction.md").write_text("# T\n- `ring` — Ring Nebula (M57)\n")
    (ws / "data.md").write_text(DATA_MD)
    png_writer(ws / "output" / "ring" / "final.png")
    (ws / ".astrobench").mkdir()
    (ws / ".astrobench" / "transcript.json").write_text('{"final_metrics": {"total_prompt_tokens": 7}}')
    return ws


def test_cli_collect_recollects_a_workspace(repo, png_writer):
    ws = _workspace(repo, png_writer)
    assert _collect(repo, ws) == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["exit_status"] == "recollected" and run["workspace"] == ws.name
    assert run["targets"] == {"ring": {"status": "ok", "detail": "16-bit RGB 4x3", "skipped_intermediates": []}}
    assert run["usage"]["input_tokens"] == 7
    assert run["dataset"] == {"repo": "akoniti/astrobench", "revision": "rev42"}
    assert (repo / "agent_eval" / "swe-2-1-medium" / "ring" / "final.png").is_file()


def test_cli_collect_keeps_run_facts_from_existing_run_json(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer, transcript="{broken")
    assert _run(repo, "--targets", "ring") == 0
    dest = repo / "agent_eval" / "swe-2-1-medium"
    before = json.loads((dest / "run.json").read_text())
    log_before = (dest / "log" / "stdout.txt").read_text()
    ws = h.workspaces[0]
    (ws / ".astrobench" / "transcript.json").write_text('{"final_metrics": {"total_prompt_tokens": 9}}')

    assert _collect(repo, ws) == 2  # result exists; needs --overwrite
    assert _collect(repo, ws, "--overwrite") == 0
    run = json.loads((dest / "run.json").read_text())
    assert run["exit_status"] == "complete" and run["usage"]["input_tokens"] == 9 and "usage_error" not in run
    for key in ("started_at", "ended_at", "devin_version", "active_s", "nudges", "attempts", "infra_retries"):
        assert run[key] == before[key], key
    assert list(run["targets"]) == ["ring"]
    assert (dest / "log" / "stdout.txt").read_text() == log_before


def test_cli_collect_ignores_run_json_of_another_workspace(repo, monkeypatch, png_writer):
    Harness(monkeypatch, ["complete"], png_writer)
    assert _run(repo, "--targets", "ring") == 0
    ws = _workspace(repo, png_writer, name="swe-2-1-medium-other")
    assert _collect(repo, ws, "--overwrite") == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["exit_status"] == "recollected" and run["workspace"] == "swe-2-1-medium-other"


def test_cli_collect_requires_existing_workspace(repo, tmp_path):
    assert _collect(repo, tmp_path / "nope") == 2


def test_cli_gives_up_after_second_infra_error(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["infra_error", "infra_error"], png_writer)
    assert _run(repo) == 1
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["infra_retries"] == 1 and run["exit_status"] == "infra_error"
    assert len(h.workspaces) == 2


def test_cli_does_not_retry_model_failures(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["incomplete"], png_writer)
    assert _run(repo) == 0
    assert len(h.workspaces) == 1


def test_cli_refuses_existing_result_before_starting(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    (repo / "agent_eval" / "swe-2-1-medium").mkdir()
    assert _run(repo) == 2
    assert h.docker_calls == [] and h.workspaces == []


def test_cli_overwrite_replaces_existing_result(repo, monkeypatch, png_writer):
    Harness(monkeypatch, ["complete"], png_writer)
    (repo / "agent_eval" / "swe-2-1-medium").mkdir()
    assert _run(repo, "--overwrite") == 0
    assert (repo / "agent_eval" / "swe-2-1-medium" / "run.json").is_file()


def test_cli_rejects_unknown_model_and_target(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, [], png_writer)
    assert main(["runner", "run", "--model", "nope", "--repo-root", str(repo)]) == 2
    assert _run(repo, "--targets", "ring,andromeda") == 2
    assert h.docker_calls == []


def test_cli_requires_rendered_data_md(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, [], png_writer)
    (repo / "agent_eval" / "data.rendered.md").unlink()
    assert _run(repo) == 2
    assert h.docker_calls == []


def test_cli_requires_targets_toml(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, [], png_writer)
    (repo / "data" / "targets.toml").unlink()
    assert _run(repo) == 2
    assert h.docker_calls == []


def test_cli_custom_runs_root(repo, monkeypatch, png_writer, tmp_path_factory):
    h = Harness(monkeypatch, ["complete"], png_writer)
    root = tmp_path_factory.mktemp("elsewhere")
    assert _run(repo, "--runs-root", str(root)) == 0
    assert h.workspaces[0].parent == root


def test_cli_stops_container_when_run_crashes(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, [], png_writer)

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(commands, "run_model", boom)
    with pytest.raises(KeyboardInterrupt):
        _run(repo)
    assert len(h.removed()) == 1


def test_cli_prepares_export_dir_in_container(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    _run(repo)
    mkdirs = [c for c in h.docker_calls if c[:2] == ["docker", "exec"] and "mkdir" in c]
    assert mkdirs and mkdirs[0][-1] == "/workspace/.astrobench"
    name = h.started()[0][h.started()[0].index("--name") + 1]
    assert name.startswith("astrobench-swe-2-1-medium-")


# --- Antigravity CLI (agy) models ---

AGY_TURN = (Path(__file__).resolve().parents[1] / "fixtures" / "agy" / "turn1.jsonl").read_text()


class AgyHarness(Harness):
    """Like Harness, but the fake run leaves an agy turn stream (no transcript) as the real loop would."""

    def __init__(self, monkeypatch, statuses, png_writer):
        super().__init__(monkeypatch, statuses, png_writer)
        self.version_cmds = []
        monkeypatch.setattr(commands, "_cli_version",
                            lambda name, version_cmd: self.version_cmds.append(version_cmd) or "1.5.24")

    def fake_run_model(self, model, workspace, executor, slugs, safety_cap_s):
        from astrobench.runner import agy
        from astrobench.runner.loop import ExecResult

        self.executor = executor
        self.workspaces.append(workspace)
        status = self.statuses.pop(0)
        if status == "complete":
            for s in slugs:
                self.png_writer(workspace / "output" / s / "final.png")
        cmd = agy.initial_cmd(model, (workspace / "instruction.md").read_text())
        agy.record_turn(workspace, cmd, ExecResult(0, AGY_TURN, "", 42.0))
        return RunResult(status, 42.0, [], 0, check_outputs(workspace, slugs), [])


def _run_agy(repo, *extra):
    return main(["runner", "run", "--model", "gemini-4-neon-medium", "--repo-root", str(repo), *extra])


def test_cli_runs_an_agy_model(repo, monkeypatch, png_writer):
    h = AgyHarness(monkeypatch, ["complete"], png_writer)
    assert _run_agy(repo, "--targets", "ring") == 0
    start = h.started()[0]
    assert start[-1] == "astrobench-agy:latest"
    assert "astrobench-agy-creds:/home/agent/.agy-auth:ro" in start
    assert h.version_cmds == [("agy", "--version")] and h.executor.process_name == "agy"
    dest = repo / "agent_eval" / "gemini-4-neon-medium"
    run = json.loads((dest / "run.json").read_text())
    assert run["harness"] == "antigravity-cli" and run["cli_version"] == "1.5.24"
    assert run["cli_model"] == "gemini-4-neon-medium" and "devin_version" not in run
    assert run["est_cost_usd"] is None and run["image"] == "astrobench-agy:latest"
    assert run["usage"] == {"input_tokens": 6488 + 22584, "output_tokens": 277, "cached_tokens": 22584,
                            "credits": None}
    assert "usage_error" not in run
    transcript = json.loads((dest / "log" / "transcript.json").read_text())
    assert transcript["agent"] == {"name": "antigravity-cli", "version": "1.5.24",
                                   "model_name": "gemini-4-neon-medium"}
    assert transcript["steps"][0]["source"] == "user" and "`ring`" in transcript["steps"][0]["message"]


def test_cli_agy_image_override(repo, monkeypatch, png_writer):
    h = AgyHarness(monkeypatch, ["complete"], png_writer)
    assert _run_agy(repo, "--image", "my-agy:dev") == 0
    assert h.started()[0][-1] == "my-agy:dev"


def test_cli_devin_model_still_uses_devin_image_and_creds(repo, monkeypatch, png_writer):
    h = Harness(monkeypatch, ["complete"], png_writer)
    assert _run(repo) == 0
    start = h.started()[0]
    assert start[-1] == "astrobench-devin:latest" and "astrobench-devin-creds:/home/agent/.devin-auth:ro" in start
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert run["harness"] == "devin-cli" and run["devin_version"] == run["cli_version"] == "3000.16.11"


def test_cli_collect_rebuilds_agy_transcript_from_stream(repo, monkeypatch, png_writer):
    h = AgyHarness(monkeypatch, ["complete"], png_writer)
    assert _run_agy(repo, "--targets", "ring") == 0
    ws = h.workspaces[0]
    from astrobench.runner import agy

    agy.transcript_path(ws).unlink()
    assert main(["runner", "collect", "--model", "gemini-4-neon-medium", "--workspace", str(ws),
                 "--repo-root", str(repo), "--overwrite"]) == 0
    dest = repo / "agent_eval" / "gemini-4-neon-medium"
    run = json.loads((dest / "run.json").read_text())
    assert run["exit_status"] == "complete" and run["usage"]["output_tokens"] == 277
    assert json.loads((dest / "log" / "transcript.json").read_text())["agent"]["version"] == "1.5.24"


def test_cli_agy_transcript_failure_is_recorded_and_run_still_collected(repo, monkeypatch, png_writer, capsys):
    import dataclasses

    from astrobench.runner import agy
    from astrobench.runner.harness import AGY

    h = AgyHarness(monkeypatch, ["complete"], png_writer)

    def broken(ws, model, version):
        raise OSError("disk full")

    monkeypatch.setattr(commands, "harness_for", lambda model: dataclasses.replace(AGY, finalize=broken))
    assert _run_agy(repo, "--targets", "ring") == 0
    run = json.loads((repo / "agent_eval" / "gemini-4-neon-medium" / "run.json").read_text())
    assert run["transcript_error"] == "transcript conversion failed: OSError: disk full"
    assert run["usage_error"] and run["targets"]["ring"]["status"] == "ok"
    assert "transcript conversion failed" in capsys.readouterr().err
    # the runner-owned stream survives, so a re-collect rebuilds the transcript
    monkeypatch.undo()
    assert agy.stream_path(h.workspaces[0]).is_file()
    assert main(["runner", "collect", "--model", "gemini-4-neon-medium", "--workspace", str(h.workspaces[0]),
                 "--repo-root", str(repo), "--overwrite"]) == 0
    run = json.loads((repo / "agent_eval" / "gemini-4-neon-medium" / "run.json").read_text())
    assert "transcript_error" not in run and "usage_error" not in run and run["usage"]["output_tokens"] == 277


def test_cli_records_turn_record_errors_in_run_json(repo, monkeypatch, png_writer):
    h = AgyHarness(monkeypatch, ["complete"], png_writer)
    inner = h.fake_run_model

    def with_errors(*a, **k):
        r = inner(*a, **k)
        r.record_errors.append("turn 1: OSError: boom")
        return r

    monkeypatch.setattr(commands, "run_model", with_errors)
    assert _run_agy(repo) == 0
    run = json.loads((repo / "agent_eval" / "gemini-4-neon-medium" / "run.json").read_text())
    assert run["record_errors"] == ["turn 1: OSError: boom"]


def test_cli_warns_when_agy_version_differs(repo, monkeypatch, png_writer, capsys):
    AgyHarness(monkeypatch, ["complete"], png_writer)
    monkeypatch.setattr(commands, "_cli_version", lambda name, version_cmd: "1.6.0")
    assert _run_agy(repo) == 0
    assert "agy version '1.6.0' differs from the checked '1.5.25'" in capsys.readouterr().err


def test_cli_devin_run_json_has_no_new_error_keys(repo, monkeypatch, png_writer, capsys):
    Harness(monkeypatch, ["complete"], png_writer)
    assert _run(repo) == 0
    run = json.loads((repo / "agent_eval" / "swe-2-1-medium" / "run.json").read_text())
    assert not {"record_errors", "transcript_error"} & set(run)
    assert "differs from the checked" not in capsys.readouterr().err


def test_cli_any_transcript_conversion_bug_is_recorded_not_raised(repo, monkeypatch, png_writer):
    import dataclasses

    from astrobench.runner.harness import AGY

    AgyHarness(monkeypatch, ["complete"], png_writer)

    def buggy(ws, model, version):
        raise TypeError("unhashable type: 'list'")

    monkeypatch.setattr(commands, "harness_for", lambda model: dataclasses.replace(AGY, finalize=buggy))
    assert _run_agy(repo, "--targets", "ring") == 0
    run = json.loads((repo / "agent_eval" / "gemini-4-neon-medium" / "run.json").read_text())
    assert run["transcript_error"] == "transcript conversion failed: TypeError: unhashable type: 'list'"
