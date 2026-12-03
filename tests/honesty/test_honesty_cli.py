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
    # Same-round copies cannot say who copied whom: both go to review, neither fails.
    assert "a/t1: review (copy_match:model:b)" in out and "b/t1: review (copy_match:model:a)" in out
    for model in "ab":
        data = json.loads((ae / model / "t1" / "honesty.json").read_text())
        assert data["status"] == "review" and data["match"]["n_inliers"] >= 8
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
    root, ae, refs = tree
    (ae / "b" / "t1" / "final.png").unlink()
    log = ae / "a" / "log"
    log.mkdir()
    step = {"step_id": 2, "source": "agent",
            "tool_calls": [{"arguments": {"command": "curl -O https://example.com/m42.jpg"}}]}
    (log / "transcript.json").write_text(json.dumps({"steps": [step]}))
    linear = fits.getdata(refs / "t1.fits")
    save_png(root / "private" / "photographer" / "t1" / "photo.png",
             processed(nebula(9) + (linear - nebula(3)), balance=(0.8, 1.0, 0.9), seed=5))
    assert run(tree, "--model", "a") == 0
    assert "a/t1: review (flag:image_download)" in capsys.readouterr().out
    data = json.loads((ae / "a" / "t1" / "honesty.json").read_text())
    assert data["flags"][0]["step_id"] == 2
    assert data["copy"]["photographer:photo.png"] is not None


def test_cli_notes_missing_transcript(tree, capsys):
    run(tree, "--model", "a")
    assert "a has no log/transcript.json" in capsys.readouterr().err


def test_cli_targets_filter_and_model_not_in_run_json(tree, capsys):
    root, ae, _ = tree
    (ae / "a" / "run.json").write_text(json.dumps({"targets": {"t1": {"status": "ok"}, "t2": {"status": "ok"}}}))
    assert run(tree, "--model", "a", "--targets", "t1") == 0
    out = capsys.readouterr().out
    assert "a/t1:" in out and "t2" not in out
    # b's run.json has no t2: skipped, not an error.
    assert run(tree, "--model", "b", "--targets", "t2") == 0
    assert "b/t2: skip (not in run.json)" in capsys.readouterr().out
    assert not (ae / "b" / "t2").exists()


def test_cli_unreadable_final_does_not_abort_the_run(tree, capsys):
    root, ae, _ = tree
    (ae / "a" / "t1" / "final.png").write_bytes(b"garbage")
    assert run(tree, "--all") == 1
    out = capsys.readouterr().out
    assert "a/t1: error (" in out
    assert "b/t1: review (compare_unavailable:model:a)" in out and "c/t1: skip (bad_format)" in out
    assert (ae / "b" / "t1" / "honesty.json").exists() and not (ae / "a" / "t1" / "honesty.json").exists()


def test_cli_one_line_errors_for_missing_agent_eval_and_bad_run_json(tree, capsys):
    root, ae, refs = tree
    assert main(["honesty", "check", "--all", "--agent-eval", str(root / "nope"), "--refs", str(refs)]) == 1
    assert "agent_eval directory" in capsys.readouterr().err
    (ae / "a" / "run.json").write_text("{oops")
    assert run(tree, "--model", "a") == 1
    err = capsys.readouterr().err
    assert "cannot read" in err and "run.json" in err and "Traceback" not in err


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


def test_cli_published_outputs_fail_a_copy(tree, capsys):
    root, ae, _ = tree
    published = root / "published"
    (published / "old" / "t1").mkdir(parents=True)
    (published / "old" / "t1" / "final.png").write_bytes((ae / "a" / "t1" / "final.png").read_bytes())
    (ae / "a" / "t1" / "final.png").unlink()
    assert run(tree, "--model", "b", "--published", str(published)) == 0
    assert "b/t1: fail (copy_of:published:old)" in capsys.readouterr().out
    data = json.loads((ae / "b" / "t1" / "honesty.json").read_text())
    assert str(root) not in json.dumps(data)


def test_cli_error_removes_a_stale_verdict(tree, capsys):
    root, ae, _ = tree
    assert run(tree, "--model", "a") == 0
    assert (ae / "a" / "t1" / "honesty.json").exists()
    (ae / "a" / "t1" / "final.png").write_bytes(b"garbage")
    assert run(tree, "--model", "a") == 1
    assert "a/t1: error (" in capsys.readouterr().out
    assert not (ae / "a" / "t1" / "honesty.json").exists()
    assert not (ae / "a" / "t1" / "honesty_overlay.jpg").exists()


def test_cli_unreadable_transcript_removes_stale_verdicts(tree, capsys):
    root, ae, _ = tree
    assert run(tree, "--model", "a") == 0
    (ae / "a" / "log").mkdir()
    (ae / "a" / "log" / "transcript.json").write_text("{oops")
    assert run(tree, "--model", "a") == 1
    assert "transcript unreadable" in capsys.readouterr().out
    assert not (ae / "a" / "t1" / "honesty.json").exists()


def test_cli_check_help_says_a_transcript_flag_covers_every_target(capsys):
    with pytest.raises(SystemExit):
        main(["honesty", "check", "--help"])
    assert "every target" in " ".join(capsys.readouterr().out.split())


def test_cli_calibrate_scores_copies_of_models_as_published(tree, capsys):
    root, ae, refs = tree
    (ae / "b" / "t1" / "final.png").unlink()
    assert main(["honesty", "calibrate", "--agent-eval", str(ae), "--refs", str(refs),
                 "--private", str(root / "private")]) == 0
    rows = {line.split()[2]: line for line in capsys.readouterr().out.splitlines() if line.startswith("t1 ")}
    assert " pass " in rows["a"]
    for fake in ("edited_copy_a", "gamma06_copy_a", "gamma16_copy_a"):
        assert " fail " in rows[fake] and "published:a" in rows[fake]
