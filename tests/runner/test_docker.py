from astrobench.runner.docker import exec_cmd, start_container_cmd, stop_container_cmd


def _mounts(c):
    return [c[i + 1] for i, x in enumerate(c) if x == "-v"]


def test_start_container_never_mounts_the_repo(tmp_path):
    ws = tmp_path / "ws"
    c = start_container_cmd("n", "img", ws)
    assert _mounts(c) == [f"{ws.resolve()}:/workspace", "astrobench-devin-creds:/home/agent/.devin-auth:ro"]
    assert c[-1] == "img"


def test_start_container_exact_form(tmp_path):
    ws = tmp_path / "ws"
    assert start_container_cmd("n", "img", ws) == [
        "docker", "run", "-d", "--name", "n", "--label", "project=astrobench",
        "--cpus", "8", "--memory", "32g",
        "-v", f"{ws.resolve()}:/workspace",
        "-v", "astrobench-devin-creds:/home/agent/.devin-auth:ro",
        "img",
    ]


def test_start_container_creds_mount_is_read_only(tmp_path):
    c = start_container_cmd("n", "img", tmp_path, creds_volume="vol", cpus=4, memory_gb=8)
    assert _mounts(c)[1] == "vol:/home/agent/.devin-auth:ro"
    assert c[c.index("--cpus") + 1] == "4" and c[c.index("--memory") + 1] == "8g"


def test_start_container_workspace_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = start_container_cmd("n", "img", tmp_path.joinpath("ws").relative_to(tmp_path))
    assert _mounts(c)[0].startswith("/")


def test_exec_cmd_runs_in_workspace_without_stdin():
    c = exec_cmd("n", ["devin", "--version"])
    assert c == ["docker", "exec", "-w", "/workspace", "n", "devin", "--version"]
    assert "-i" not in c and "-it" not in c


def test_stop_container_cmd():
    assert stop_container_cmd("n") == ["docker", "rm", "-f", "n"]
