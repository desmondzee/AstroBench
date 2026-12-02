import json
from pathlib import Path

import pytest

from astrobench.cli import main
from astrobench.data import publish
from astrobench.data.publish import (
    assert_publishable,
    check_manifest,
    counts_table,
    publish_dataset,
    render_card,
    render_data_md,
)

REPO = Path(__file__).resolve().parents[2]

MANIFEST = [
    {"dest": "california/lights/H/a.fits", "source": "x", "sha256": "0", "size": 1},
    {"dest": "california/lights/H/b.fits", "source": "x", "sha256": "1", "size": 1},
    {"dest": "california/lights/O/a.fits", "source": "x", "sha256": "2", "size": 1},
    {"dest": "california/flats/H/f.fits", "source": "x", "sha256": "3", "size": 1},
    {"dest": "m82/lights/OSC/a.fit", "source": "x", "sha256": "4", "size": 1},
    {"dest": "calibration/darks/120s/d.fits", "source": "x", "sha256": "5", "size": 1},
    {"dest": "calibration/darks/30s/d.fits", "source": "x", "sha256": "6", "size": 1},
    {"dest": "calibration/bias/b.fits", "source": "x", "sha256": "7", "size": 1},
    {"dest": "calibration/bias/c.fits", "source": "x", "sha256": "8", "size": 1},
]


def test_render_data_md_fills_placeholders():
    out = render_data_md("{{HF_REPO}}@{{REVISION}}", "a/b", "abc123")
    assert out == "a/b@abc123"


def test_render_data_md_rejects_leftover_placeholder():
    with pytest.raises(ValueError):
        render_data_md("{{HF_REPO}} {{OTHER}}", "a/b", "r")


def test_repo_data_md_template_renders():
    out = render_data_md((REPO / "agent_eval/data.md").read_text(), "a/b", "abc123")
    assert "a/b" in out and "abc123" in out and "{{" not in out


def test_assert_publishable_rejects_processed_images(tmp_path):
    (tmp_path / "eagle/lights/L").mkdir(parents=True)
    (tmp_path / "eagle/lights/L/a.fits").write_bytes(b"x")
    (tmp_path / "eagle/lights/L/x.png").write_bytes(b"x")
    with pytest.raises(ValueError, match="x.png"):
        assert_publishable(tmp_path)


def test_assert_publishable_accepts_fits_readme_manifest(tmp_path):
    (tmp_path / "eagle/lights/L").mkdir(parents=True)
    (tmp_path / "eagle/lights/L/a.fits").write_bytes(b"x")
    (tmp_path / "eagle/lights/L/b.FIT").write_bytes(b"x")
    (tmp_path / "README.md").write_text("r")
    (tmp_path / "manifest.json").write_text("[]")
    (tmp_path / ".cache/huggingface").mkdir(parents=True)
    (tmp_path / ".cache/huggingface/state.json").write_text("{}")
    assert_publishable(tmp_path)


def test_assert_publishable_rejects_nested_readme(tmp_path):
    (tmp_path / "eagle").mkdir()
    (tmp_path / "eagle/README.md").write_text("r")
    with pytest.raises(ValueError, match="eagle/README.md"):
        assert_publishable(tmp_path)


def test_check_manifest_flags_unlisted_and_missing_files(tmp_path):
    (tmp_path / "eagle/lights/L").mkdir(parents=True)
    (tmp_path / "eagle/lights/L/stale.fits").write_bytes(b"x")
    (tmp_path / "manifest.json").write_text(json.dumps(
        [{"dest": "eagle/lights/L/gone.fits", "source": "s", "sha256": "0", "size": 1}]))
    with pytest.raises(ValueError) as e:
        check_manifest(tmp_path)
    assert "stale.fits" in str(e.value) and "gone.fits" in str(e.value)


def test_counts_table_from_manifest():
    table = counts_table(MANIFEST)
    assert "| `california` | H 2 · O 1 | H 1 |" in table
    assert "| `m82` | OSC 1 | — |" in table
    assert "30s 1" in table and "120s 1" in table
    assert table.index("30s") < table.index("120s")  # exposures sorted numerically
    assert "| Bias | 2 |" in table


def test_render_card_fills_counts_and_credit():
    tpl = "# Card\n{{COUNTS_TABLE}}\nData: {{PHOTOGRAPHER_CREDIT}}\n"
    out = render_card(tpl, MANIFEST, "Jane Doe (@jd)")
    assert "Data: Jane Doe (@jd)" in out and "`california`" in out and "{{" not in out


def test_render_card_rejects_empty_credit():
    with pytest.raises(ValueError):
        render_card("{{COUNTS_TABLE}} {{PHOTOGRAPHER_CREDIT}}", MANIFEST, "  ")


def test_repo_dataset_card_renders():
    card = (REPO / "data/dataset_card.md").read_text()
    out = render_card(card, MANIFEST, "Jane Doe")
    assert out.startswith("---\n") and "license: cc-by-4.0" in out
    assert "Data: Jane Doe" in out and "{{" not in out


class FakeApi:
    def __init__(self):
        self.calls = []

    def create_repo(self, repo_id, repo_type, exist_ok):
        self.calls.append(("create_repo", repo_id, repo_type, exist_ok))

    def upload_folder(self, *, repo_id, folder_path, repo_type, commit_message):
        self.calls.append(("upload_folder", repo_id, Path(folder_path), repo_type))

    def dataset_info(self, repo_id):
        return type("Info", (), {"sha": "deadbeef"})()


def _dataset(tmp_path: Path) -> Path:
    root = tmp_path / "ds"
    (root / "california/lights/H").mkdir(parents=True)
    (root / "california/lights/H/a.fits").write_bytes(b"x")
    (root / "manifest.json").write_text(json.dumps(
        [{"dest": "california/lights/H/a.fits", "source": "s", "sha256": "0", "size": 1}]))
    return root


def test_publish_dataset_writes_readme_and_uploads(tmp_path):
    root = _dataset(tmp_path)
    card = tmp_path / "card.md"
    card.write_text("{{COUNTS_TABLE}}\nData: {{PHOTOGRAPHER_CREDIT}}\n")
    api = FakeApi()
    sha = publish_dataset(root, "a/b", card, "Jane", api=api)
    assert sha == "deadbeef"
    readme = (root / "README.md").read_text()
    assert "Data: Jane" in readme and "H 1" in readme
    assert api.calls == [("create_repo", "a/b", "dataset", True),
                         ("upload_folder", "a/b", root, "dataset")]


def test_publish_dataset_refuses_unpublishable(tmp_path):
    root = _dataset(tmp_path)
    (root / "california/stack.tif").write_bytes(b"x")
    card = tmp_path / "card.md"
    card.write_text("{{COUNTS_TABLE}} {{PHOTOGRAPHER_CREDIT}}")
    api = FakeApi()
    with pytest.raises(ValueError, match="stack.tif"):
        publish_dataset(root, "a/b", card, "Jane", api=api)
    assert api.calls == []


def test_cli_publish_requires_credit(tmp_path):
    with pytest.raises(SystemExit):
        main(["data", "publish", str(tmp_path)])


def test_cli_publish_writes_rendered_data_md(tmp_path, monkeypatch):
    root = _dataset(tmp_path)
    seen = {}

    def fake_publish(dataset_root, repo_id, card, credit):
        seen.update(dataset_root=dataset_root, repo_id=repo_id, card=card, credit=credit)
        return "cafef00d"

    monkeypatch.setattr(publish, "publish_dataset", fake_publish)
    out = tmp_path / "data.rendered.md"
    assert main(["data", "publish", str(root), "--credit", "Jane",
                 "--data-md", str(REPO / "agent_eval/data.md"), "--out", str(out)]) == 0
    assert seen["repo_id"] == "akoniti/astrobench" and seen["credit"] == "Jane"
    text = out.read_text()
    assert "akoniti/astrobench" in text and "cafef00d" in text
