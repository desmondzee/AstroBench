import json
import re
from pathlib import Path

import pytest

from astrobench.runner.devin import EXPORT_PATH, ModelSpec, initial_cmd, load_models, resume_cmd
from astrobench.runner.outputs import nudge_text

REPO = Path(__file__).resolve().parents[2]
SPEC = ModelSpec("m", "claude-opus-5-5-medium", (), 4.0, 0.2, 20.0)
COMMON = ["--permission-mode", "dangerous", "--respect-workspace-trust", "false",
          "--process-model", "in-process", "--export", EXPORT_PATH]


def test_export_path_is_inside_workspace():
    assert EXPORT_PATH == "/workspace/.astrobench/transcript.json"


def test_initial_cmd_is_exact_spike_form():
    assert initial_cmd(SPEC) == ["devin", "--model", "claude-opus-5-5-medium", *COMMON,
                                 "--prompt-file", "instruction.md", "-p"]


def test_initial_cmd_places_extra_args_after_model():
    c = initial_cmd(ModelSpec("m", "x", ("--foo", "bar"), 1, 0, 1))
    assert c[:5] == ["devin", "--model", "x", "--foo", "bar"]


def test_resume_cmd_continues_session_with_nudge():
    nudge = nudge_text([("output/m82/final.png", None)])
    c = resume_cmd(SPEC, nudge)
    assert c == ["devin", "--model", "claude-opus-5-5-medium", *COMMON, "-c", "-p", nudge]
    assert "--prompt-file" not in c


def test_resume_cmd_carries_nudge_verbatim():
    nudge = nudge_text([("output/m82/final.png", None)])
    assert "Still missing:\noutput/m82/final.png" in " ".join(resume_cmd(SPEC, nudge))


def test_load_models_reads_toml(tmp_path):
    p = tmp_path / "models.toml"
    p.write_text('[models.a]\ndevin_model = "a-uid"\nprice_in_per_mtok = 4\n'
                 'price_cached_per_mtok = 0.2\nprice_out_per_mtok = 20\n')
    m = load_models(p)["a"]
    assert m == ModelSpec("a", "a-uid", (), 4.0, 0.2, 20.0)


ROUND_1 = {"claude-opus-5-5-medium", "gpt-6-2-sol-medium", "gemini-4-carbon-medium", "kimi-k3-1-pro-medium",
           "claude-fable-5-2-medium", "gpt-6-2-astra-medium", "grok-4-7-medium"}
SMOKE = "swe-2-1-medium"
AGY = {"gemini-4-neon-medium"}  # Antigravity CLI entries (tests/runner/test_agy.py)


def _snapshot_prices(cost_summary: str | None) -> tuple[float, float, float]:
    """'$4 / 1M Input · $0.2 / 1M Cached input · $20 / 1M Output' -> (4, 0.2, 20); None/Free -> zeros."""
    if not cost_summary or cost_summary.strip().lower() == "free":
        return (0.0, 0.0, 0.0)
    prices = {}
    for part in cost_summary.split("·"):
        m = re.fullmatch(r"\s*\$([\d.]+) / 1M (Input|Cached input|Output)\s*", part)
        if m:
            prices[m.group(2)] = float(m.group(1))
    return (prices["Input"], prices["Cached input"], prices["Output"])


def test_load_models_reads_repo_registry():
    models = load_models(REPO / "agent_eval" / "models.toml")
    snapshot = json.loads((REPO / "agent_eval" / "models.snapshot.json").read_text())
    variants = {v["model_uid"]: v for f in snapshot["families"] for v in f["variants"]}
    devin_models = {slug: spec for slug, spec in models.items() if spec.harness == "devin"}
    assert set(devin_models) == ROUND_1 | {SMOKE}
    assert set(models) - set(devin_models) == AGY
    for spec in devin_models.values():
        assert spec.devin_model in variants, spec.devin_model
        assert spec.slug == spec.devin_model
        assert spec.extra_args == ()
        prices = (spec.price_in_per_mtok, spec.price_cached_per_mtok, spec.price_out_per_mtok)
        assert prices == _snapshot_prices(variants[spec.devin_model].get("cost_summary")), spec.slug
    opus = models["claude-opus-5-5-medium"]
    assert (opus.price_in_per_mtok, opus.price_cached_per_mtok, opus.price_out_per_mtok) == (4, 0.2, 20)
    swe = models["swe-2-1-medium"]
    assert (swe.price_in_per_mtok, swe.price_cached_per_mtok, swe.price_out_per_mtok) == (0, 0, 0)


@pytest.mark.parametrize("slug", ["runner", "Bad_Slug", "-x", "instruction.md", "a/b", ".."])
def test_load_models_rejects_reserved_or_invalid_slugs(tmp_path, slug):
    p = tmp_path / "models.toml"
    p.write_text(f'[models."{slug}"]\ndevin_model = "a"\nprice_in_per_mtok = 4\n'
                 'price_cached_per_mtok = 0.2\nprice_out_per_mtok = 20\n')
    with pytest.raises(ValueError, match="model slug"):
        load_models(p)
