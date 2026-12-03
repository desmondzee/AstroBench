from pathlib import Path

import pytest

from astrobench.targets import load_targets

REPO = Path(__file__).resolve().parents[1]

EXAMPLE = """\
[[target]]
slug = "eagle"
name = "Eagle Nebula (M16)"
exclude = []
[target.lights]
L = "Eagle Nebula/subs/2025-06-27/L"
[target.flats]

[calibration]
bias = "Calibration/Bias"
[calibration.darks]
"120s" = "Calibration/Darks/120"
"""


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "targets.toml"
    p.write_text(text)
    return p


def test_load_targets_parses_targets_and_calibration(tmp_path):
    targets, calib = load_targets(_write(tmp_path, EXAMPLE))
    assert targets[0].slug == "eagle" and targets[0].name == "Eagle Nebula (M16)"
    assert targets[0].lights == {"L": ["Eagle Nebula/subs/2025-06-27/L"]}
    assert targets[0].flats == {} and targets[0].exclude == ()
    assert calib.darks == {"120s": ["Calibration/Darks/120"]}
    assert calib.bias == ["Calibration/Bias"]


def test_load_targets_accepts_lists_for_lights_and_calibration(tmp_path):
    text = """\
[[target]]
slug = "ring"
name = "Ring Nebula (M57)"
exclude = ["*(2).fits"]
[target.lights]
H = ["a/H", "b/H"]

[calibration]
bias = ["bias1", "bias2"]
[calibration.darks]
"300s" = ["d1", "d2"]
"""
    targets, calib = load_targets(_write(tmp_path, text))
    assert targets[0].lights == {"H": ["a/H", "b/H"]}
    assert targets[0].flats == {}
    assert targets[0].exclude == ("*(2).fits",)
    assert calib.darks == {"300s": ["d1", "d2"]}
    assert calib.bias == ["bias1", "bias2"]


def test_load_targets_rejects_duplicate_slugs(tmp_path):
    text = EXAMPLE.replace("[calibration]", '[[target]]\nslug = "eagle"\nname = "again"\n[target.lights]\nL = "x"\n\n[calibration]')
    with pytest.raises(ValueError, match="duplicate slug"):
        load_targets(_write(tmp_path, text))



def test_repo_targets_toml_has_the_five_targets_with_relative_paths():
    targets, calib = load_targets(REPO / "data" / "targets.toml")
    assert [t.slug for t in targets] == ["california", "eagle", "pleiades", "m82", "ring"]
    paths = [p for t in targets for d in (t.lights, t.flats) for ps in d.values() for p in ps]
    paths += [p for ps in calib.darks.values() for p in ps] + list(calib.bias)
    assert paths
    for p in paths:
        assert not p.startswith("/"), p
        assert ".." not in Path(p).parts, p
    assert set(calib.darks) == {"30s", "60s", "90s", "120s", "180s", "300s"}
    for t in targets:
        assert t.blurb and "\n" not in t.blurb, t.slug


def test_load_targets_reads_optional_one_line_blurb(tmp_path):
    targets, _ = load_targets(_write(tmp_path, EXAMPLE))
    assert targets[0].blurb == ""
    text = EXAMPLE.replace('exclude = []', 'exclude = []\nblurb = "The Pillars of Creation."')
    targets, _ = load_targets(_write(tmp_path, text))
    assert targets[0].blurb == "The Pillars of Creation."
    with pytest.raises(ValueError, match="blurb"):
        load_targets(_write(tmp_path, EXAMPLE.replace('exclude = []', 'exclude = []\nblurb = """two\nlines"""')))


def _one_light(path: str, slug: str = "eagle", filt: str = "L") -> str:
    return f'[[target]]\nslug = "{slug}"\nname = "E"\n[target.lights]\n"{filt}" = "{path}"\n'


@pytest.mark.parametrize("path", [
    "Ring Nebula/process/H", "Ring Nebula/Process/H", "Eagle/clean", "Eagle/PixInsight/L", "Calibration/masters",
    "Eagle/jpeg", "Pleiades/_duplicates/L", "Ring Nebula/subs/pp_H", "Ring Nebula/subs/r_H",
    "../outside", "a/../../b", "/abs/path", "",
])
def test_load_targets_rejects_unsafe_or_processed_source_paths(tmp_path, path):
    with pytest.raises(ValueError):
        load_targets(_write(tmp_path, _one_light(path)))


def test_load_targets_rejects_processed_calibration_paths(tmp_path):
    text = _one_light("Eagle/L") + '\n[calibration]\nbias = "Calibration/Bias/masters"\n'
    with pytest.raises(ValueError, match="masters"):
        load_targets(_write(tmp_path, text))


@pytest.mark.parametrize("slug", ["Eagle", "-eagle", "ea gle", "../x", "a/b", "eagle_1", ""])
def test_load_targets_rejects_bad_slugs(tmp_path, slug):
    with pytest.raises(ValueError, match="slug"):
        load_targets(_write(tmp_path, _one_light("Eagle/L", slug=slug)))


@pytest.mark.parametrize("filt", ["../x", "a/b", ".hidden", ""])
def test_load_targets_rejects_unsafe_group_names(tmp_path, filt):
    with pytest.raises(ValueError):
        load_targets(_write(tmp_path, _one_light("Eagle/L", filt=filt)))
