from astrobench.runner.outputs import NUDGE_PREFIX, check_outputs, nudge_text


def test_check_outputs_ok_for_16bit_rgb(tmp_path, png_writer):
    png_writer(tmp_path / "output" / "ring" / "final.png", bitdepth=16)
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "ok" and r.slug == "ring"


def test_check_outputs_flags_8bit_as_bad_format(tmp_path, png_writer):
    png_writer(tmp_path / "output" / "ring" / "final.png", bitdepth=8)
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "8-bit" in r.detail


def test_check_outputs_flags_rgba_and_greyscale(tmp_path, png_writer):
    png_writer(tmp_path / "output" / "ring" / "final.png", bitdepth=16, alpha=True)
    png_writer(tmp_path / "output" / "m82" / "final.png", bitdepth=16, greyscale=True)
    out = check_outputs(tmp_path, ["ring", "m82"])
    assert out["ring"].status == "bad_format" and "RGBA" in out["ring"].detail
    assert out["m82"].status == "bad_format" and "greyscale" in out["m82"].detail


def test_check_outputs_missing_and_near_miss_paths(tmp_path, png_writer):
    png_writer(tmp_path / "output" / "Ring" / "final.png")
    png_writer(tmp_path / "output" / "ring" / "final.PNG")
    assert check_outputs(tmp_path, ["ring"])["ring"].status == "missing"


def test_check_outputs_missing_when_nothing_written(tmp_path):
    assert check_outputs(tmp_path, ["ring"])["ring"].status == "missing"


def test_check_outputs_unreadable_is_missing(tmp_path):
    p = tmp_path / "output" / "ring" / "final.png"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"not a png")
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "missing" and "unreadable" in r.detail


def test_nudge_lists_exact_missing_paths():
    t = nudge_text(["eagle", "m82"])
    assert t.startswith(NUDGE_PREFIX)
    assert "output/eagle/final.png" in t and "output/m82/final.png" in t
    assert t == NUDGE_PREFIX + "\noutput/eagle/final.png\noutput/m82/final.png"
