"""One agent turn as the loop sees it: what the executor returns and how a turn ended (shared by harnesses)."""
import re
from dataclasses import dataclass
from typing import Literal, Protocol

Kind = Literal["ok", "rate_limited", "auth_error", "container_gone", "crashed"]

# Matched only against the CLI's own error output, never the agent's text, so an agent that merely talks
# about quotas or photo credits is not mistaken for a rate limit.
RATE_LIMIT = re.compile(r"rate.?limit|quota|usage limit|insufficient credits|out of credits", re.IGNORECASE)
# `docker exec` against a removed or stopped container.
CONTAINER_GONE = re.compile(r"No such container|container \S+ is not running", re.IGNORECASE)


@dataclass(frozen=True)
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    elapsed_s: float
    timed_out: bool = False
    container_alive: bool = True  # False if the executor found the container gone after the turn


class Executor(Protocol):
    def run(self, inner_cmd: list[str], timeout_s: float) -> ExecResult: ...
