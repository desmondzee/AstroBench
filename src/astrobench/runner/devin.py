"""Model registry and Devin CLI command builders (flags confirmed in the Task 1 spike)."""
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONTAINER_WORKSPACE = "/workspace"
EXPORT_PATH = "/workspace/.astrobench/transcript.json"


@dataclass(frozen=True)
class ModelSpec:
    slug: str
    devin_model: str
    extra_args: tuple[str, ...]
    price_in_per_mtok: float
    price_cached_per_mtok: float
    price_out_per_mtok: float


def load_models(path: Path) -> dict[str, ModelSpec]:
    with open(path, "rb") as f:
        doc = tomllib.load(f)
    return {
        slug: ModelSpec(
            slug=slug,
            devin_model=m["devin_model"],
            extra_args=tuple(m.get("extra_args", ())),
            price_in_per_mtok=float(m["price_in_per_mtok"]),
            price_cached_per_mtok=float(m["price_cached_per_mtok"]),
            price_out_per_mtok=float(m["price_out_per_mtok"]),
        )
        for slug, m in doc.get("models", {}).items()
    }


def _base(model: ModelSpec) -> list[str]:
    return [
        "devin", "--model", model.devin_model, *model.extra_args,
        "--permission-mode", "dangerous",
        "--respect-workspace-trust", "false",
        "--process-model", "in-process",
        "--export", EXPORT_PATH,
    ]


def initial_cmd(model: ModelSpec) -> list[str]:
    return [*_base(model), "--prompt-file", "instruction.md", "-p"]


def resume_cmd(model: ModelSpec, nudge: str) -> list[str]:
    """Continue the most recent session in /workspace (`-c`) with one more non-interactive turn."""
    return [*_base(model), "-c", "-p", nudge]
