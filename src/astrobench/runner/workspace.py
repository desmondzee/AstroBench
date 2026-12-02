"""Render the agent instruction and create a fresh, isolated run workspace."""
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Protocol, Sequence


class TargetLike(Protocol):
    """Anything with a slug and a display name (e.g. astrobench.targets.Target)."""

    @property
    def slug(self) -> str: ...

    @property
    def name(self) -> str: ...


_PLACEHOLDER = re.compile(r"\{\{[A-Z0-9_]+\}\}")


def render_instruction(template: str, targets: Sequence[TargetLike]) -> str:
    target_list = "\n".join(f"- `{t.slug}` — {t.name}" for t in targets)
    out = template.replace("{{TARGET_COUNT}}", str(len(targets))).replace("{{TARGET_LIST}}", target_list)
    leftover = _PLACEHOLDER.findall(out)
    if leftover:
        raise ValueError(f"unfilled placeholders in instruction template: {sorted(set(leftover))}")
    return out


def make_workspace(runs_root: Path, model_slug: str, instruction: str, data_md: str, now: datetime) -> Path:
    """Create `runs_root/<model_slug>-<YYYYmmdd-HHMMSS>/` with instruction.md, data.md and an empty output/."""
    runs_root = Path(runs_root)
    runs_root.mkdir(parents=True, exist_ok=True)
    ws = runs_root / f"{model_slug}-{now:%Y%m%d-%H%M%S}"
    ws.mkdir()  # never reuse a workspace
    (ws / "instruction.md").write_text(instruction)
    (ws / "data.md").write_text(data_md)
    (ws / "output").mkdir()
    return ws


def check_free_space(path: Path, min_free_gb: int = 50) -> None:
    free_gb = shutil.disk_usage(path).free / 1024**3
    if free_gb < min_free_gb:
        raise RuntimeError(f"only {free_gb:.0f} GB free at {path}; need {min_free_gb}")
