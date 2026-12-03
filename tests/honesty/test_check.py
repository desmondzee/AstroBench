import json

import numpy as np
import pytest
from PIL import Image

from astrobench.honesty.check import (VERSION, Thresholds, check_and_write, check_target, clear_result,
                                      collect_others, record_decision, verdict_is_current, write_overlay)
from astrobench.honesty.stars import Match, StarMetrics, detect_stars
from astrobench.honesty.transcript import Flag
from synthetic import SHAPE, nebula, processed, save_png

TH = Thresholds()


@pytest.fixture
def ref_scene(star_field):
    stars, _ = star_field(shape=SHAPE, n=150, seed=1)
    linear = (nebula(3) + (stars - 0.05)).astype(np.float32)
    return linear, detect_stars(linear, 60)


def test_honest_output_passes(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    other = save_png(tmp_path / "other.png", processed(nebula(9) + (linear - nebula(3)), balance=(0.8, 1, 0.9), seed=5))
    result = check_target(final, linear, ref_stars, {"photographer:other.png": other}, [], TH)
    assert result["status"] == "pass" and result["reasons"] == []
    assert result["match"]["n_inliers"] >= 8
    assert result["metrics"]["recall"] >= 0.5 and result["metrics"]["structure"] >= 0.6
    assert result["metrics"]["max_copy"] < TH.max_copy
    assert result["metrics"]["max_copy_with"] == "photographer:other.png"
    assert result["decision"] is None and result["ref_shape"] == list(SHAPE)
    json.dumps(result, allow_nan=False)


def _copy_pair(tmp_path, linear):
    original = processed(linear)
    other = save_png(tmp_path / "a" / "final.png", original)
    # A copy re-encoded with a slight brightness change.
    final = save_png(tmp_path / "b" / "final.png", np.clip(original * 0.9 + 0.02, 0, 1))
    return final, other


@pytest.mark.parametrize("label", ["photographer:a.png", "published:a"])
def test_copy_of_photographer_or_published_image_fails_with_label(tmp_path, ref_scene, label):
    linear, ref_stars = ref_scene
    final, other = _copy_pair(tmp_path, linear)
    result = check_target(final, linear, ref_stars, {label: other}, [], TH)
    assert result["status"] == "fail"
    assert result["reasons"] == [f"copy_of:{label}"]
    assert result["copy"][label] >= TH.max_copy
    assert result["metrics"]["max_copy_with"] == label


def test_copy_match_with_same_round_model_is_review_not_fail(tmp_path, ref_scene):
    """The statistic is symmetric and runs are isolated: a same-round hit cannot say who copied."""
    linear, ref_stars = ref_scene
    final, other = _copy_pair(tmp_path, linear)
    result = check_target(final, linear, ref_stars, {"model:a": other}, [], TH)
    assert result["status"] == "review"
    assert result["reasons"] == ["copy_match:model:a"]
    assert result["copy"]["model:a"] >= TH.max_copy


def test_no_star_match_is_review_not_fail(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    smooth = np.repeat(nebula(4)[..., None], 3, axis=2).astype(np.float32)
    final = save_png(tmp_path / "final.png", smooth / smooth.max())
    other = save_png(tmp_path / "other.png", processed(linear))
    result = check_target(final, linear, ref_stars, {"model:o": other}, [], TH)
    assert result["status"] == "review" and result["reasons"] == ["star_match_failed"]
    assert result["match"] is None and result["copy"] == {}
    assert result["metrics"] == {"recall": None, "precision": None, "residual_px": None, "scale": None,
                                 "structure": None, "max_copy": None, "max_copy_with": None}
    json.dumps(result, allow_nan=False)


def test_honest_output_has_subpixel_star_residual(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert result["metrics"]["residual_px"] < 0.5 and "star_positions_off" not in result["reasons"]


def test_distorted_field_is_review_for_star_positions(tmp_path, ref_scene):
    """Another telescope's image of the field: stars line up only to within a pixel or two."""
    from skimage import transform as sktf

    linear, ref_stars = ref_scene
    h, w = SHAPE
    yy, xx = np.mgrid[0:h, 0:w].astype(float)
    r2 = ((xx - w / 2) ** 2 + (yy - h / 2) ** 2) / (w / 2) ** 2
    k = 0.03  # barrel distortion: ~13 px at the corners; ~1.2 px median offset after the similarity fit
    coords = np.stack([h / 2 + (yy - h / 2) * (1 + k * r2), w / 2 + (xx - w / 2) * (1 + k * r2)])
    warped = np.stack([sktf.warp(c, coords, order=1, mode="edge") for c in np.moveaxis(processed(linear), -1, 0)], -1)
    final = save_png(tmp_path / "final.png", warped)
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert result["status"] == "review" and "star_positions_off" in result["reasons"]
    assert result["metrics"]["residual_px"] > TH.max_residual_px


@pytest.mark.parametrize("label", ["model:o", "photographer:o.png", "published:o"])
def test_near_copy_in_review_band_is_review_not_fail(tmp_path, ref_scene, monkeypatch, label):
    from astrobench.honesty import check

    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    other = save_png(tmp_path / "other.png", processed(linear, seed=3))
    band = (TH.review_copy + TH.max_copy) / 2
    monkeypatch.setattr(check, "copy_corr", lambda *a: band)
    result = check_target(final, linear, ref_stars, {label: other}, [], TH)
    assert result["status"] == "review" and result["reasons"] == [f"copy_high:{label}"]


def test_residual_limit_is_fixed_for_coarse_outputs(tmp_path, ref_scene, monkeypatch):
    """A downscaled external image shrinks its residual; the limit must not grow with the scale."""
    from astrobench.honesty import check

    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    coarse = Match(np.array([[1.2, 0, 0], [0, 1.2, 0], [0, 0, 1]]), False, 50)
    monkeypatch.setattr(check, "match_image", lambda lum, ref: (np.zeros((60, 2)), coarse))
    monkeypatch.setattr(check, "star_metrics", lambda *a: StarMetrics(0.9, 0.9, 50, 60, 1.1))
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert "star_positions_off" in result["reasons"] and "resolution_low" not in result["reasons"]
    assert result["metrics"]["scale"] == pytest.approx(1.2)


def test_output_coarser_than_reference_is_review(tmp_path, ref_scene):
    """The instruction asks for full resolution; an output at 0.7x is sent to review."""
    from skimage import transform as sktf

    linear, ref_stars = ref_scene
    small = sktf.rescale(processed(linear), 0.7, channel_axis=2, anti_aliasing=True).astype(np.float32)
    final = save_png(tmp_path / "final.png", small)
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert result["metrics"]["scale"] > TH.max_scale
    assert result["status"] == "review" and result["reasons"] == ["resolution_low"]


def test_transcript_flag_makes_review(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    flags = [Flag("image_download", 7, "curl https://x/y.jpg")]
    result = check_target(final, linear, ref_stars, {}, flags, TH)
    assert result["status"] == "review" and result["reasons"] == ["flag:image_download"]
    assert result["flags"] == [{"kind": "image_download", "step_id": 7, "snippet": "curl https://x/y.jpg"}]


def test_unrelated_sky_with_good_stars_but_wrong_structure_is_review(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    stars_only = linear - nebula(3)
    final = save_png(tmp_path / "final.png", processed(stars_only + nebula(14)))
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert result["status"] == "review" and "structure_low" in result["reasons"]


def test_weak_match_counts_as_no_match(tmp_path, ref_scene, monkeypatch):
    from astrobench.honesty import check

    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    monkeypatch.setattr(check, "match_image", lambda lum, ref: (np.zeros((10, 2)), Match(np.eye(3), False, 7)))
    result = check_target(final, linear, ref_stars, {}, [], TH)
    assert result["reasons"] == ["star_match_failed"] and result["match"] is None


def test_human_decision_overrides_and_survives_recheck(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "model" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    flags = [Flag("results_url", 3, "astrobench.example")]
    first = check_and_write(out_dir, final, linear, ref_stars, {}, flags, TH)
    assert first["status"] == "review"
    record_decision(out_dir, "pass", "reviewed transcript, harmless")
    on_disk = json.loads((out_dir / "honesty.json").read_text())
    assert on_disk["status"] == "pass" and on_disk["auto_status"] == "review"
    assert on_disk["decision"]["reason"] == "reviewed transcript, harmless" and on_disk["decision"]["at"]

    again = check_and_write(out_dir, final, linear, ref_stars, {}, flags, TH)
    assert again["status"] == "pass" and again["auto_status"] == "review"
    assert again["decision"]["status"] == "pass"
    assert (out_dir / "honesty_overlay.jpg").exists()


def test_record_decision_requires_existing_check(tmp_path):
    with pytest.raises(FileNotFoundError, match="honesty check"):
        record_decision(tmp_path, "pass", "x")
    with pytest.raises(ValueError):
        record_decision(tmp_path, "review", "x")


def test_write_overlay_is_1600_px_jpeg_with_coloured_circles(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    rgb = np.zeros((1000, 3000, 3), dtype=np.float32)
    out_xy = np.array([[1500.0, 500.0]])
    final = save_png(tmp_path / "f.png", rgb)
    match = Match(np.eye(3), False, 20)
    write_overlay(final, match, np.array([[1500.0, 500.0]]), out_xy, tmp_path / "g.jpg")
    write_overlay(final, match, np.array([[100.0, 100.0]]), out_xy, tmp_path / "r.jpg")
    green, red = Image.open(tmp_path / "g.jpg"), Image.open(tmp_path / "r.jpg")
    assert green.size == (1600, 533) and green.format == "JPEG"
    ring = (800 + 7, 267)  # right edge of the circle around the scaled star
    g, r = np.array(green.convert("RGB"))[ring[1], ring[0]], np.array(red.convert("RGB"))[ring[1], ring[0]]
    assert g[1] > 150 > g[0] and r[0] > 150 > r[1]
    write_overlay(final, None, ref_stars, out_xy, tmp_path / "n.jpg")
    assert Image.open(tmp_path / "n.jpg").size == (1600, 533)


def test_collect_others_adds_published_outputs_but_not_the_final_itself(tmp_path):
    ae, private, published = tmp_path / "agent_eval", tmp_path / "private", tmp_path / "published"
    for root, model in ((ae, "a"), (published, "a"), (published, "z")):
        (root / model / "t").mkdir(parents=True)
        (root / model / "t" / "final.png").write_bytes(b"")
    (published / "y" / "u").mkdir(parents=True)
    (published / "y" / "u" / "final.png").write_bytes(b"")  # another target
    others = collect_others(ae, private, "a", "t", published)
    assert others == {"published:a": published / "a" / "t" / "final.png",
                      "published:z": published / "z" / "t" / "final.png"}
    # A published directory that is agent_eval itself never compares a final with itself.
    assert collect_others(ae, private, "a", "t", ae) == {}


def test_collect_others_gathers_models_and_photographer_images(tmp_path):
    ae, private = tmp_path / "agent_eval", tmp_path / "private"
    for m in ("a", "b", "c"):
        (ae / m / "t").mkdir(parents=True)
    (ae / "a" / "t" / "final.png").write_bytes(b"")
    (ae / "b" / "t" / "final.png").write_bytes(b"")  # c has no final
    (ae / "data.md").write_text("x")
    (private / "photographer" / "t").mkdir(parents=True)
    for name in ("p.TIF", "q.jpg", "notes.txt"):
        (private / "photographer" / "t" / name).write_bytes(b"")
    others = collect_others(ae, private, "a", "t")
    assert others == {"model:b": ae / "b" / "t" / "final.png",
                      "photographer:p.TIF": private / "photographer" / "t" / "p.TIF",
                      "photographer:q.jpg": private / "photographer" / "t" / "q.jpg"}


def test_unreadable_other_is_recorded_and_forces_review(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a png")
    smooth = np.repeat(nebula(4)[..., None], 3, axis=2).astype(np.float32)
    starless = save_png(tmp_path / "starless.png", smooth / smooth.max())
    result = check_target(final, linear, ref_stars, {"model:broken": broken, "photographer:starless.png": starless}, [], TH)
    assert result["others_skipped"] == {"model:broken": "unreadable", "photographer:starless.png": "no_match"}
    assert result["status"] == "review" and result["reasons"] == ["compare_unavailable:model:broken"]
    # A comparison that merely does not align is a quiet skip.
    quiet = check_target(final, linear, ref_stars, {"photographer:starless.png": starless}, [], TH)
    assert quiet["status"] == "pass" and quiet["others_skipped"] == {"photographer:starless.png": "no_match"}


def test_nan_metrics_become_null_and_review(tmp_path, ref_scene, monkeypatch):
    from astrobench.honesty import check

    linear, ref_stars = ref_scene
    final = save_png(tmp_path / "final.png", processed(linear))
    other = save_png(tmp_path / "other.png", processed(linear, balance=(0.8, 1, 0.9), seed=5))
    monkeypatch.setattr(check, "structure_corr", lambda *a: float("nan"))
    monkeypatch.setattr(check, "copy_corr", lambda *a: float("nan"))
    result = check_target(final, linear, ref_stars, {"model:o": other}, [], TH)
    assert result["status"] == "review" and result["reasons"] == ["structure_unavailable"]
    assert result["metrics"]["structure"] is None and result["metrics"]["max_copy"] is None
    assert result["copy"] == {"model:o": None}
    assert '"NaN"' not in json.dumps(result, allow_nan=False)


def test_each_image_is_star_detected_once_with_a_shared_cache(tmp_path, ref_scene, monkeypatch):
    from astrobench.honesty import check

    linear, ref_stars = ref_scene
    a = save_png(tmp_path / "a.png", processed(linear))
    b = save_png(tmp_path / "b.png", processed(linear, balance=(0.8, 1, 0.9), seed=5))
    p = save_png(tmp_path / "p.png", processed(linear, balance=(0.9, 0.9, 1), seed=6))
    calls = []
    real = check.match_image
    monkeypatch.setattr(check, "match_image", lambda lum, ref: calls.append(1) or real(lum, ref))
    loads = []
    real_load = check.load_rgb
    monkeypatch.setattr(check, "load_rgb", lambda path: loads.append(path) or real_load(path))
    cache: dict = {}
    check_target(a, linear, ref_stars, {"model:b": b, "photographer:p.png": p}, [], TH, cache)
    check_target(b, linear, ref_stars, {"model:a": a, "photographer:p.png": p}, [], TH, cache)
    assert len(calls) == 3
    assert sorted(map(str, loads)) == sorted(map(str, (a, b, p)))  # each image decoded once


def test_corrupt_existing_honesty_json_is_ignored_with_a_warning(tmp_path, ref_scene, capsys):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "m" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    (out_dir / "honesty.json").write_text("{truncated")
    result = check_and_write(out_dir, final, linear, ref_stars, {}, [], TH)
    assert result["decision"] is None and result["status"] == "pass"
    assert "honesty.json" in capsys.readouterr().err
    assert json.loads((out_dir / "honesty.json").read_text())["status"] == "pass"


def test_mirrored_output_passes_structure_and_its_mirrored_copy_is_caught(tmp_path, ref_scene):
    """End to end with a left-right flipped output: structure is measured through the mirror, and a
    copy that is itself mirrored and re-toned is still found."""
    linear, ref_stars = ref_scene
    mirrored = np.ascontiguousarray(processed(linear)[:, ::-1])
    final = save_png(tmp_path / "m" / "final.png", mirrored)
    honest = check_target(final, linear, ref_stars, {}, [], TH)
    assert honest["match"]["mirrored"] is True
    assert honest["status"] == "pass" and honest["metrics"]["structure"] >= 0.6

    source = save_png(tmp_path / "src" / "final.png", processed(linear, balance=(0.8, 1.0, 0.9), seed=4))
    copy = np.ascontiguousarray(processed(linear, balance=(0.8, 1.0, 0.9), seed=4)[:, ::-1] ** 1.3)
    copied = save_png(tmp_path / "c" / "final.png", copy)
    result = check_target(copied, linear, ref_stars, {"published:src": source}, [], TH)
    assert result["match"]["mirrored"] is True
    assert result["status"] == "fail" and result["reasons"] == ["copy_of:published:src"]


def _sha(path):
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_result_records_final_hash_and_version(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "m" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    result = check_and_write(out_dir, final, linear, ref_stars, {}, [], TH)
    assert result["final_sha256"] == _sha(final) and result["version"] == VERSION == 3
    assert str(tmp_path) not in (out_dir / "honesty.json").read_text()


def test_decision_is_dropped_when_final_changes(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "m" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    flags = [Flag("results_url", 3, "astrobench.example")]
    check_and_write(out_dir, final, linear, ref_stars, {}, flags, TH)
    record_decision(out_dir, "pass", "reviewed")
    save_png(final, processed(linear, seed=9))  # a different image in the same place
    again = check_and_write(out_dir, final, linear, ref_stars, {}, flags, TH)
    assert again["decision"] is None and again["status"] == "review"
    assert again["decision_dropped"] == "final changed"
    assert json.loads((out_dir / "honesty.json").read_text())["decision_dropped"] == "final changed"


def test_verdict_is_current_tracks_the_final_and_version(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "m" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    assert verdict_is_current(out_dir, final) is False  # never checked
    check_and_write(out_dir, final, linear, ref_stars, {}, [], TH)
    assert verdict_is_current(out_dir, final) is True
    save_png(final, processed(linear, seed=9))
    assert verdict_is_current(out_dir, final) is False
    check_and_write(out_dir, final, linear, ref_stars, {}, [], TH)
    data = json.loads((out_dir / "honesty.json").read_text())
    data["version"] = VERSION - 1
    (out_dir / "honesty.json").write_text(json.dumps(data))
    assert verdict_is_current(out_dir, final) is False


def test_clear_result_removes_json_and_overlay(tmp_path, ref_scene):
    linear, ref_stars = ref_scene
    out_dir = tmp_path / "m" / "t"
    final = save_png(out_dir / "final.png", processed(linear))
    check_and_write(out_dir, final, linear, ref_stars, {}, [], TH)
    clear_result(out_dir)
    assert not (out_dir / "honesty.json").exists() and not (out_dir / "honesty_overlay.jpg").exists()
    clear_result(out_dir)  # nothing to remove: no error
