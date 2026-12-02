import json

from astrobench.cli import main

CONFIG = """\
[[target]]
slug = "eagle"
name = "Eagle Nebula (M16)"
[target.lights]
L = "lightsL"

[calibration]
bias = "bias"
[calibration.darks]
"120s" = "darks120"
"""


def test_cli_data_pack_then_headers(tmp_path, make_fits, capsys):
    src, dst = tmp_path / "src", tmp_path / "dst"
    make_fits(src / "lightsL" / "a.fits", seed=1)
    make_fits(src / "darks120" / "d.fits", seed=2)
    make_fits(src / "bias" / "b.fits", exptime=0.0001, seed=3)
    cfg = tmp_path / "targets.toml"
    cfg.write_text(CONFIG)

    assert main(["data", "pack", "--source", str(src), "--dest", str(dst), "--config", str(cfg)]) == 0
    assert len(json.loads((dst / "manifest.json").read_text())) == 3
    capsys.readouterr()

    assert main(["data", "headers", str(dst)]) == 0
    out = capsys.readouterr().out
    assert "`eagle/lights/L`" in out and "`calibration/darks/120s`" in out
