from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrobench.runner import workspace
from astrobench.runner.workspace import check_free_space, make_workspace, render_instruction

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = (REPO / "agent_eval" / "instruction.md").read_text()


def test_render_instruction_lists_every_target_and_count(five_targets):
    out = render_instruction(TEMPLATE, five_targets)
    assert "- `ring` — Ring Nebula (M57)" in out
    assert "all 5 `final.png`" in out
    assert "{{" not in out


def test_render_instruction_respects_target_subset(five_targets):
    out = render_instruction(TEMPLATE, five_targets[-1:])
    assert "all 1 `final.png`" in out and "`eagle`" not in out


def test_render_instruction_rejects_leftover_placeholder(five_targets):
    with pytest.raises(ValueError, match="OTHER"):
        render_instruction("{{TARGET_LIST}} {{OTHER}}", five_targets)


def test_repo_instruction_template_renders_with_real_targets():
    from astrobench.runner.commands import load_target_refs

    toml = REPO / "data" / "targets.toml"
    if not toml.exists():
        pytest.skip("data/targets.toml not present in this checkout")
    targets = load_target_refs(toml)
    out = render_instruction(TEMPLATE, targets)
    assert targets and all(f"`{t.slug}`" in out for t in targets)
    assert "{{" not in out


def test_load_target_refs_reads_slug_and_name_only(tmp_path):
    from astrobench.runner.commands import load_target_refs

    toml = tmp_path / "targets.toml"
    toml.write_text(
        '[[target]]\nslug = "eagle"\nname = "Eagle Nebula (M16)"\nexclude = []\n'
        '[target.lights]\nL = "Eagle/L"\n[target.flats]\n\n'
        '[[target]]\nslug = "ring"\nname = "Ring Nebula (M57)"\n\n'
        '[calibration]\nbias = "Calibration/Bias"\n[calibration.darks]\n"120s" = "Calibration/Darks/120"\n'
    )
    refs = load_target_refs(toml)
    assert [(t.slug, t.name) for t in refs] == [("eagle", "Eagle Nebula (M16)"), ("ring", "Ring Nebula (M57)")]
    assert "- `eagle` — Eagle Nebula (M16)" in render_instruction(TEMPLATE, refs)


def test_make_workspace_contains_only_instruction_data_and_output(tmp_path):
    ws = make_workspace(tmp_path, "claude-x", "I", "D", datetime(2026, 12, 2, 23, 0, 0))
    assert ws.name == "claude-x-20261202-230000"
    assert sorted(p.name for p in ws.iterdir()) == ["data.md", "instruction.md", "output"]
    assert (ws / "instruction.md").read_text() == "I"
    assert (ws / "data.md").read_text() == "D"
    assert list((ws / "output").iterdir()) == []


def test_make_workspace_never_reuses_an_existing_dir(tmp_path):
    now = datetime(2026, 12, 2, 23, 0, 0)
    a = make_workspace(tmp_path, "m", "I", "D", now)
    (a / "output" / "keep.txt").write_text("x")
    b = make_workspace(tmp_path, "m", "I2", "D", now)
    c = make_workspace(tmp_path, "m", "I3", "D", now)
    assert [a.name, b.name, c.name] == ["m-20261202-230000", "m-20261202-230000-2", "m-20261202-230000-3"]
    assert (a / "output" / "keep.txt").exists() and (b / "instruction.md").read_text() == "I2"


def test_check_free_space_raises(tmp_path, monkeypatch):
    gb = 1024**3
    monkeypatch.setattr(workspace.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=500 * gb, used=490 * gb, free=10 * gb))
    with pytest.raises(RuntimeError, match="need 50"):
        check_free_space(tmp_path)


def test_check_free_space_passes_with_room(tmp_path, monkeypatch):
    gb = 1024**3
    monkeypatch.setattr(workspace.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=500 * gb, used=100 * gb, free=400 * gb))
    check_free_space(tmp_path)
