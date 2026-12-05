"""Executor that runs the agent CLI command inside a long-lived container via `docker exec`."""
import subprocess
import time
from typing import Callable

from astrobench.runner.devin import PROCESS_NAME as DEVIN_PROCESS
from astrobench.runner.devin import VERSION_CMD as DEVIN_VERSION_CMD
from astrobench.runner.docker import exec_cmd, running_cmd
from astrobench.runner.turns import ExecResult


def _text(v: str | bytes | None) -> str:
    if v is None:
        return ""
    return v.decode(errors="replace") if isinstance(v, bytes) else v


class DockerExecutor:
    def __init__(self, container: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 clock: Callable[[], float] = time.monotonic, process_name: str = DEVIN_PROCESS):
        self.container = container
        self.process_name = process_name  # killed inside the container on timeout
        self._run = runner
        self._clock = clock

    def run(self, inner_cmd: list[str], timeout_s: float) -> ExecResult:
        # Capture bytes and decode leniently: CLI/agent output is not guaranteed to be valid UTF-8.
        start = self._clock()
        try:
            p = self._run(exec_cmd(self.container, inner_cmd), capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=timeout_s)
        except subprocess.TimeoutExpired as e:
            # Killing `docker exec` does not stop the process inside the container.
            self._run(exec_cmd(self.container, ["pkill", "-f", self.process_name]), capture_output=True,
                      stdin=subprocess.DEVNULL)
            return ExecResult(-1, _text(e.stdout), _text(e.stderr), self._clock() - start, True)
        elapsed = self._clock() - start
        alive = p.returncode == 0 or self.is_running()
        return ExecResult(p.returncode, _text(p.stdout), _text(p.stderr), elapsed, False, alive)

    def is_running(self) -> bool:
        try:
            p = self._run(running_cmd(self.container), capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        except subprocess.TimeoutExpired:
            return True  # docker is slow, not proof the container is gone
        return p.returncode == 0 and _text(p.stdout).strip() == "true"


def cli_version(container: str, version_cmd: tuple[str, ...] | list[str] = DEVIN_VERSION_CMD,
                runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str | None:
    p = runner(exec_cmd(container, list(version_cmd)), capture_output=True,
               stdin=subprocess.DEVNULL, timeout=60)
    return _text(p.stdout).strip() or None if p.returncode == 0 else None


def devin_version(container: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str | None:
    return cli_version(container, DEVIN_VERSION_CMD, runner=runner)
