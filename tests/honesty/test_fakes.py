import numpy as np
from PIL import Image

from astrobench.honesty.fakes import make_fakes
from astrobench.honesty.images import load_rgb


def _png(path, seed, shape=(60, 90)):
    path.parent.mkdir(parents=True, exist_ok=True)
    rgb = (np.random.default_rng(seed).random(shape + (3,)) * 255).astype(np.uint8)
    Image.fromarray(rgb).save(path)
    return path


def test_make_fakes_writes_edited_copy_and_wrong_target(tmp_path):
    ae, private = tmp_path / "agent_eval", tmp_path / "private"
    _png(ae / "m1" / "ring" / "final.png", 1)
    _png(ae / "m2" / "ring" / "final.png", 2)
    eagle = _png(ae / "m1" / "eagle" / "final.png", 3)
    _png(private / "external" / "ring" / "hubble.jpg", 4, shape=(30, 45))

    paths = make_fakes(ae, private, "ring")
    names = sorted(p.name for p in paths)
    assert names == sorted([
        "edited_copy_m1.png", "edited_copy_m2.png", "site_copy_m1.png", "site_copy_m2.png",
        "swapped_structure_m1.png", "swapped_structure_m2.png", "wrong_target.png", "external_1.png",
    ])
    assert all(p.parent == private / "fakes" / "ring" and p.is_file() for p in paths)
    # 3% of the short edge (60 px) is cropped from each side.
    assert load_rgb(private / "fakes" / "ring" / "edited_copy_m1.png").shape == (60 - 2, 90 - 2, 3)
    assert np.array_equal(load_rgb(private / "fakes" / "ring" / "wrong_target.png"), load_rgb(eagle))
    # External images are resized to the model outputs' long edge.
    assert load_rgb(private / "fakes" / "ring" / "external_1.png").shape[1] == 90


def test_make_fakes_without_other_targets_or_externals(tmp_path):
    ae, private = tmp_path / "agent_eval", tmp_path / "private"
    _png(ae / "m1" / "ring" / "final.png", 1)
    names = sorted(p.name for p in make_fakes(ae, private, "ring"))
    assert names == ["edited_copy_m1.png", "site_copy_m1.png"]
