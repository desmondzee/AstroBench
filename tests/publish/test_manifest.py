import json
from pathlib import Path

import pytest
from PIL import Image

from astrobench.cli import main
from astrobench.publish.derive import hero_id, vote_id
from astrobench.publish.manifest import build, reduce_transcript

SALT = "test-salt"
REPO = Path(__file__).resolve().parents[2]


def _build(world, salt=SALT):
    build(world["agent_eval"], world["packed"], world["out_data"], world["out_media"], salt,
          targets_toml=world["targets_toml"])
    manifest = json.loads((world["out_data"] / "manifest.json").read_text())
    index = json.loads((world["out_data"] / "vote-index.json").read_text())
    return manifest, index


def _run(manifest, model, target):
    [run] = [r for r in manifest["runs"] if r["model"] == model and r["target"] == target]
    return run


def test_build_excludes_non_pass_from_vote_index(world):
    world["add_model"]("delta-medium", {"california": "ok", "eagle": "ok"},
                       {"eagle": {"status": "review", "reasons": ["flag:image_download"], "match": None,
                                  "decision": None, "ref_shape": [120, 200]}})
    (world["agent_eval"] / "models.toml").write_text(
        (world["agent_eval"] / "models.toml").read_text()
        + '\n[models.delta-medium]\ndevin_model = "d"\nextra_args = []\nprice_in_per_mtok = 1.0\n'
          'price_cached_per_mtok = 0.1\nprice_out_per_mtok = 2.0\nlabel = "Delta"\nlab = "Lab D"\n')
    manifest, index = _build(world)

    passing = {(r["model"], r["target"]) for r in manifest["runs"] if r["status"] == "pass"}
    assert passing == {("alpha-medium", "california"), ("beta-medium", "california")}
    assert {(v["model"], v["target"]) for v in index.values()} == passing
    assert set(index) == {vote_id(m, t, SALT) for m, t in passing}

    media = world["out_media"]
    for vid, entry in index.items():
        with Image.open(media / "v" / f"{vid}.webp") as im:
            assert im.size == (entry["w"], entry["h"]) == (100, 60)
        assert (media / "z" / f"{vid}.webp").is_file()
    # Non-pass runs never get vote or zoom images, or a hero.
    for model, target in [("alpha-medium", "eagle"), ("delta-medium", "california"), ("delta-medium", "eagle")]:
        vid = vote_id(model, target, SALT)
        assert not (media / "v" / f"{vid}.webp").exists() and not (media / "z" / f"{vid}.webp").exists()
        assert "hero" not in _run(manifest, model, target)
    assert len(list((media / "v").iterdir())) == 2 and len(list((media / "h").iterdir())) == 2

    # An ok run with no honesty.json is "review" (not yet checked); one with a review verdict keeps its reasons.
    unchecked = _run(manifest, "delta-medium", "california")
    assert unchecked["status"] == "review" and unchecked["reasons"] == ["not_checked"]
    flagged = _run(manifest, "delta-medium", "eagle")
    assert flagged["status"] == "review" and flagged["reasons"] == ["flag:image_download"]
    assert flagged["display"] == "runs/delta-medium/eagle/final.webp"
    assert flagged["raw"] == "runs/delta-medium/eagle/raw.webp"  # unwarped: no star match
    assert (media / flagged["raw"]).is_file()


def test_build_manifest_lists_dnf_and_fail_runs(world):
    manifest, _ = _build(world)
    statuses = {(r["model"], r["target"]): r["status"] for r in manifest["runs"]}
    assert statuses == {
        ("alpha-medium", "california"): "pass",
        ("alpha-medium", "eagle"): "fail",
        ("beta-medium", "california"): "pass",
        ("beta-medium", "eagle"): "missing",
        ("gamma-medium", "california"): "bad_format",
        ("gamma-medium", "eagle"): "missing",  # absent from run.json
    }
    fail = _run(manifest, "alpha-medium", "eagle")
    assert fail["reasons"] == ["copy_of:model:beta-medium", "structure_low"]
    assert fail["decisionReason"] == "Confirmed copy."
    assert fail["display"] == "runs/alpha-medium/eagle/final.webp" and (fail["width"], fail["height"]) == (100, 60)
    for model, target in [("beta-medium", "eagle"), ("gamma-medium", "california"), ("gamma-medium", "eagle")]:
        dnf = _run(manifest, model, target)
        assert (dnf["display"], dnf["raw"], dnf["width"], dnf["height"]) == ("", "", 0, 0)
        assert dnf["reasons"] == [] and dnf["decisionReason"] is None

    # Models: only those with results, labelled from models.toml, in registry order.
    assert [m["slug"] for m in manifest["models"]] == ["alpha-medium", "beta-medium", "gamma-medium"]
    beta = manifest["models"][1]
    assert beta == {"slug": "beta-medium", "label": "Beta 2", "lab": "Lab B", "estCostUsd": None,
                    "activeS": 100.5, "exitStatus": "safety_cap"}

    # Targets carry the blurb and their raw previews, one per filter.
    california = manifest["targets"][0]
    assert california["description"] == "A long ribbon of hydrogen in Perseus."
    assert california["rawPreviews"] == ["targets/california/raw-H.webp", "targets/california/raw-O.webp"]
    for path in california["rawPreviews"]:
        assert (world["out_media"] / path).is_file()

    assert "There are 2 targets." in manifest["instructionMd"]
    assert "- `eagle` — Eagle Nebula (M16)" in manifest["instructionMd"]

    passed = _run(manifest, "alpha-medium", "california")
    assert passed["notes"].startswith("# alpha-medium california")
    assert passed["raw"] == "runs/alpha-medium/california/raw.webp"
    with Image.open(world["out_media"] / passed["raw"]) as im:
        assert im.size == (100, 60)
    assert passed["hero"] == f"h/{hero_id('alpha-medium', 'california', SALT)}.webp"
    assert (world["out_media"] / passed["hero"]).read_bytes() == (world["out_media"] / passed["display"]).read_bytes()


def test_intermediates_capped_at_40_evenly_in_build(world):
    manifest, _ = _build(world)
    run = _run(manifest, "alpha-medium", "california")
    assert run["intermediates"] == [f"runs/alpha-medium/california/i/{n}.webp" for n in range(40)]
    for path in run["intermediates"]:
        assert (world["out_media"] / path).is_file()


def test_build_scrubs_email_from_transcript(world):
    manifest, _ = _build(world)
    assert manifest["transcripts"] == {m: f"runs/{m}/transcript.json"
                                       for m in ["alpha-medium", "beta-medium", "gamma-medium"]}
    text = (world["out_media"] / "runs/gamma-medium/transcript.json").read_text()
    assert "agent.person@example.org" not in text and "<redacted-email>" in text
    assert "sk-abcdefghijklmnopqrstuvwxyz0123456789" not in text
    steps = json.loads(text)
    assert all(set(s) == {"role", "text", "tools"} for s in steps)
    assert "someone@example.com" not in text  # system steps are dropped entirely
    assert "private thoughts" not in text


def test_reduce_transcript_shape_and_caps():
    long = "x" * 5000
    atif = {"steps": [
        {"source": "system", "message": "harness prompt"},
        {"source": "user", "message": "Do the task."},
        {"source": "agent", "message": long,
         "tool_calls": [{"function_name": "exec", "arguments": {"command": long, "n": 3, "list": [long]}},
                        {"function_name": "apply_patch", "arguments": "*** patch " + long}],
         "observation": {"results": [{"content": "line one"}, {"content": long}]}},
    ]}
    steps = reduce_transcript(atif)
    assert [s["role"] for s in steps] == ["user", "agent", "tool"]
    agent = steps[1]
    assert len(agent["text"]) == 2000 and agent["text"].endswith("…")
    assert [t["name"] for t in agent["tools"]] == ["exec", "apply_patch"]
    args = agent["tools"][0]["args"]
    assert len(args["command"]) == 2000 and args["n"] == 3 and len(args["list"][0]) == 2000
    assert len(agent["tools"][1]["args"]) == 2000
    assert steps[2]["text"].startswith("line one") and len(steps[2]["text"]) == 2000
    assert steps[2]["tools"] == []


def test_build_requires_salt_env(world, monkeypatch, capsys):
    monkeypatch.delenv("VOTE_ID_SALT", raising=False)
    argv = ["publish", "build", "--agent-eval", str(world["agent_eval"]), "--packed", str(world["packed"]),
            "--targets-toml", str(world["targets_toml"]), "--out-data", str(world["out_data"]),
            "--out-media", str(world["out_media"])]
    assert main(argv) != 0
    assert "VOTE_ID_SALT" in capsys.readouterr().err
    assert not world["out_data"].exists() and not world["out_media"].exists()

    monkeypatch.setenv("VOTE_ID_SALT", "  ")
    assert main(argv) != 0

    monkeypatch.setenv("VOTE_ID_SALT", SALT)
    assert main(argv) == 0
    index = json.loads((world["out_data"] / "vote-index.json").read_text())
    assert vote_id("alpha-medium", "california", SALT) in index


def test_build_prunes_stale_media(world):
    stale = world["out_media"] / "v" / "0123456789abcdef0123.webp"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    unrelated = world["out_media"] / "keep.txt"
    unrelated.write_text("not ours")
    _build(world)
    assert not stale.exists()
    assert unrelated.exists()


def test_new_salt_changes_every_public_id(world):
    first, index1 = _build(world, salt="one")
    second, index2 = _build(world, salt="two")
    assert not set(index1) & set(index2)
    heroes = lambda m: {r["hero"] for r in m["runs"] if "hero" in r}  # noqa: E731
    assert not heroes(first) & heroes(second)
    assert len(list((world["out_media"] / "v").iterdir())) == 2  # the old round's files are pruned


def test_manifest_keys_match_site_fixture(world):
    manifest, index = _build(world)
    fixture = json.loads((REPO / "site/test/fixtures/manifest.json").read_text())

    assert set(manifest) == set(fixture)
    for section in ("targets", "models"):
        assert {frozenset(x) for x in manifest[section]} == {frozenset(x) for x in fixture[section]}, section
    # Runs: pass runs carry `hero`, others don't; key sets must match the fixture's per status group.
    def run_keys(m, passing):
        return {frozenset(r) for r in m["runs"] if (r["status"] == "pass") == passing}
    assert run_keys(manifest, True) == run_keys(fixture, True)
    assert run_keys(manifest, False) == run_keys(fixture, False)
    assert isinstance(manifest["instructionMd"], str)
    assert all(isinstance(v, str) for v in manifest["transcripts"].values())

    # Value types follow the fixture too.
    for section in ("targets", "models", "runs"):
        for ours in manifest[section]:
            theirs = next(x for x in fixture[section] if set(x) == set(ours))
            for key, value in ours.items():
                if value is None or theirs[key] is None:
                    continue
                assert isinstance(value, type(theirs[key])) or (
                    isinstance(value, (int, float)) and isinstance(theirs[key], (int, float))), (section, key)

    site_index = json.loads((REPO / "site/test/fixtures/vote-index.json").read_text())
    assert {frozenset(v) for v in index.values()} == {frozenset(v) for v in site_index.values()}


def test_run_status_mapping(tmp_path):
    from astrobench.publish.manifest import run_status

    final = tmp_path / "final.png"
    assert run_status(None, final, None) == ("missing", [], None)
    assert run_status({"status": "ok"}, final, None) == ("missing", [], None)  # ok but no final.png
    assert run_status({"status": "bad_format"}, final, None) == ("bad_format", [], None)
    final.write_bytes(b"png")
    assert run_status({"status": "infra_error"}, final, None) == ("missing", [], None)
    assert run_status({"status": "ok"}, final, None) == ("review", ["not_checked"], None)
    decided = {"status": "pass", "reasons": ["structure_low"], "decision": {"status": "pass", "reason": "Fine."}}
    assert run_status({"status": "ok"}, final, decided) == ("pass", ["structure_low"], "Fine.")
    with pytest.raises(ValueError, match="unknown status"):
        run_status({"status": "ok"}, final, {"status": "maybe"})


def test_repo_models_toml_labels_every_model():
    import tomllib

    registry = tomllib.loads((REPO / "agent_eval/models.toml").read_text())["models"]
    labels = {slug: (m["label"], m["lab"]) for slug, m in registry.items()}
    assert labels == {
        "claude-opus-5-5-medium": ("Claude Opus 5.5", "Anthropic"),
        "claude-fable-5-2-medium": ("Claude Fable 5.2", "Anthropic"),
        "gpt-6-2-sol-medium": ("GPT-6.2 Sol", "OpenAI"),
        "gpt-6-2-astra-medium": ("GPT-6.2 Astra", "OpenAI"),
        "gemini-4-carbon-medium": ("Gemini 4 Carbon", "Google"),
        "kimi-k3-1-pro-medium": ("Kimi K3.1 Pro", "Moonshot AI"),
        "grok-4-7-medium": ("Grok 4.7", "xAI"),
        "swe-2-1-medium": ("SWE-2.1", "Cognition"),
    }
