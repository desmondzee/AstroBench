import json
import shutil
from pathlib import Path

from astrobench.data.pack import pack_dataset
from astrobench.targets import Calibration, Target


def _eagle(lights=None, flats=None, exclude=()):
    return Target("eagle", "Eagle Nebula (M16)", lights or {"L": ["lightsL"]}, flats or {}, tuple(exclude))


CALIB = Calibration(darks={"120s": ["darks120"]}, bias=["bias"])


def _calib_files(src: Path, make_fits):
    make_fits(src / "darks120" / "d.fits", seed=10)
    make_fits(src / "bias" / "b.fits", exptime=0.0001, seed=11)


def test_pack_copies_lights_flats_darks_bias_into_layout(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "lightsL" / "a.fits", seed=1)
    make_fits(src / "flatsL" / "f.fits", exptime=1.0, seed=2)
    _calib_files(src, make_fits)
    files = pack_dataset(src, dst, [_eagle(flats={"L": ["flatsL"]})], CALIB)
    assert (dst / "eagle/lights/L/a.fits").exists()
    assert (dst / "eagle/flats/L/f.fits").exists()
    assert (dst / "calibration/darks/120s/d.fits").exists()
    assert (dst / "calibration/bias/b.fits").exists()
    manifest = json.loads((dst / "manifest.json").read_text())
    assert manifest[0].keys() == {"dest", "source", "sha256", "size"}
    assert sorted(m["dest"] for m in manifest) == sorted(f.dest for f in files) == [
        "calibration/bias/b.fits",
        "calibration/darks/120s/d.fits",
        "eagle/flats/L/f.fits",
        "eagle/lights/L/a.fits",
    ]
    a = next(m for m in manifest if m["dest"] == "eagle/lights/L/a.fits")
    assert a["source"] == "lightsL/a.fits"
    assert a["size"] == (dst / "eagle/lights/L/a.fits").stat().st_size


def test_pack_only_copies_fits(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "lightsL" / "a.fits")
    make_fits(src / "lightsL" / "c.FIT", seed=3)
    for name in ("x.png", "y.jpg", "z.xisf", "s.tif"):
        (src / "lightsL" / name).write_bytes(b"not fits")
    (src / "lightsL" / "sub").mkdir()
    make_fits(src / "lightsL" / "sub" / "nested.fits", seed=4)
    _calib_files(src, make_fits)
    pack_dataset(src, dst, [_eagle()], CALIB)
    assert sorted(p.name for p in (dst / "eagle/lights/L").iterdir()) == ["a.fits", "c.FIT"]


def test_pack_skips_zero_byte_and_excluded(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "lightsL" / "0000.fits", seed=1)
    make_fits(src / "lightsL" / "0000 (2).fits", seed=2)
    (src / "lightsL" / "_0030.fit").write_bytes(b"")
    _calib_files(src, make_fits)
    pack_dataset(src, dst, [_eagle(exclude=("*(2).fits",))], CALIB)
    assert not (dst / "eagle/lights/L/_0030.fit").exists()
    assert not (dst / "eagle/lights/L/0000 (2).fits").exists()
    assert (dst / "eagle/lights/L/0000.fits").exists()


def test_pack_keeps_both_on_name_collision(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "dirA" / "0000.fits", seed=1)
    make_fits(src / "dirB" / "0000.fits", seed=2)
    _calib_files(src, make_fits)
    files = pack_dataset(src, dst, [_eagle(lights={"L": ["dirA", "dirB"]})], CALIB)
    assert sorted(p.name for p in (dst / "eagle/lights/L").iterdir()) == ["0000.fits", "0000__1.fits"]
    by_dest = {f.dest: f.source for f in files}
    assert by_dest["eagle/lights/L/0000.fits"] == "dirA/0000.fits"
    assert by_dest["eagle/lights/L/0000__1.fits"] == "dirB/0000.fits"


def test_pack_collision_suffix_uses_lowest_free_n(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    for i, d in enumerate(("dirA", "dirB", "dirC")):
        make_fits(src / d / "0000.fits", seed=i + 1)
    _calib_files(src, make_fits)
    pack_dataset(src, dst, [_eagle(lights={"L": ["dirA", "dirB", "dirC"]})], CALIB)
    assert sorted(p.name for p in (dst / "eagle/lights/L").iterdir()) == [
        "0000.fits", "0000__1.fits", "0000__2.fits"]


def test_pack_dedupes_identical_files(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "dirA" / "0000.fits", seed=1)
    (src / "dirB").mkdir()
    shutil.copy2(src / "dirA" / "0000.fits", src / "dirB" / "0000.fits")
    _calib_files(src, make_fits)
    files = pack_dataset(src, dst, [_eagle(lights={"L": ["dirA", "dirB"]})], CALIB)
    assert [p.name for p in (dst / "eagle/lights/L").iterdir()] == ["0000.fits"]
    assert [f.dest for f in files].count("eagle/lights/L/0000.fits") == 1


def test_pack_multiple_calibration_dirs(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "lightsL" / "a.fits")
    make_fits(src / "d300a" / "0000.fits", seed=5)
    make_fits(src / "d300b" / "0000.fits", seed=6)
    make_fits(src / "bias" / "b.fits", seed=7)
    calib = Calibration(darks={"300s": ["d300a", "d300b"]}, bias=["bias"])
    pack_dataset(src, dst, [_eagle()], calib)
    assert sorted(p.name for p in (dst / "calibration/darks/300s").iterdir()) == ["0000.fits", "0000__1.fits"]


def test_pack_missing_source_dir_raises(tmp_path, make_fits):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _calib_files(src, make_fits)
    try:
        pack_dataset(src, dst, [_eagle(lights={"L": ["nope"]})], CALIB)
    except FileNotFoundError as e:
        assert "nope" in str(e)
    else:
        raise AssertionError("expected FileNotFoundError")
