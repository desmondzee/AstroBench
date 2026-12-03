import subprocess
from types import SimpleNamespace

from astrobench.runner.docker_executor import DockerExecutor, devin_version


class FakeRun:
    def __init__(self, behaviours):
        self.behaviours = list(behaviours)
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        b = self.behaviours.pop(0)
        if isinstance(b, BaseException):
            raise b
        return b


def clock(*ticks):
    it = iter(ticks)
    return lambda: next(it)


def test_run_wraps_with_docker_exec_and_closes_stdin():
    fake = FakeRun([SimpleNamespace(returncode=0, stdout="out", stderr="err")])
    r = DockerExecutor("c1", runner=fake, clock=clock(10.0, 25.5)).run(["devin", "-p"], timeout_s=99)
    cmd, kw = fake.calls[0]
    assert cmd == ["docker", "exec", "-w", "/workspace", "c1", "devin", "-p"]
    assert kw["timeout"] == 99 and kw["stdin"] == subprocess.DEVNULL and kw["capture_output"]
    assert (r.exit_code, r.stdout, r.stderr, r.elapsed_s, r.timed_out) == (0, "out", "err", 15.5, False)


def test_timeout_maps_to_timed_out_and_kills_devin():
    exc = subprocess.TimeoutExpired(["docker"], 5, output=b"partial", stderr=None)
    fake = FakeRun([exc, SimpleNamespace(returncode=0, stdout="", stderr="")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 5.0)).run(["devin"], timeout_s=5)
    assert r.timed_out and r.stdout == "partial" and r.stderr == "" and r.elapsed_s == 5.0
    assert fake.calls[1][0] == ["docker", "exec", "-w", "/workspace", "c1", "pkill", "-f", "devin"]


def test_devin_version():
    fake = FakeRun([SimpleNamespace(returncode=0, stdout="3000.16.11\n", stderr="")])
    assert devin_version("c1", runner=fake) == "3000.16.11"
    assert fake.calls[0][0] == ["docker", "exec", "-w", "/workspace", "c1", "devin", "--version"]
    assert devin_version("c1", runner=FakeRun([SimpleNamespace(returncode=1, stdout="", stderr="x")])) is None


def test_run_decodes_invalid_utf8_with_replacement():
    fake = FakeRun([SimpleNamespace(returncode=0, stdout=b"ok \xff\xfe done", stderr=b"\xc3(")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 1.0)).run(["devin"], timeout_s=5)
    assert r.stdout == "ok �� done" and r.stderr == "�("
    assert not fake.calls[0][1].get("text")


def test_timeout_decodes_invalid_utf8_with_replacement():
    exc = subprocess.TimeoutExpired(["docker"], 5, output=b"\xff", stderr=b"\xfe")
    fake = FakeRun([exc, SimpleNamespace(returncode=0, stdout=b"", stderr=b"")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 5.0)).run(["devin"], timeout_s=5)
    assert r.stdout == "�" and r.stderr == "�"


def test_failed_turn_checks_container_is_still_running():
    fake = FakeRun([SimpleNamespace(returncode=137, stdout=b"", stderr=b""),
                    SimpleNamespace(returncode=0, stdout=b"false\n", stderr=b"")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 1.0)).run(["devin"], timeout_s=5)
    assert fake.calls[1][0] == ["docker", "inspect", "-f", "{{.State.Running}}", "c1"]
    assert r.container_alive is False and r.exit_code == 137


def test_failed_turn_with_missing_container_is_not_alive():
    fake = FakeRun([SimpleNamespace(returncode=1, stdout=b"", stderr=b"Error: No such container"),
                    SimpleNamespace(returncode=1, stdout=b"", stderr=b"Error: No such object: c1")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 1.0)).run(["devin"], timeout_s=5)
    assert r.container_alive is False


def test_failed_turn_with_running_container_is_alive():
    fake = FakeRun([SimpleNamespace(returncode=2, stdout=b"", stderr=b"panic"),
                    SimpleNamespace(returncode=0, stdout=b"true\n", stderr=b"")])
    r = DockerExecutor("c1", runner=fake, clock=clock(0.0, 1.0)).run(["devin"], timeout_s=5)
    assert r.container_alive is True


def test_successful_turn_does_not_inspect():
    fake = FakeRun([SimpleNamespace(returncode=0, stdout=b"", stderr=b"")])
    DockerExecutor("c1", runner=fake, clock=clock(0.0, 1.0)).run(["devin"], timeout_s=5)
    assert len(fake.calls) == 1
