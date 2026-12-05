"""Docker command builders. The container sees only the run workspace and the read-only creds volume."""
from pathlib import Path

from astrobench.runner.devin import CONTAINER_WORKSPACE
from astrobench.runner.devin import CREDS_MOUNT, CREDS_VOLUME, DEFAULT_IMAGE  # noqa: F401  (Devin defaults)


def start_container_cmd(name: str, image: str, workspace: Path, creds_volume: str = CREDS_VOLUME,
                        cpus: int = 8, memory_gb: int = 32, creds_mount: str = CREDS_MOUNT) -> list[str]:
    return [
        "docker", "run", "-d", "--name", name, "--label", "project=astrobench",
        "--cpus", str(cpus), "--memory", f"{memory_gb}g",
        "-v", f"{Path(workspace).resolve()}:{CONTAINER_WORKSPACE}",
        "-v", f"{creds_volume}:{creds_mount}:ro",
        image,
    ]


def exec_cmd(name: str, inner: list[str]) -> list[str]:
    """`docker exec` without -i, so the command's stdin is closed (the CLI can't prompt for login)."""
    return ["docker", "exec", "-w", CONTAINER_WORKSPACE, name, *inner]


def running_cmd(name: str) -> list[str]:
    """Prints `true` while the container runs; fails (`No such object`) once it is gone."""
    return ["docker", "inspect", "-f", "{{.State.Running}}", name]


def stop_container_cmd(name: str) -> list[str]:
    return ["docker", "rm", "-f", name]
