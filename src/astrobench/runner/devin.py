"""Model registry and Devin CLI command builders (flags confirmed in the Task 1 spike)."""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONTAINER_WORKSPACE = "/workspace"
EXPORT_PATH = "/workspace/.astrobench/transcript.json"

# Results go to agent_eval/<slug>/, so a slug must be a plain lowercase name and must not collide
# with the non-model entries there.
MODEL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
RESERVED_SLUGS = frozenset({"runner"})


def validate_model_slug(slug: str) -> None:
    if not MODEL_SLUG_RE.match(slug) or slug in RESERVED_SLUGS:
        raise ValueError(f"invalid model slug {slug!r}: must match {MODEL_SLUG_RE.pattern} "
                         f"and not be one of {sorted(RESERVED_SLUGS)}")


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
    for slug in doc.get("models", {}):
        validate_model_slug(slug)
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
