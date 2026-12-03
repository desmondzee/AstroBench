import json

import pytest

from astrobench.publish.scrub import REDACTED, Scrubber, load_exact_secrets

S = "hunter2-Xk9vQ"  # a short, low-entropy password: only context can find it
LONG = "Zq3xV8mK2pL9wR4tY7uI1oP6aS5dF0gH"  # 32 chars, mixed classes


def _leaks(value, secret=S, scrubber=None) -> bool:
    out = (scrubber or Scrubber()).value(value)
    return secret in json.dumps(out, ensure_ascii=False)


@pytest.mark.parametrize("value", [
    {"name": "WINDSURF_API_KEY", "value": S},
    {"key": "db_password", "value": S},
    ["--api-key", S],
    ["curl", "-u", "user", "--password", S],
    ["env", "TOKEN=", S],
    {"password": S},
    {"secret": S},
    {"Authorization": f"Bearer {S}"},
    {"headers": {"X-Note": f"Authorization: Bearer {S}"}},
    {"api_key": [S]},
    {"api_key": {"primary": S}},
    {"env": {"WINDSURF_API_KEY": S}},
    {"command": f"curl -H 'Authorization: Basic {S}' https://example.org"},
    {"command": f"devin --api-key={S} run"},
    {"command": f'export PASSWORD="{S}"'},
    {"command": f"login with token: {S} now"},
    {"cookie": S},
    {"session_id": S},
    {"private_key": S},
    {"credentials": [{"user": "u", "pass": S}]},
])
def test_context_secrets_are_redacted(value):
    assert not _leaks(value)


@pytest.mark.parametrize("value", [
    {"note": "ab." + LONG},  # a token with a dot before 24 chars, no key context
    {"text": f"here it is {LONG} ok"},
    {"text": f"jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.{LONG}"},
    {"key": f"token = ab.{LONG[:20]}"},
    {"text": f"Bearer {S}"},
    {"text": f"SECRET_VALUE=/{LONG}"},  # a sensitive name pointing at a path still goes
])
def test_secrets_without_key_context_are_redacted(value):
    out = json.dumps(Scrubber().value(value))
    assert LONG[:20] not in out and S not in out


@pytest.mark.parametrize("value", [
    {"WINDSURF_API_KEY": None},
    {"WINDSURF_API_KEY": 12345},
    {"WINDSURF_API_KEY": ["a"]},
    {"windsurf_api_key": {"nested": True}, "after": "kept"},
    ["WINDSURF_API_KEY", None, 3, ["x"]],
    'windsurf_api_key": "x"}, {"a": 1',
])
def test_non_string_values_never_crash(value):
    out = Scrubber().value(value)
    json.dumps(out)  # still plain JSON
    if isinstance(value, dict) and "after" in value:
        assert out["after"] == "kept"


def test_sensitive_keys_redact_values_of_any_type():
    out = Scrubber().value({"api_key": 12345, "token": None, "secret": ["a", "b"], "password": {"x": 1}})
    assert out == {"api_key": REDACTED, "token": REDACTED, "secret": REDACTED, "password": REDACTED}


def test_ordinary_content_survives():
    sha = "3f9a1c07d2e84b5a6c103f9a1c07d2e84b5a6c10"
    sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    value = {
        "message": "Stacked 25 frames of H-alpha, then stretched with asinh at 0.25 strength.",
        "path": "/workspace/output/california/final.png",
        "long_path": "/workspace/data/california/lights/H/0002(1).fits",
        "file": "Eagle Nebula0000120.000.00BLIGHT2025-06-28_02-26-03.fits",
        "commit": f"git checkout {sha}",
        "digest": sha256,
        "n": 12345, "ratio": 0.125, "ok": True, "none": None,
        "command": "python3 stack.py --sigma 3.0 --frames 25 --out output/eagle/final.png",
        "list": ["--sigma", "3.0", "--out", "x.png"],
        "pins": " + astropy-iers-data==0.2026.11.30.0.36.9\n + opencv-python-headless==5.1.0.95",
        "env": "UV_CACHE_DIR=/workspace/.uv-cache uv pip install -I/workspace/.uv-cache/builds-v0/include",
    }
    assert Scrubber().value(value) == value


def test_emails_are_still_scrubbed():
    out = Scrubber().value({"text": "mail me at someone@example.com", "someone@example.com": 1})
    assert "someone@example.com" not in json.dumps(out)


def test_exact_secrets_are_replaced_everywhere(tmp_path, monkeypatch):
    plain = "plainwordsecret"  # nothing heuristic would catch this
    redact = tmp_path / "redact.txt"
    redact.write_text(f"{plain}\n\n  # comment-free file, blank lines ignored\nshort\n")
    monkeypatch.setenv("WINDSURF_API_KEY", "envsecretvalue1")
    monkeypatch.delenv("DEVIN_API_KEY", raising=False)
    secrets = load_exact_secrets(redact)
    assert plain in secrets and "envsecretvalue1" in secrets
    assert "short" not in secrets  # too short to replace safely
    scrubber = Scrubber(secrets)
    out = scrubber.value({"text": f"x{plain}y", f"k{plain}": [f"envsecretvalue1 {plain}"], "role": plain})
    text = json.dumps(out)
    assert plain not in text and "envsecretvalue1" not in text


def test_strings_are_capped_after_scrubbing():
    out = Scrubber(cap=50).value({"k" * 80: "v" * 80, "list": ["w" * 80]})
    assert all(len(k) <= 50 for k in out) and len(out["list"][0]) <= 50
