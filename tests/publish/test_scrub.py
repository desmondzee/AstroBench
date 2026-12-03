import json
import time

import pytest

from astrobench.publish.scrub import REDACTED, TOO_DEEP, Scrubber, load_exact_secrets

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


# --- fix round 3: every failing case from the adversarial re-review (adv.py, adv2.py, adv3.py) ---------------

ADV_LEAKS = {
    # name: (input, secret that must not survive)
    "url ?key=": ("https://maps.googleapis.com/x?key=abcd1234efgh&q=1", "abcd1234efgh"),
    "export quoted multiword": ('export FOO_TOKEN="correct horse battery"', "horse battery"),
    "export DB_PASS": ("export DB_PASS=hunter2hunter2", "hunter2hunter2"),
    "PGPASSWORD": ("PGPASSWORD=hunter2 psql", "hunter2"),
    "json-in-string escaped": (json.dumps({"inner": json.dumps({"password": "hunter2xx"})}), "hunter2xx"),
    "json-in-string escaped (as str)": ('{\\"password\\": \\"hunter2xx\\"}', "hunter2xx"),
    "split list": (["--api", "key=abc"], "abc"),
    "header tuple list": ([["X-Api-Key", "shortkey123"]], "shortkey123"),
    "curl -u": ("curl -u admin:hunter2 http://localhost:8080", "hunter2"),
    "curl -u list": (["curl", "-u", "admin:hunter2", "http://x"], "hunter2"),
    "url creds no tld": ("git clone http://admin:hunter2@localhost/repo", "hunter2"),
    "mysql -p list": (["mysql", "-p", "hunter2"], "hunter2"),
    "mysql -pPASS glued": (["/usr/bin/mysql", "-phunter2", "db"], "hunter2"),
    "psql -p list": (["psql", "-p", "hunter2"], "hunter2"),
    "--pass list": (["--pass", "hunter2"], "hunter2"),
    "chained flags": (["--token", "--password", "hunter2"], "hunter2"),
    "name/value DB_PASS": ({"name": "DB_PASS", "value": "hunter2"}, "hunter2"),
    "unicode fullwidth": ("token＝hunter2", "hunter2"),
    "presign signature": ("https://b.s3.amazonaws.com/o?X-Amz-Algorithm=AWS4&X-Amz-Signature=" + "a" * 32 + "b" * 32,
                          "a" * 32),
    "password colon space phrase": ("password: my secret phrase", "my secret phrase"),
    "password phrase tail": ("password: my secret phrase", "secret phrase"),
    "yaml nested": ("auth:\n  password: hunter2", "hunter2"),
    "yaml credentials list": ("auth:\n  password: hunter2\ncredentials:\n  - hunter3", "hunter3"),
    "private key pem": ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
                        "IBAAKCAQEA"),
    "quoted password": ('password = "hunter2"', "hunter2"),
    "single-quoted phrase": ("password='a b'", "a b"),
    "json part api_key list": ({"type": "json", "data": {"api_key": ["abc12345"]}}, "abc12345"),
    "json part token dict": ({"type": "json", "data": {"token": {"v": "abc12345"}}}, "abc12345"),
    "json part secret number": ({"type": "json", "data": {"secret": 12345678}}, "12345678"),
    "dict content": ({"password": "hunter2", "token": ["x1y2z3"]}, "x1y2z3"),
    "json string args": ('{"password": "hunter2"}', "hunter2"),
    "name/value API_TOKEN part": ({"type": "json", "data": {"name": "API_TOKEN", "value": "hunter2"}}, "hunter2"),
}


@pytest.mark.parametrize("name", sorted(ADV_LEAKS))
def test_adversarial_leaks_are_closed(name):
    value, secret = ADV_LEAKS[name]
    out = json.dumps(Scrubber(cap=2000).value(value), ensure_ascii=False)
    assert secret not in out, out


def test_yaml_parent_does_not_swallow_the_next_key():
    out = Scrubber().string("auth:\n  password: hunter2\nname: kept\n")
    assert "hunter2" not in out and "name: kept" in out and out.startswith("auth:\n")


@pytest.mark.parametrize("text", ["the test is passing", "bypass the cache", "compass heading 3.0",
                                  "def get_token():\n    return compute()", "python -u script.py"])
def test_pass_and_flag_rules_have_no_false_positives(text):
    assert Scrubber().string(text) == text


RESIDUAL = {  # documented limitations: only the exact-secret pass (--redact-file) catches these
    "32hex unkeyed": ("curl -H 'X-Foo: 0123456789abcdef0123456789abcdef'", "0123456789abcdef0123456789abcdef"),
    "40hex after a non-sensitive name": ("GITHUB_PAT 0123456789abcdef0123456789abcdef01234567",
                                         "0123456789abcdef0123456789abcdef01234567"),
    "positional login()": ("client.login('abcdefghijklmnop')", "abcdefghijklmnop"),
    "url-encoded exact secret": ("Xq7secretEXACT%76alue99", "Xq7secretEXACT%76alue99"),
    "base64-wrapped user:pass": ("echo aHVudGVyMjpodW50ZXIy | base64 -d", "aHVudGVyMjpodW50ZXIy"),
    "short secret as a dict key": ({"hunter2pass": 1}, "hunter2pass"),
}


@pytest.mark.parametrize("name", sorted(RESIDUAL))
@pytest.mark.xfail(strict=True, reason="residual limitation, documented in scrub.py; --redact-file is the backstop")
def test_residual_limitations(name):
    value, secret = RESIDUAL[name]
    out = json.dumps(Scrubber(["Xq7secretEXACTvalue99"], cap=2000).value(value))
    assert secret not in out


def test_exact_secret_is_the_backstop_for_residual_shapes():
    secret = "abcdefghijklmnop"
    assert secret not in Scrubber([secret]).string(f"client.login('{secret}')")


def test_deep_nesting_is_truncated_not_crashed():
    value = "x"
    for _ in range(600):
        value = {"a": value}
    out = Scrubber().value(value)
    text = json.dumps(out)
    assert TOO_DEEP in text and text.count("{") <= 60
    deep_list = json.loads("[" * 600 + "]" * 600)
    json.dumps(Scrubber().value(deep_list))
    json.dumps(Scrubber().string("[" * 5000 + "]" * 5000))  # too deep for json.loads: kept as text


def test_nan_and_inf_become_null():
    out = Scrubber().value({"x": float("nan"), "y": [float("inf"), -float("inf")], "z": 1.5})
    assert out == {"x": None, "y": [None, None], "z": 1.5}
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("make", [
    lambda: "a" * 80_000,
    lambda: "token" * 16_000,
    lambda: "aB3+" * 20_000,
    lambda: "x@" + "a" * 80_000,
    lambda: "?" + "a" * 80_000,
    lambda: "tokentoken" * 8_000 + "\n:",
    lambda: "Basic " + "a" * 80_000,
])
def test_huge_strings_are_fast(make):
    text = make()
    for scrubber in (Scrubber(cap=2000), Scrubber()):  # transcript (windowed) and notes (whole string)
        start = time.perf_counter()
        scrubber.string(text)
        assert time.perf_counter() - start < 1.0
