"""The agy image files: the entrypoint's credential overlay (run locally with bash, no Docker) and the Dockerfile."""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[2] / "agent_eval" / "runner"
ENTRYPOINT = RUNNER / "agy" / "entrypoint.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _run(tmp_path, *cmd):
    env = {**os.environ, "HOME": str(tmp_path / "home"), "AGY_AUTH_DIR": str(tmp_path / "auth")}
    return subprocess.run(["bash", str(ENTRYPOINT), *cmd], env=env, capture_output=True, text=True, check=True)


def _mode(p: Path) -> int:
    return stat.S_IMODE(p.lstat().st_mode)


def test_entrypoint_overlays_auth_volume_onto_home(tmp_path):
    auth = tmp_path / "auth"
    (auth / ".config" / "agy" / "nested").mkdir(parents=True)
    (auth / ".config" / "agy" / "token.json").write_text('{"t": 1}')
    (auth / ".config" / "agy" / "nested" / "state").write_text("s")
    (auth / ".agyrc").write_text("x")
    (auth / "link").symlink_to("/etc/passwd")
    for p in auth.rglob("*"):
        if not p.is_symlink():
            p.chmod(0o755 if p.is_dir() else 0o644)
    home = tmp_path / "home"
    home.mkdir()
    (home / "keep.txt").write_text("untouched")

    out = _run(tmp_path, "printf", "%s|%s", "ran", "args kept")
    assert out.stdout == "ran|args kept"
    assert (home / ".config" / "agy" / "token.json").read_text() == '{"t": 1}'
    assert (home / ".config" / "agy" / "nested" / "state").read_text() == "s"
    assert _mode(home / ".config" / "agy" / "token.json") == 0o600 and _mode(home / ".agyrc") == 0o600
    assert _mode(home / ".config") == 0o700 and _mode(home / ".config" / "agy" / "nested") == 0o700
    assert not (home / "link").exists() and (home / "keep.txt").read_text() == "untouched"


def test_entrypoint_without_auth_volume_just_runs_the_command(tmp_path):
    (tmp_path / "home").mkdir()
    assert _run(tmp_path, "echo", "hi").stdout == "hi\n"
    assert list((tmp_path / "home").iterdir()) == []


def test_dockerfile_matches_devin_base_and_installs_agy():
    agy = (RUNNER / "agy" / "Dockerfile").read_text()
    devin = (RUNNER / "Dockerfile").read_text()
    for line in devin.splitlines():
        if line.startswith(("FROM ", "RUN apt-get", " && apt-get", "RUN useradd", " && mkdir -p /workspace",
                            "USER ", "WORKDIR ", "ENTRYPOINT ", "CMD ", "COPY ")):
            assert line in agy.splitlines(), line
    assert "curl -fsSL https://antigravity.google/cli/install.sh | bash" in agy
    assert "&& agy --version" in agy and "PATH=/home/agent/.local/bin:" in agy
    assert "devin" not in "\n".join(ln for ln in agy.splitlines() if not ln.startswith("#")).lower()


GUARD = RUNNER / "agy" / "image-guard.sh"


def _guard(payload: dict) -> dict:
    import json
    out = subprocess.run(["sh", str(GUARD)], input=json.dumps(payload), capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@pytest.mark.parametrize("tool, args, decision", [
    ("generate_image", {"Prompt": "a nebula", "ImageName": "n"}, "deny"),
    ("invoke_subagent", {"Subagents": [{"Prompt": "x", "Role": "Image Generator", "TypeName": "image-generator"}]},
     "deny"),
    ("invoke_subagent", {"Subagents": [{"Prompt": "x", "Role": "Helper", "TypeName": "image-generator"}]}, "deny"),
    ("define_subagent", {"name": "image-maker", "description": "d", "system_prompt": "p"}, "deny"),
    ("invoke_subagent", {"Subagents": [{"Prompt": "stack the images", "Role": "Helper", "TypeName": "self"}]},
     "allow"),
    ("run_command", {"CommandLine": "echo generate_image"}, "allow"),
])
def test_image_guard_hook(tool, args, decision):
    payload = {"conversationId": "c", "hookEventName": "PreToolUse",
               "toolCall": {"id": "1", "name": tool, "args": args}, "modelName": "gemini-4-neon-medium"}
    assert _guard(payload)["decision"] == decision


def test_dockerfile_installs_image_guard_hook():
    import json
    docker = (RUNNER / "agy" / "Dockerfile").read_text()
    hooks = json.loads((RUNNER / "agy" / "hooks.json").read_text())
    entry = hooks["astrobench-image-guard"]["PreToolUse"][0]
    assert entry["hooks"][0]["command"] == "/usr/local/bin/astrobench-image-guard"
    assert "image-guard.sh /usr/local/bin/astrobench-image-guard" in docker
    assert "/home/agent/.gemini/config/hooks.json" in docker
