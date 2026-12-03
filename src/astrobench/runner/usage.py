"""Token usage from Devin's ATIF-v1.7 export, and estimated API cost."""
import json
from dataclasses import dataclass
from pathlib import Path

from astrobench.runner.devin import ModelSpec


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # total prompt tokens, cached included
    output_tokens: int
    cached_tokens: int
    credits: float | None = None  # the export has no credits field


def parse_usage(export_path: Path) -> Usage:
    doc = json.loads(Path(export_path).read_text())
    m = doc.get("final_metrics") or {}
    return Usage(
        input_tokens=int(m.get("total_prompt_tokens") or 0),
        output_tokens=int(m.get("total_completion_tokens") or 0),
        cached_tokens=int(m.get("total_cached_tokens") or 0),
        credits=None,
    )


def estimate_cost(usage: Usage, model: ModelSpec) -> float:
    uncached = max(usage.input_tokens - usage.cached_tokens, 0)
    usd = (uncached * model.price_in_per_mtok
           + usage.cached_tokens * model.price_cached_per_mtok
           + usage.output_tokens * model.price_out_per_mtok) / 1_000_000
    return round(usd, 2)
