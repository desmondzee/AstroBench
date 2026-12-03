"""Executor that runs the Devin command inside a long-lived container via `docker exec`."""
import subprocess
import time
from typing import Callable

from astrobench.runner.docker import exec_cmd
from astrobench.runner.loop import ExecResult


def _text(v: str | bytes | None) -> str:
    if v is None:
        return ""
    return v.decode(errors="replace") if isinstance(v, bytes) else v


class DockerExecutor:
    def __init__(self, container: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 clock: Callable[[], float] = time.monotonic):
        self.container = container
        self._run = runner
        self._clock = clock

    def run(self, inner_cmd: list[str], timeout_s: float) -> ExecResult:
        start = self._clock()
        try:
            p = self._run(exec_cmd(self.container, inner_cmd), capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=timeout_s)
        except subprocess.TimeoutExpired as e:
            # Killing `docker exec` does not stop the process inside the container.
            self._run(exec_cmd(self.container, ["pkill", "-f", "devin"]), capture_output=True, text=True,
                      stdin=subprocess.DEVNULL)
            return ExecResult(-1, _text(e.stdout), _text(e.stderr), self._clock() - start, True)
        return ExecResult(p.returncode, p.stdout or "", p.stderr or "", self._clock() - start, False)


def devin_version(container: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str | None:
    p = runner(exec_cmd(container, ["devin", "--version"]), capture_output=True, text=True,
               stdin=subprocess.DEVNULL, timeout=60)
    return p.stdout.strip() or None if p.returncode == 0 else None
