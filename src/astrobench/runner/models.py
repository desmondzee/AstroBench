"""Model registry (agent_eval/models.toml) and paths shared by every agent harness."""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONTAINER_WORKSPACE = "/workspace"
# Where the run's ATIF transcript lives (Devin exports it there; for agy the runner converts its stream).
EXPORT_PATH = "/workspace/.astrobench/transcript.json"

# Results go to agent_eval/<slug>/, so a slug must be a plain lowercase name and must not collide
# with the non-model entries there.
MODEL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
RESERVED_SLUGS = frozenset({"runner"})

HARNESSES = ("devin", "agy")
PRICE_KEYS = ("price_in_per_mtok", "price_cached_per_mtok", "price_out_per_mtok")


def validate_model_slug(slug: str) -> None:
    if not MODEL_SLUG_RE.match(slug) or slug in RESERVED_SLUGS:
        raise ValueError(f"invalid model slug {slug!r}: must match {MODEL_SLUG_RE.pattern} "
                         f"and not be one of {sorted(RESERVED_SLUGS)}")


@dataclass(frozen=True)
class ModelSpec:
    """One models.toml entry.

    `cli_model` is the id passed to the harness CLI's `--model`; for Devin entries it equals
    `devin_model` (kept for existing callers), for agy entries `devin_model` is None.
    Prices are USD per 1M tokens, or None when the entry is not billed per token.
    """
    slug: str
    devin_model: str | None
    extra_args: tuple[str, ...]
    price_in_per_mtok: float | None = None
    price_cached_per_mtok: float | None = None
    price_out_per_mtok: float | None = None
    harness: str = "devin"
    cli_model: str = ""

    def __post_init__(self):
        if not self.cli_model:
            object.__setattr__(self, "cli_model", self.devin_model or "")


def _price(entry: dict, key: str) -> float | None:
    v = entry.get(key)
    return None if v is None else float(v)


def _spec(slug: str, m: dict) -> ModelSpec:
    harness = m.get("harness", "devin")
    if harness not in HARNESSES:
        raise ValueError(f"models.toml [models.{slug}]: unknown harness {harness!r}; known: {', '.join(HARNESSES)}")
    key = "devin_model" if harness == "devin" else "cli_model"
    if not m.get(key):
        raise ValueError(f"models.toml [models.{slug}] needs {key} (harness {harness!r})")
    return ModelSpec(
        slug=slug,
        devin_model=m["devin_model"] if harness == "devin" else None,
        extra_args=tuple(m.get("extra_args", ())),
        price_in_per_mtok=_price(m, "price_in_per_mtok"),
        price_cached_per_mtok=_price(m, "price_cached_per_mtok"),
        price_out_per_mtok=_price(m, "price_out_per_mtok"),
        harness=harness,
        cli_model=m[key],
    )


def load_models(path: Path) -> dict[str, ModelSpec]:
    with open(path, "rb") as f:
        doc = tomllib.load(f)
    for slug in doc.get("models", {}):
        validate_model_slug(slug)
    return {slug: _spec(slug, m) for slug, m in doc.get("models", {}).items()}
