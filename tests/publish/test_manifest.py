import json
from pathlib import Path

import pytest
from PIL import Image

from astrobench.cli import main
from astrobench.publish.derive import hero_id, vote_id
from astrobench.publish.manifest import build, reduce_transcript

SALT = "test-salt-abcdefghijklmnopqrstuvwxyz0123456789"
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
    # The hero is re-encoded, so it is not byte-identical to (and has a different ETag from) the display file.
    hero_bytes = (world["out_media"] / passed["hero"]).read_bytes()
    assert hero_bytes != (world["out_media"] / passed["display"]).read_bytes()
    with Image.open(world["out_media"] / passed["hero"]) as im:
        assert im.format == "WEBP" and im.size == (100, 60)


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

    monkeypatch.setenv("VOTE_ID_SALT", SALT[:31])  # too short to resist guessing
    assert main(argv) != 0
    err = capsys.readouterr().err
    assert "32" in err and "secrets.token_urlsafe(32)" in err

    monkeypatch.setenv("VOTE_ID_SALT", "ab" * 40)  # long, but only 2 distinct characters
    assert main(argv) != 0
    assert "16 distinct" in capsys.readouterr().err
    assert not world["out_data"].exists() and not world["out_media"].exists()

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
    first, index1 = _build(world, salt="one-" + SALT)
    second, index2 = _build(world, salt="two-" + SALT)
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


def _write_verdict(final, **overrides):
    from astrobench.honesty.check import VERSION, sha256_file

    verdict = {"status": "pass", "reasons": ["structure_low"], "version": VERSION,
               "final_sha256": sha256_file(final), "decision": {"status": "pass", "reason": "Fine."}, **overrides}
    (final.parent / "honesty.json").write_text(json.dumps(verdict))
    return verdict


def test_run_status_mapping(tmp_path):
    from astrobench.publish.manifest import run_status

    final = tmp_path / "final.png"
    assert run_status(None, final, None) == ("missing", [], None)
    assert run_status({"status": "ok"}, final, None) == ("missing", [], None)  # ok but no final.png
    assert run_status({"status": "bad_format"}, final, None) == ("bad_format", [], None)
    final.write_bytes(b"png")
    assert run_status({"status": "infra_error"}, final, None) == ("missing", [], None)
    assert run_status({"status": "ok"}, final, None) == ("review", ["not_checked"], None)
    decided = _write_verdict(final)
    assert run_status({"status": "ok"}, final, decided) == ("pass", ["structure_low"], "Fine.")
    bad = _write_verdict(final, status="maybe")
    with pytest.raises(ValueError, match="unknown status"):
        run_status({"status": "ok"}, final, bad)


def test_run_status_sends_stale_verdicts_to_review(tmp_path):
    from astrobench.honesty.check import VERSION
    from astrobench.publish.manifest import run_status

    final = tmp_path / "final.png"
    final.write_bytes(b"png")
    not_checked = ("review", ["not_checked"], None)

    # The image changed after the check (a human "pass" decision must not carry over to it).
    verdict = _write_verdict(final)
    final.write_bytes(b"a different png")
    assert run_status({"status": "ok"}, final, verdict) == not_checked

    # A verdict from an older check version, even for this exact image, is not trusted.
    verdict = _write_verdict(final, version=VERSION - 1)
    assert run_status({"status": "ok"}, final, verdict) == not_checked

    # A verdict with no hash or version at all (pre-v3) is stale too, and so is an unreadable one.
    (tmp_path / "honesty.json").write_text(json.dumps({"status": "pass", "reasons": []}))
    assert run_status({"status": "ok"}, final, {"status": "pass", "reasons": []}) == not_checked

    # Back to current: the verdict passes straight through.
    verdict = _write_verdict(final, status="fail", reasons=["copy_of:published:alpha"], decision=None)
    assert run_status({"status": "ok"}, final, verdict) == ("fail", ["copy_of:published:alpha"], None)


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
        "gemini-4-neon-medium": ("Gemini 4 Neon", "Google"),
    }


def test_build_rejects_short_salt(world):
    with pytest.raises(ValueError, match="32"):
        _build(world, salt="short")


def test_reduce_transcript_scrubs_secrets_stored_as_dict_values():
    api_key = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"  # 32 chars
    windsurf = "abcd" * 9  # 36 chars
    token = "t0k3n" * 6
    atif = {"steps": [{
        "source": "agent", "message": "Setting up.",
        "tool_calls": [
            {"function_name": "exec", "arguments": {
                "api_key": api_key,
                "env": {"WINDSURF_API_KEY": windsurf, "nested": [{"token": token}]},
                "owner@example.com": "a dict key holding an email",
            }},
            {"function_name": f"exec api_key={api_key}" + "x" * 3000, "arguments": None},
        ],
    }, {"source": "agent someone@example.com", "message": "done"}]}
    steps = reduce_transcript(atif)
    text = json.dumps(steps)
    for secret in (api_key, windsurf, token, "owner@example.com", "someone@example.com"):
        assert secret not in text, secret
    assert "<redacted-secret>" in text and "<redacted-email>" in text
    args = steps[0]["tools"][0]["args"]
    assert set(args) == {"api_key", "env", "<redacted-email>"}
    assert args["env"]["nested"][0]["token"] == "<redacted-secret>"
    long_name = steps[0]["tools"][1]["name"]
    assert len(long_name) <= 2000 and api_key not in long_name


def test_reduce_transcript_caps_keys_and_roles():
    atif = {"steps": [{"source": "r" * 5000, "message": "",
                       "tool_calls": [{"function_name": "f", "arguments": {"k" * 5000: 1}}]}]}
    [step] = reduce_transcript(atif)
    assert len(step["role"]) <= 2000
    assert all(len(k) <= 2000 for k in step["tools"][0]["args"])


def test_build_final_pass_removes_exact_secrets(world, monkeypatch, tmp_path):
    import astrobench.publish.manifest as manifest_mod

    secret = "plain-words-only"  # nothing heuristic would catch this
    redact = tmp_path / "redact.txt"
    redact.write_text(secret + "\n")
    # Even if the reduction let it through, the final pass over the serialised file removes it.
    leaky = [{"role": "agent", "text": f"pw {secret}", "tools": [{"name": "exec", "args": {"x": [secret]}}]}]
    monkeypatch.setattr(manifest_mod, "reduce_transcript", lambda atif, scrubber=None: leaky)
    notes = world["agent_eval"] / "alpha-medium" / "california" / "notes.md"
    notes.write_text(f"Used {secret} here.\n")
    build(world["agent_eval"], world["packed"], world["out_data"], world["out_media"], SALT,
          targets_toml=world["targets_toml"], redact_file=redact)
    text = (world["out_media"] / "runs/alpha-medium/transcript.json").read_text()
    assert secret not in text and "<redacted-secret>" in text
    assert secret not in (world["out_data"] / "manifest.json").read_text()


def test_build_transcript_scrub_survives_odd_values(world):
    transcript = world["agent_eval"] / "beta-medium" / "log" / "transcript.json"
    atif = json.loads(transcript.read_text())
    atif["steps"].append({"source": "agent", "message": "x", "tool_calls": [
        {"function_name": "exec", "arguments": {"WINDSURF_API_KEY": None, "n": 12345, "l": ["a"]}},
        {"function_name": "exec", "arguments": {"name": "WINDSURF_API_KEY", "value": "hunter2-Xk9vQ"}},
    ]})
    transcript.write_text(json.dumps(atif))
    _build(world)
    text = (world["out_media"] / "runs/beta-medium/transcript.json").read_text()
    assert "hunter2-Xk9vQ" not in text and '"n": 12345' in text


def test_missing_exit_status_is_incomplete(world):
    run = json.loads((world["agent_eval"] / "beta-medium" / "run.json").read_text())
    del run["exit_status"]
    (world["agent_eval"] / "beta-medium" / "run.json").write_text(json.dumps(run))
    manifest, _ = _build(world)
    assert manifest["models"][1]["exitStatus"] == "incomplete"


def test_rebuild_skips_fresh_derivatives(world, monkeypatch):
    import os

    import astrobench.publish.manifest as manifest_mod

    first, index1 = _build(world)
    media = world["out_media"]
    before = {p: p.stat().st_mtime_ns for p in media.rglob("*.webp")}

    def no_decode(*args, **kwargs):
        raise AssertionError("a fresh derivative was decoded again")

    monkeypatch.setattr(manifest_mod, "load_rgb", no_decode)
    monkeypatch.setattr(manifest_mod, "prepare_frame", no_decode)
    second, index2 = _build(world)
    assert second == first and index2 == index1
    assert {p: p.stat().st_mtime_ns for p in media.rglob("*.webp")} == before
    monkeypatch.undo()

    # Touching final.png without changing it regenerates nothing; new content regenerates that run only.
    final = world["agent_eval"] / "alpha-medium" / "california" / "final.png"
    os.utime(final, ns=(final.stat().st_atime_ns, max(before.values()) + 10**9))
    _build(world)
    assert {p: p.stat().st_mtime_ns for p in media.rglob("*.webp")} == before
    world["write_final"](final, seed=321)
    _build(world)
    display = media / "runs/alpha-medium/california/final.webp"
    assert display.stat().st_mtime_ns > before[display]
    assert (media / "runs/beta-medium/california/final.webp").stat().st_mtime_ns == \
        before[media / "runs/beta-medium/california/final.webp"]


def test_rebuild_redoes_intermediates_when_the_folder_changes(world):
    _build(world)
    folder = world["agent_eval"] / "alpha-medium" / "california" / "intermediates"
    for name in [p.name for p in sorted(folder.iterdir())][:10]:
        (folder / name).unlink()
    world["write_intermediate"](folder / "zzz_last.jpg", seed=99)
    manifest, _ = _build(world)
    run = _run(manifest, "alpha-medium", "california")
    assert len(run["intermediates"]) == 36
    assert not (world["out_media"] / "runs/alpha-medium/california/i/36.webp").exists()


def test_sixteen_bit_grey_intermediate_keeps_its_tones(world):
    import numpy as np
    import png

    folder = world["agent_eval"] / "beta-medium" / "california" / "intermediates"
    folder.mkdir(parents=True)
    ramp = (np.linspace(0, 65535, 64)[None, :].repeat(32, axis=0)).astype(np.uint16)
    with open(folder / "stack.png", "wb") as f:
        png.Writer(64, 32, bitdepth=16, greyscale=True).write(f, ramp.tolist())
    manifest, _ = _build(world)
    [path] = _run(manifest, "beta-medium", "california")["intermediates"]
    with Image.open(world["out_media"] / path) as im:
        grey = np.asarray(im.convert("L"), dtype=float)
    assert grey[:, :4].mean() < 20 and grey[:, -4:].mean() > 235 and 100 < grey[:, 28:36].mean() < 160


def test_rebuild_uses_source_fingerprints_not_just_mtimes(world):
    import os

    _build(world)
    media = world["out_media"]
    raw = media / "runs/alpha-medium/california/raw.webp"
    display = media / "runs/alpha-medium/california/final.webp"
    raw_made, display_made = raw.stat().st_mtime_ns, display.stat().st_mtime_ns

    # honesty.json edited in place with an old mtime: only the raw preview (which uses the match) is redone.
    honesty_path = world["agent_eval"] / "alpha-medium" / "california" / "honesty.json"
    old = honesty_path.stat()
    honesty = json.loads(honesty_path.read_text())
    honesty["match"]["matrix"][0][2] = 3.5
    honesty_path.write_text(json.dumps(honesty))
    os.utime(honesty_path, ns=(old.st_atime_ns, old.st_mtime_ns))
    _build(world)
    assert raw.stat().st_mtime_ns > raw_made and display.stat().st_mtime_ns == display_made

    # final.png replaced by different content but given its old mtime: everything from it is redone.
    final = world["agent_eval"] / "alpha-medium" / "california" / "final.png"
    old = final.stat()
    world["write_final"](final, seed=123)
    os.utime(final, ns=(old.st_atime_ns, old.st_mtime_ns))
    _build(world)
    assert display.stat().st_mtime_ns > display_made


def test_build_state_links_no_ids_to_models(world):
    _build(world)
    state = (world["out_media"] / ".build-state.json").read_text()
    index = json.loads((world["out_data"] / "vote-index.json").read_text())
    entries = json.loads(state)
    assert any(k.startswith("v/") for k in entries)
    # Values are salted hashes: the same source behind a vote image and a display image never shows.
    vid = next(iter(index))
    model, target = index[vid]["model"], index[vid]["target"]
    assert entries[f"v/{vid}.webp"] != entries[f"runs/{model}/{target}/final.webp"]
    assert "final.png" not in state and "agent_eval" not in state


# --- fix round 3: robustness ---------------------------------------------------------------------------------

def test_tool_result_parts_are_scrubbed_before_serialising():
    atif = {"steps": [{"source": "agent", "message": "x", "observation": {"results": [{"content": [
        {"type": "json", "data": {"api_key": ["abc12345"], "token": {"v": "def67890"}, "secret": 12345678}},
        {"type": "json", "data": {"name": "API_TOKEN", "value": "hunter2"}},
        {"type": "text", "text": "password: my secret phrase"},
    ]}]}}]}
    text = json.dumps(reduce_transcript(atif))
    for secret in ("abc12345", "def67890", "12345678", "hunter2", "secret phrase"):
        assert secret not in text


def test_role_tool_name_and_string_args_are_scrubbed():
    atif = {"steps": [{"source": "hunter2pass_role", "message": "hi", "tool_calls": [
        {"function_name": "sk-abcdefghijklmnopqrstuvwxyz0123", "arguments": '{"password": "hunter2"}'},
        "curl -u admin:hunter2 http://x",
    ]}]}
    [step] = reduce_transcript(atif)
    text = json.dumps(step)
    assert step["role"] == "other" and "hunter2" not in text and "sk-abcdefghij" not in text


@pytest.mark.parametrize("atif", [
    None, [], "steps", {"steps": None}, {"steps": "x"}, {"steps": [None, 3, "x", []]},
    {"steps": [{"source": "agent"}]},
    {"steps": [{"source": "agent", "message": None, "tool_calls": None, "observation": None}]},
    {"steps": [{"source": "agent", "message": 7, "tool_calls": ["x", None, 3], "observation": "x"}]},
    {"steps": [{"source": "agent", "observation": {"results": [None, "out", 5, {"content": None}]}}]},
    {"steps": [{"source": "agent", "observation": {"results": {"content": "not a list"}}}]},
    {"steps": [{"source": "agent", "observation": {"results": [{"content": [None, 1, {"type": "image"}]}]}}]},
    {"steps": [{"source": ["agent"], "message": {"text": "x"}, "tool_calls": {"function_name": "x"}}]},
])
def test_malformed_transcripts_are_coerced_not_raised(atif):
    steps = reduce_transcript(atif)
    json.dumps(steps, allow_nan=False)
    assert all(s["role"] in ("user", "agent", "other", "tool") for s in steps)


def test_nan_inf_and_deep_args_survive_the_build(world):
    path = world["agent_eval"] / "beta-medium" / "log" / "transcript.json"
    atif = json.loads(path.read_text())
    deep = "x"
    for _ in range(600):
        deep = {"a": deep}
    atif["steps"].append({"source": "agent", "message": "x", "tool_calls": [
        {"function_name": "f", "arguments": {"nan": float("nan"), "inf": float("inf"), "deep": deep}},
    ], "observation": {"results": [None, {"content": [{"type": "json", "data": {"v": float("-inf")}}]}]}})
    path.write_text(json.dumps(atif))  # json writes NaN/Infinity, which json.loads reads back as floats
    _build(world)
    text = (world["out_media"] / "runs/beta-medium/transcript.json").read_text()
    data = json.loads(text, parse_constant=lambda c: pytest.fail(f"non-standard JSON constant {c}"))
    args = data[-1]["tools"][0]["args"] if data[-1]["role"] != "tool" else data[-2]["tools"][0]["args"]
    assert args["nan"] is None and args["inf"] is None and "<truncated: too deep>" in text


def test_unreadable_transcript_is_skipped_not_fatal(world):
    (world["agent_eval"] / "beta-medium" / "log" / "transcript.json").write_text("{not json")
    manifest, _ = _build(world)
    assert not (world["out_media"] / "runs/beta-medium/transcript.json").exists()
    assert _run(manifest, "beta-medium", "california")["status"] == "pass"


def test_long_notes_are_truncated_with_a_note(world):
    notes = world["agent_eval"] / "alpha-medium" / "california" / "notes.md"
    notes.write_text("# notes\n\n" + "word " * 50_000)
    manifest, _ = _build(world)
    text = _run(manifest, "alpha-medium", "california")["notes"]
    assert len(text) < 101_000 and text.endswith("*[notes truncated]*")


def test_unreadable_final_is_bad_format_not_a_crash(world):
    (world["agent_eval"] / "alpha-medium" / "california" / "final.png").write_bytes(b"not a png")
    manifest, index = _build(world)
    run = _run(manifest, "alpha-medium", "california")
    assert run["status"] == "bad_format"
    assert not any(e["model"] == "alpha-medium" and e["target"] == "california" for e in index.values())


# --- fix round 4 -----------------------------------------------------------------------------------------------

def test_lone_surrogates_do_not_break_the_build(world):
    transcript = world["agent_eval"] / "beta-medium" / "log" / "transcript.json"
    atif = json.loads(transcript.read_text())
    atif["steps"].append({"source": "agent", "message": "hi \ud800 there", "tool_calls": [
        {"function_name": "f\udfff", "arguments": {"\ud83d": "x", "cmd": "mysql -phunter2xx \udc00"}}],
        "observation": {"results": [{"content": [{"type": "text", "text": "out \ud800"}]}]}})
    transcript.write_text(json.dumps(atif))  # ensure_ascii: the surrogates are stored as \ud800 escapes
    run = json.loads((world["agent_eval"] / "beta-medium" / "run.json").read_text())
    run["exit_status"] = "complete \ud800"
    (world["agent_eval"] / "beta-medium" / "run.json").write_text(json.dumps(run))
    (world["agent_eval"] / "beta-medium" / "california" / "notes.md").write_bytes(b"notes \xed\xa0\x80 \xff end")
    manifest, _ = _build(world)
    raw = (world["out_media"] / "runs/beta-medium/transcript.json").read_bytes()
    text = raw.decode("utf-8")  # strict: the file is valid UTF-8
    assert "hunter2xx" not in text and "hi ? there" in text
    assert _run(manifest, "beta-medium", "california")["notes"].endswith(" end")
    (world["out_data"] / "manifest.json").read_bytes().decode("utf-8")


def test_write_json_replaces_lone_surrogates(tmp_path):
    from astrobench.publish.manifest import _write_json
    from astrobench.publish.scrub import Scrubber

    _write_json(tmp_path / "o.json", {"k\ud800": ["v\udfff"]}, Scrubber())
    assert json.loads((tmp_path / "o.json").read_bytes().decode("utf-8")) == {"k?": ["v?"]}


def test_notes_cut_never_shows_part_of_a_secret(tmp_path):
    from astrobench.publish.manifest import MAX_NOTES_CHARS, _read_notes
    from astrobench.publish.scrub import Scrubber

    exact = "correct horse battery staple"  # a literal secret with spaces in it
    for tail in (exact, "password: hunter2 xx", "http://admin:hunter2xx@host/x"):
        for offset in (3, 9, 14, 20):
            path = tmp_path / "notes.md"
            path.write_text("w " * ((MAX_NOTES_CHARS - offset) // 2) + tail + "\n" + "more " * 1000)
            out = _read_notes(path, Scrubber([exact]))
            assert out.endswith("*[notes truncated]*") and len(out) <= MAX_NOTES_CHARS + 30
            for part in ("horse", "battery", "hunter2", "2 xx"):
                assert part not in out, (tail, offset)


def test_huge_notes_are_capped_before_scrubbing(tmp_path):
    import time

    from astrobench.publish.manifest import _read_notes
    from astrobench.publish.scrub import Scrubber

    path = tmp_path / "notes.md"
    path.write_text("name: x" + " " * 5_000_000 + "\n" + "aB3-" * 1_000_000)
    start = time.perf_counter()
    out = _read_notes(path, Scrubber())
    assert time.perf_counter() - start < 1.0 and out.endswith("*[notes truncated]*")


def test_build_publishes_a_changed_image_as_review_not_its_old_verdict(world):
    # alpha/california carries a "pass" verdict; replacing its image afterwards makes that verdict stale.
    world["write_final"](world["agent_eval"] / "alpha-medium" / "california" / "final.png", seed=999)
    manifest, index = _build(world)
    run = _run(manifest, "alpha-medium", "california")
    assert (run["status"], run["reasons"]) == ("review", ["not_checked"])
    assert ("alpha-medium", "california") not in {(v["model"], v["target"]) for v in index.values()}


def test_media_defaults_to_the_private_site_media_folder():
    """Model-labelled media must never be a static asset: it ships in site/media/, served by route handlers."""
    from astrobench.cli import build_parser

    parser = build_parser()
    build_args = parser.parse_args(["publish", "build"])
    upload_args = parser.parse_args(["publish", "upload", "--bucket", "b", "--endpoint", "https://e.invalid"])
    assert build_args.out_media == "site/media"
    assert upload_args.media == "site/media"


@pytest.mark.parametrize("folder", ["site/public/media", "site/public", "site/public/x/media",
                                    "site/media/../public/media"])
def test_build_refuses_media_under_site_public(world, tmp_path, folder):
    out_media = tmp_path / folder
    with pytest.raises(ValueError, match="public"):
        build(world["agent_eval"], world["packed"], world["out_data"], out_media, SALT,
              targets_toml=world["targets_toml"])
    assert not (tmp_path / "site" / "public").exists() and not world["out_data"].exists()


def test_build_allows_other_public_folders(world, tmp_path):
    """Only the site's own public/ is served statically; a checkout under some other `public` folder is fine."""
    out_media = tmp_path / "public" / "checkout" / "site" / "media"
    build(world["agent_eval"], world["packed"], world["out_data"], out_media, SALT,
          targets_toml=world["targets_toml"])
    assert (out_media / "runs").is_dir()


def test_build_keeps_every_media_file_under_the_cap(world, monkeypatch, capsys):
    """Every file the site serves stays under MAX_MEDIA_BYTES; oversized ones are re-encoded (and logged),
    including ones an earlier build left behind."""
    import astrobench.publish.derive as derive
    import astrobench.publish.manifest as manifest_mod

    _build(world)
    media = world["out_media"]
    files = [p for p in media.rglob("*") if p.is_file() and not p.name.startswith(".")]
    largest = max(p.stat().st_size for p in files)
    cap = largest - 1
    monkeypatch.setattr(derive, "MAX_MEDIA_BYTES", cap)
    monkeypatch.setattr(manifest_mod, "MAX_MEDIA_BYTES", cap)
    capsys.readouterr()
    _build(world)
    files = [p for p in media.rglob("*") if p.is_file() and not p.name.startswith(".")]
    assert max(p.stat().st_size for p in files) <= cap
    assert "to stay under" in capsys.readouterr().err


def test_oversized_transcript_is_cut_to_fit(world, monkeypatch):
    import astrobench.publish.manifest as manifest_mod

    monkeypatch.setattr(manifest_mod, "MAX_MEDIA_BYTES", 1200)
    world["add_model"]("delta-medium", {"california": "missing"}, {},
                       messages=tuple(f"step {i} " + "x" * 200 for i in range(40)))
    (world["agent_eval"] / "models.toml").write_text(
        (world["agent_eval"] / "models.toml").read_text()
        + '\n[models.delta-medium]\ndevin_model = "d"\nextra_args = []\nprice_in_per_mtok = 1.0\n'
          'price_cached_per_mtok = 0.1\nprice_out_per_mtok = 2.0\nlabel = "Delta"\nlab = "Lab D"\n')
    manifest, _ = _build(world)
    path = world["out_media"] / manifest["transcripts"]["delta-medium"]
    assert path.stat().st_size <= 1200
    steps = json.loads(path.read_text())
    assert steps[0]["role"] == "user" and "truncated" in steps[-1]["text"]


def test_build_cli_reports_media_under_public_as_an_error(world, monkeypatch, capsys):
    monkeypatch.setenv("VOTE_ID_SALT", SALT)
    out_media = world["out_data"].parent / "public" / "media"
    argv = ["publish", "build", "--agent-eval", str(world["agent_eval"]), "--packed", str(world["packed"]),
            "--targets-toml", str(world["targets_toml"]), "--out-data", str(world["out_data"]),
            "--out-media", str(out_media)]
    assert main(argv) == 1
    assert "public" in capsys.readouterr().err
    assert not out_media.exists()
