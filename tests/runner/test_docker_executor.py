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
