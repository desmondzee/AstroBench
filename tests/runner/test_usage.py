import json
from pathlib import Path

import pytest

from astrobench.runner.devin import ModelSpec
from astrobench.runner.usage import Usage, estimate_cost, parse_usage

FIXTURES = Path(__file__).parent / "fixtures"


def test_fixture_is_atif_v17():
    doc = json.loads((FIXTURES / "export_sample.json").read_text())
    assert doc["schema_version"] == "ATIF-v1.7" and len(doc["steps"]) == 2


def test_parse_usage_from_spike_export():
    u = parse_usage(FIXTURES / "export_sample.json")
    assert u == Usage(input_tokens=48213, output_tokens=1377, cached_tokens=40960, credits=None)


def test_parse_usage_treats_missing_metrics_as_zero(tmp_path):
    p = tmp_path / "t.json"
    p.write_text(json.dumps({"schema_version": "ATIF-v1.7", "final_metrics": {"total_prompt_tokens": None}}))
    assert parse_usage(p) == Usage(0, 0, 0, None)


def test_estimate_cost():
    assert estimate_cost(Usage(2_000_000, 500_000, 0), ModelSpec("m", "x", (), 3.0, 0.3, 15.0)) == 13.5


def test_estimate_cost_bills_cached_tokens_at_cached_price():
    # 1M uncached * $4 + 1M cached * $0.2 + 0.1M out * $20 = 4 + 0.2 + 2 = 6.2
    u = Usage(input_tokens=2_000_000, output_tokens=100_000, cached_tokens=1_000_000)
    assert estimate_cost(u, ModelSpec("m", "x", (), 4.0, 0.2, 20.0)) == pytest.approx(6.2)


def test_estimate_cost_rounds_to_cents():
    assert estimate_cost(Usage(1234, 567, 0), ModelSpec("m", "x", (), 4.0, 0.2, 20.0)) == 0.02


def test_load_usage_valid():
    from astrobench.runner.usage import load_usage

    assert load_usage(FIXTURES / "export_sample.json") == (Usage(48213, 1377, 40960, None), None)


@pytest.mark.parametrize("content", [None, '{"schema_version": "ATIF-v1.7", "steps": [', "[1, 2]", '"x"',
                                     '{"final_metrics": {"total_prompt_tokens": "lots"}}',
                                     '{"final_metrics": [1]}'])
def test_load_usage_falls_back_to_zero_with_error(tmp_path, content):
    from astrobench.runner.usage import load_usage

    p = tmp_path / "t.json"
    if content is not None:
        p.write_text(content)
    usage, err = load_usage(p)
    assert usage == Usage(0, 0, 0, None) and err
