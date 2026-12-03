import json
from pathlib import Path

import pytest

from astrobench.cli import main
from astrobench.data import publish
from astrobench.data.publish import (
    assert_publishable,
    check_headers,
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
    assert "*.fit`/`*.fits" in out or "*.fit, *.fits" in out or "`*.fit`" in out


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
    """Simulates the Hub: upload_folder replaces the repo with the folder (minus deleted/ignored files)."""

    def __init__(self, extra_remote=(), honour_delete=True):
        self.calls = []
        self.remote = {".gitattributes", *extra_remote}
        self.honour_delete = honour_delete

    def create_repo(self, repo_id, repo_type, exist_ok):
        self.calls.append(("create_repo", repo_id, repo_type, exist_ok))

    def upload_folder(self, *, repo_id, folder_path, repo_type, commit_message, delete_patterns=None):
        self.calls.append(("upload_folder", repo_id, Path(folder_path), repo_type, delete_patterns))
        local = {p.relative_to(folder_path).as_posix() for p in Path(folder_path).rglob("*")
                 if p.is_file() and not p.relative_to(folder_path).as_posix().startswith(".cache/")}
        if delete_patterns == "*" and self.honour_delete:
            self.remote = {".gitattributes"}
        self.remote |= local

    def dataset_info(self, repo_id):
        return type("Info", (), {"sha": "deadbeef"})()

    def list_repo_files(self, repo_id, *, repo_type=None, revision=None):
        self.calls.append(("list_repo_files", repo_id, repo_type, revision))
        return sorted(self.remote)


def _dataset(tmp_path: Path, make_fits) -> Path:
    root = tmp_path / "ds"
    make_fits(root / "california/lights/H/a.fits")
    size = (root / "california/lights/H/a.fits").stat().st_size
    (root / "manifest.json").write_text(json.dumps(
        [{"dest": "california/lights/H/a.fits", "source": "s", "sha256": "0", "size": size}]))
    return root


def _card(tmp_path):
    card = tmp_path / "card.md"
    card.write_text("{{COUNTS_TABLE}}\nData: {{PHOTOGRAPHER_CREDIT}}\n")
    return card


def test_publish_dataset_writes_readme_and_uploads(tmp_path, make_fits):
    root = _dataset(tmp_path, make_fits)
    api = FakeApi()
    sha = publish_dataset(root, "a/b", _card(tmp_path), "Jane", api=api)
    assert sha == "deadbeef"
    readme = (root / "README.md").read_text()
    assert "Data: Jane" in readme and "H 1" in readme
    assert api.calls == [("create_repo", "a/b", "dataset", True),
                         ("upload_folder", "a/b", root, "dataset", "*"),
                         ("list_repo_files", "a/b", "dataset", "deadbeef")]


def test_publish_dataset_removes_stale_remote_files(tmp_path, make_fits):
    root = _dataset(tmp_path, make_fits)
    api = FakeApi(extra_remote={"california/lights/H/old.fits"})
    publish_dataset(root, "a/b", _card(tmp_path), "Jane", api=api)
    assert api.remote == {".gitattributes", "README.md", "manifest.json", "california/lights/H/a.fits"}


def test_publish_dataset_raises_if_remote_does_not_match_manifest(tmp_path, make_fits):
    root = _dataset(tmp_path, make_fits)
    api = FakeApi(extra_remote={"california/lights/H/old.fits"}, honour_delete=False)
    with pytest.raises(RuntimeError, match="old.fits"):
        publish_dataset(root, "a/b", _card(tmp_path), "Jane", api=api)


def _fits_with(make_fits, path, **cards):
    from astropy.io import fits

    p = make_fits(path)
    with fits.open(p, mode="update") as hdul:
        for k, v in cards.items():
            if k == "HISTORY":
                hdul[0].header.add_history(v)
            else:
                hdul[0].header[k] = v
    return p


@pytest.mark.parametrize("cards, why", [
    ({"NCOMBINE": 12}, "NCOMBINE"),
    ({"STACKCNT": 30}, "STACKCNT"),
    ({"HISTORY": "Integrated with PixInsight ImageIntegration"}, "HISTORY"),
    ({"HISTORY": "Stacked 40 frames"}, "HISTORY"),
    ({"IMAGETYP": "Master Dark"}, "IMAGETYP"),
    ({"IMAGETYP": "Dark Flat"}, "IMAGETYP"),
])
def test_check_headers_rejects_processed_frames(tmp_path, make_fits, cards, why):
    p = _fits_with(make_fits, tmp_path / "eagle/lights/L/a.fits", **cards)
    with pytest.raises(ValueError, match=why) as e:
        check_headers(tmp_path, ["eagle/lights/L/a.fits"])
    assert "eagle/lights/L/a.fits" in str(e.value) and p.exists()


def test_check_headers_rejects_3d_and_unreadable(tmp_path, make_fits):
    from astropy.io import fits
    import numpy as np

    (tmp_path / "x").mkdir()
    fits.PrimaryHDU(np.zeros((3, 4, 5), dtype=np.uint16)).writeto(tmp_path / "x/rgb.fits")
    (tmp_path / "x/junk.fits").write_bytes(b"not fits at all")
    with pytest.raises(ValueError) as e:
        check_headers(tmp_path, ["x/rgb.fits", "x/junk.fits"])
    assert "NAXIS=3" in str(e.value) and "junk.fits" in str(e.value)


@pytest.mark.parametrize("imagetyp", ["Light Frame", "LIGHT", "light", "Dark Frame", "DARK", "Flat Field",
                                      "FLAT", "Flat Frame", "Bias Frame", "BIAS", " Light "])
def test_check_headers_accepts_raw_frame_types(tmp_path, make_fits, imagetyp):
    _fits_with(make_fits, tmp_path / "a.fits", IMAGETYP=imagetyp, NCOMBINE=1)
    check_headers(tmp_path, ["a.fits"])


def test_publish_dataset_refuses_stacked_frames_before_upload(tmp_path, make_fits):
    root = _dataset(tmp_path, make_fits)
    _fits_with(make_fits, root / "california/lights/H/a.fits", NCOMBINE=20)
    size = (root / "california/lights/H/a.fits").stat().st_size
    (root / "manifest.json").write_text(json.dumps(
        [{"dest": "california/lights/H/a.fits", "source": "s", "sha256": "0", "size": size}]))
    api = FakeApi()
    with pytest.raises(ValueError, match="NCOMBINE"):
        publish_dataset(root, "a/b", _card(tmp_path), "Jane", api=api)
    assert api.calls == []


def test_publish_dataset_refuses_unpublishable(tmp_path, make_fits):
    root = _dataset(tmp_path, make_fits)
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


def test_cli_publish_writes_rendered_data_md(tmp_path, monkeypatch, make_fits):
    root = _dataset(tmp_path, make_fits)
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
