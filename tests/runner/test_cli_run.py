import json
import shutil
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

    def __init__(self, monkeypatch, statuses, png_writer):
        self.docker_calls: list[list[str]] = []
        self.workspaces: list[Path] = []
        self.statuses = list(statuses)
        self.slugs_seen = None
        t0 = datetime(2026, 12, 2, 23, 0, 0, tzinfo=timezone.utc)
        self.ticks = (t0 + timedelta(minutes=i) for i in range(100))
        monkeypatch.setattr(commands, "_docker", lambda cmd, check=True: self.docker_calls.append(cmd))
        monkeypatch.setattr(commands, "_devin_version", lambda name: "3000.16.11")
        monkeypatch.setattr(commands, "_now", lambda: next(self.ticks))
        monkeypatch.setattr(commands, "check_free_space", lambda path, min_free_gb=50: None)
        monkeypatch.setattr(commands, "run_model", self.fake_run_model)
        self.png_writer = png_writer

    def fake_run_model(self, model, workspace, executor, slugs, safety_cap_s):
        self.workspaces.append(workspace)
        self.slugs_seen = slugs
        self.cap = safety_cap_s
        status = self.statuses.pop(0)
        if status == "complete":
            for s in slugs:
                self.png_writer(workspace / "output" / s / "final.png")
        (workspace / ".astrobench").mkdir(exist_ok=True)
        (workspace / ".astrobench" / "transcript.json").write_text(json.dumps(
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
