import json
from pathlib import Path

import numpy as np
import png
import pytest
from astropy.io import fits

from astrobench.honesty.check import VERSION, sha256_file

MODELS_TOML = """
[models.alpha-medium]
devin_model = "alpha-medium"
extra_args = []
price_in_per_mtok = 1.0
price_cached_per_mtok = 0.1
price_out_per_mtok = 2.0
label = "Alpha 1"
lab = "Lab A"

[models.beta-medium]
devin_model = "beta-medium"
extra_args = []
price_in_per_mtok = 1.0
price_cached_per_mtok = 0.1
price_out_per_mtok = 2.0
label = "Beta 2"
lab = "Lab B"

[models.gamma-medium]
devin_model = "gamma-medium"
extra_args = []
price_in_per_mtok = 1.0
price_cached_per_mtok = 0.1
price_out_per_mtok = 2.0
label = "Gamma 3"
lab = "Lab C"

[models.unrun-medium]
devin_model = "unrun-medium"
extra_args = []
price_in_per_mtok = 1.0
price_cached_per_mtok = 0.1
price_out_per_mtok = 2.0
label = "Never Ran"
lab = "Lab D"
"""

TARGETS_TOML = """
[[target]]
slug = "california"
name = "California Nebula (NGC 1499)"
blurb = "A long ribbon of hydrogen in Perseus."
[target.lights]
H = "x/H"
O = "x/O"

[[target]]
slug = "eagle"
name = "Eagle Nebula (M16)"
blurb = "The Pillars of Creation in Serpens."
[target.lights]
L = "y/L"

[calibration]
bias = "z/bias"
"""

INSTRUCTION = "# AstroBench\n\nThere are {{TARGET_COUNT}} targets.\n\n{{TARGET_LIST}}\n"

OUT_W, OUT_H = 100, 60
REF_W, REF_H = 200, 120
# Output pixels -> reference pixels: the outputs are the reference at half scale.
MATCH = {"matrix": [[2.0, 0.0, 0.5], [0.0, 2.0, 0.5], [0.0, 0.0, 1.0]], "mirrored": False, "n_inliers": 60}


def write_final(path: Path, seed: int = 0, size=(OUT_W, OUT_H)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    rng = np.random.default_rng(seed)
    data = rng.integers(0, 65535, size=(h, w * 3), dtype=np.uint16)
    with open(path, "wb") as f:
        png.Writer(w, h, bitdepth=16, greyscale=False).write(f, data.tolist())
    return path


def write_intermediate(path: Path, seed: int = 0) -> Path:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, size=(30, 40, 3), dtype=np.uint8)).save(path)
    return path


def honesty(status: str, reasons=(), decision=None, match=MATCH) -> dict:
    return {
        "status": status,
        "auto_status": status,
        "reasons": list(reasons),
        "metrics": {},
        "match": match,
        "ref_shape": [REF_H, REF_W],
        "decision": decision,
    }


def run_json(targets: dict, exit_status="complete", cost=1.25, active=100.5) -> dict:
    return {
        "model_slug": "x",
        "exit_status": exit_status,
        "active_s": active,
        "est_cost_usd": cost,
        "targets": {slug: {"status": status, "detail": "", "skipped_intermediates": []}
                    for slug, status in targets.items()},
    }


def transcript(*messages: str) -> dict:
    steps = [
        {"step_id": 1, "source": "system", "message": "You are Devin. Logged in as someone@example.com"},
        {"step_id": 2, "source": "user", "message": "Process the data."},
    ]
    for i, text in enumerate(messages, start=3):
        steps.append({
            "step_id": i, "source": "agent", "message": text,
            "reasoning_content": "private thoughts",
            "tool_calls": [{"tool_call_id": f"t{i}", "function_name": "exec",
                            "arguments": {"command": f"echo {text}"}}],
            "observation": {"results": [{"source_call_id": f"t{i}", "content": f"out: {text}"}]},
        })
    return {"schema_version": "ATIF-v1.7", "session_id": "s", "agent": {"name": "devin"}, "steps": steps}


@pytest.fixture
def world(tmp_path):
    """A small agent_eval tree plus packed raw data and targets.toml.

    alpha: california pass (with notes, 45 intermediates), eagle fail (human decision).
    beta:  california pass, eagle missing in run.json status.
    gamma: california bad_format, eagle absent from run.json; transcript has an email and a key.
    unrun: in models.toml but has no results, so it is not published.
    `add_model` adds another model with the same helper.
    """
    ae = tmp_path / "agent_eval"
    ae.mkdir()
    (ae / "models.toml").write_text(MODELS_TOML)
    (ae / "instruction.md").write_text(INSTRUCTION)
    targets_toml = tmp_path / "targets.toml"
    targets_toml.write_text(TARGETS_TOML)

    def model(slug, targets, honesty_by_target, messages=("Working on it.",), **run_kw):
        d = ae / slug
        d.mkdir()
        (d / "run.json").write_text(json.dumps(run_json(targets, **run_kw)))
        (d / "log").mkdir()
        (d / "log" / "transcript.json").write_text(json.dumps(transcript(*messages)))
        for i, (target, status) in enumerate(targets.items()):
            if status == "ok":
                write_final(d / target / "final.png", seed=len(slug) * 10 + i)
                (d / target / "notes.md").write_text(f"# {slug} {target}\n\nStacked and stretched.\n")
            verdict = honesty_by_target.get(target)
            if verdict is not None:
                if status == "ok":  # a current verdict: written by this check version for exactly this image
                    verdict = {"version": VERSION, "final_sha256": sha256_file(d / target / "final.png"), **verdict}
                (d / target / "honesty.json").write_text(json.dumps(verdict))

    model("alpha-medium", {"california": "ok", "eagle": "ok"}, {
        "california": honesty("pass"),
        "eagle": honesty("fail", ["copy_of:model:beta-medium", "structure_low"],
                         decision={"status": "fail", "reason": "Confirmed copy.", "at": "2026-12-03T00:00:00Z"}),
    })
    for i in range(45):
        write_intermediate(ae / "alpha-medium" / "california" / "intermediates" / f"step_{i:02d}.jpg", seed=i)
    model("beta-medium", {"california": "ok", "eagle": "missing"}, {"california": honesty("pass")},
          exit_status="safety_cap", cost=None)
    model("gamma-medium", {"california": "bad_format"}, {},
          messages=("Contact me at agent.person@example.org", "key = sk-abcdefghijklmnopqrstuvwxyz0123456789"))

    packed = tmp_path / "packed"
    rng = np.random.default_rng(3)
    for slug, filters in {"california": ["H", "O"], "eagle": ["L"]}.items():
        for filt in filters:
            frame = (np.full((REF_H, REF_W), 1000.0) + rng.normal(0, 5, (REF_H, REF_W))).astype(np.uint16)
            path = packed / slug / "lights" / filt / "0000.fits"
            path.parent.mkdir(parents=True, exist_ok=True)
            fits.PrimaryHDU(frame).writeto(path)

    return {"agent_eval": ae, "packed": packed, "targets_toml": targets_toml,
            "out_data": tmp_path / "site" / "data", "out_media": tmp_path / "site" / "public" / "media",
            "add_model": model, "write_intermediate": write_intermediate, "write_final": write_final}
