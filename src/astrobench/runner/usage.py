"""Token usage from the run's ATIF-v1.7 transcript (Devin export or converted agy stream), and estimated cost."""
import json
from dataclasses import dataclass
from pathlib import Path

from astrobench.runner.models import ModelSpec


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # total prompt tokens, cached included
    output_tokens: int
    cached_tokens: int
    credits: float | None = None  # the export has no credits field


def parse_usage(export_path: Path) -> Usage:
    """Raises OSError / ValueError (incl. json.JSONDecodeError) / TypeError on an unusable export."""
    doc = json.loads(Path(export_path).read_text())
    if not isinstance(doc, dict):
        raise ValueError(f"export is a JSON {type(doc).__name__}, not an object")
    m = doc.get("final_metrics") or {}
    if not isinstance(m, dict):
        raise ValueError("final_metrics is not an object")
    return Usage(
        input_tokens=int(m.get("total_prompt_tokens") or 0),
        output_tokens=int(m.get("total_completion_tokens") or 0),
        cached_tokens=int(m.get("total_cached_tokens") or 0),
        credits=None,
    )


def load_usage(export_path: Path) -> tuple[Usage, str | None]:
    """Like parse_usage, but never raises: a missing, half-written or malformed export gives zero
    usage plus a description of the problem (recorded as run.json `usage_error`)."""
    try:
        return parse_usage(export_path), None
    except FileNotFoundError:
        return Usage(0, 0, 0), f"transcript export not found: {Path(export_path).name}"
    except (OSError, ValueError, TypeError) as e:
        return Usage(0, 0, 0), f"unreadable transcript export: {type(e).__name__}: {e}"


def estimate_cost(usage: Usage, model: ModelSpec) -> float | None:
    """USD estimate from token counts; None when the model has no prices (e.g. not billed per token)."""
    prices = (model.price_in_per_mtok, model.price_cached_per_mtok, model.price_out_per_mtok)
    if any(p is None for p in prices):
        return None
    uncached = max(usage.input_tokens - usage.cached_tokens, 0)
    usd = (uncached * model.price_in_per_mtok
           + usage.cached_tokens * model.price_cached_per_mtok
           + usage.output_tokens * model.price_out_per_mtok) / 1_000_000
    return round(usd, 2)
