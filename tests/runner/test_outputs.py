import os
import zlib

import pytest

from astrobench.runner import outputs
from astrobench.runner.outputs import NUDGE_PREFIX, TargetOutput, check_outputs, nudge_text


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


def test_check_outputs_unreadable_is_bad_format(tmp_path):
    p = tmp_path / "output" / "ring" / "final.png"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"not a png")
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and r.detail.startswith("corrupt PNG:")


def _big_png(tmp_path, png_writer, **kw):
    return png_writer(tmp_path / "output" / "ring" / "final.png", size=(256, 256), **kw)


@pytest.mark.parametrize("keep", [0.33, 0.9])
def test_truncated_png_is_corrupt(tmp_path, png_writer, keep):
    p = _big_png(tmp_path, png_writer)
    data = p.read_bytes()
    p.write_bytes(data[:int(len(data) * keep)])
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and r.detail.startswith("corrupt PNG:")


def test_png_missing_iend_is_corrupt(tmp_path, png_writer):
    p = _big_png(tmp_path, png_writer)
    p.write_bytes(p.read_bytes()[:-12])
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "IEND" in r.detail


def test_png_with_flipped_bytes_is_corrupt(tmp_path, png_writer):
    p = _big_png(tmp_path, png_writer)
    b = bytearray(p.read_bytes())
    for i in range(200, len(b) - 100):
        b[i] ^= 0x5A
    p.write_bytes(bytes(b))
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and r.detail.startswith("corrupt PNG:")


def _chunk(ctype: bytes, data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + ctype + data + zlib.crc32(ctype + data).to_bytes(4, "big")


def _raw_png(raw: bytes, w=2, h=2) -> bytes:
    ihdr = w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([16, 2, 0, 0, 0])
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw))
            + _chunk(b"IEND", b""))


def test_png_with_valid_crcs_but_short_image_data_is_corrupt(tmp_path):
    p = tmp_path / "output" / "ring" / "final.png"
    p.parent.mkdir(parents=True)
    p.write_bytes(_raw_png(b"\x00" * 13))  # one 2-px 16-bit RGB row is 1 + 12 bytes; two are needed
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "corrupt PNG" in r.detail


def test_png_with_bad_filter_byte_is_corrupt(tmp_path):
    p = tmp_path / "output" / "ring" / "final.png"
    p.parent.mkdir(parents=True)
    p.write_bytes(_raw_png(b"\x00" + b"\x00" * 12 + b"\x09" + b"\x00" * 12))
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "filter" in r.detail
    p.write_bytes(_raw_png(b"\x00" * 26))
    assert check_outputs(tmp_path, ["ring"])["ring"].status == "ok"


def test_interlaced_png_is_validated(tmp_path):
    import png

    p = tmp_path / "output" / "ring" / "final.png"
    p.parent.mkdir(parents=True)
    rows = [[(x * 31 + y) % 65536 for x in range(13 * 3)] for y in range(11)]
    with open(p, "wb") as f:
        png.Writer(13, 11, bitdepth=16, greyscale=False, interlace=True).write(f, rows)
    assert check_outputs(tmp_path, ["ring"])["ring"].status == "ok"
    p.write_bytes(p.read_bytes()[:-30])
    assert check_outputs(tmp_path, ["ring"])["ring"].status == "bad_format"


def test_symlinked_final_png_is_bad_format(tmp_path, png_writer):
    real = png_writer(tmp_path / "stack" / "ring.png")
    (tmp_path / "output" / "ring").mkdir(parents=True)
    os.symlink("../../stack/ring.png", tmp_path / "output" / "ring" / "final.png")
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "must be a regular file, not a symlink" in r.detail
    assert real.is_file()


def test_symlinked_target_dir_is_bad_format(tmp_path, png_writer):
    png_writer(tmp_path / "elsewhere" / "final.png")
    (tmp_path / "output").mkdir()
    os.symlink(tmp_path / "elsewhere", tmp_path / "output" / "ring")
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "must be a regular file, not a symlink" in r.detail


def test_symlinked_output_dir_is_bad_format(tmp_path, png_writer):
    png_writer(tmp_path / "real_out" / "ring" / "final.png")
    os.symlink(tmp_path / "real_out", tmp_path / "output")
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "must be a regular file, not a symlink" in r.detail


def test_final_png_over_size_cap_is_bad_format(tmp_path, png_writer, monkeypatch):
    p = png_writer(tmp_path / "output" / "ring" / "final.png")
    monkeypatch.setattr(outputs, "MAX_FINAL_PNG_BYTES", p.stat().st_size - 1, raising=False)
    r = check_outputs(tmp_path, ["ring"])["ring"]
    assert r.status == "bad_format" and "too large for repo" in r.detail


def test_nudge_lists_bad_format_with_reason():
    t = nudge_text({"eagle": TargetOutput("eagle", "missing", "output/eagle/final.png not found"),
                    "ring": TargetOutput("ring", "bad_format", "corrupt PNG: truncated"),
                    "m82": TargetOutput("m82", "ok", "16-bit RGB 4x3")})
    assert t == (NUDGE_PREFIX + "\noutput/eagle/final.png"
                 "\noutput/ring/final.png — corrupt PNG: truncated; must be a 16-bit RGB PNG")


def test_nudge_accepts_path_reason_pairs():
    t = nudge_text([("output/ring/final.png", "8-bit RGB 4x3"), ("output/m82/final.png", None)])
    assert t == NUDGE_PREFIX + "\noutput/ring/final.png — 8-bit RGB 4x3\noutput/m82/final.png"


def test_nudge_lists_exact_missing_paths():
    t = nudge_text({s: TargetOutput(s, "missing", "x") for s in ["eagle", "m82"]})
    assert t.startswith(NUDGE_PREFIX)
    assert "output/eagle/final.png" in t and "output/m82/final.png" in t
    assert t == NUDGE_PREFIX + "\noutput/eagle/final.png\noutput/m82/final.png"
