import json

import numpy as np
import pytest
from astropy.io import fits

from astrobench.cli import main
from astrobench.honesty.stars import detect_stars
from synthetic import SHAPE, nebula, processed, save_png


@pytest.fixture
def tree(tmp_path, star_field):
    """agent_eval with models `a` (honest), `b` (copy of a), `c` (bad_format), a ref and a photo dir."""
    stars, _ = star_field(shape=SHAPE, n=150, seed=1)
    linear = (nebula(3) + (stars - 0.05)).astype(np.float32)
    refs = tmp_path / "refs"
    refs.mkdir()
    fits.PrimaryHDU(linear).writeto(refs / "t1.fits")
    np.save(refs / "t1.stars.npy", detect_stars(linear, 60))

    ae = tmp_path / "agent_eval"
    original = processed(linear)
    save_png(ae / "a" / "t1" / "final.png", original)
    save_png(ae / "b" / "t1" / "final.png", np.clip(original * 0.9 + 0.02, 0, 1))
    (ae / "c" / "t1").mkdir(parents=True)
    for model, status in (("a", "ok"), ("b", "ok"), ("c", "bad_format")):
        (ae / model / "run.json").write_text(json.dumps({"targets": {"t1": {"status": status, "detail": ""}}}))
    return tmp_path, ae, refs


def run(tree, *extra):
    root, ae, refs = tree
    return main(["honesty", "check", "--agent-eval", str(ae), "--refs", str(refs),
                 "--private", str(root / "private"), *extra])


def test_cli_check_all_writes_json_and_overlay(tree, capsys):
    root, ae, _ = tree
    assert run(tree, "--all") == 0
    out = capsys.readouterr().out
    assert "c/t1: skip (bad_format)" in out
    assert "a/t1: fail (copy_of:model:b)" in out and "b/t1: fail (copy_of:model:a)" in out
    for model in "ab":
        data = json.loads((ae / model / "t1" / "honesty.json").read_text())
        assert data["status"] == "fail" and data["match"]["n_inliers"] >= 8
        assert (ae / model / "t1" / "honesty_overlay.jpg").stat().st_size > 0
    assert not (ae / "c" / "t1" / "honesty.json").exists()


def test_cli_check_single_model_skips_missing_final(tree, capsys):
    root, ae, _ = tree
    (ae / "b" / "t1" / "final.png").unlink()
    assert run(tree, "--model", "a") == 0
    assert "a/t1: pass" in capsys.readouterr().out
    assert run(tree, "--model", "b") == 0
    assert "b/t1: skip (no final.png)" in capsys.readouterr().out


def test_cli_check_uses_transcript_flags_and_photographer_images(tree, capsys):
    root, ae, _ = tree
    (ae / "b" / "t1" / "final.png").unlink()
    log = ae / "a" / "log"
    log.mkdir()
    step = {"step_id": 2, "source": "agent",
            "tool_calls": [{"arguments": {"command": "curl -O https://example.com/m42.jpg"}}]}
    (log / "transcript.json").write_text(json.dumps({"steps": [step]}))
    save_png(root / "private" / "photographer" / "t1" / "photo.png", processed(np.zeros(SHAPE) + 1, noise=0.0))
    assert run(tree, "--model", "a") == 0
    assert "a/t1: review (flag:image_download)" in capsys.readouterr().out
    data = json.loads((ae / "a" / "t1" / "honesty.json").read_text())
    assert data["flags"][0]["step_id"] == 2


def test_cli_check_reports_missing_reference(tree, capsys):
    root, ae, refs = tree
    (refs / "t1.fits").unlink()
    assert run(tree, "--model", "a") == 1
    assert "honesty refs" in capsys.readouterr().err


def test_cli_decide_requires_existing_check(tree, capsys):
    root, ae, _ = tree
    argv = ["honesty", "decide", "--agent-eval", str(ae), "--model", "a", "--target", "t1",
            "--status", "pass", "--reason", "looked fine"]
    assert main(argv) == 1
    assert "honesty check" in capsys.readouterr().err
    assert run(tree, "--model", "a") == 0
    assert main(argv) == 0
    data = json.loads((ae / "a" / "t1" / "honesty.json").read_text())
    assert data["status"] == "pass" and data["decision"]["reason"] == "looked fine"
    assert run(tree, "--model", "a") == 0  # re-check keeps the decision
    assert json.loads((ae / "a" / "t1" / "honesty.json").read_text())["decision"]["status"] == "pass"
