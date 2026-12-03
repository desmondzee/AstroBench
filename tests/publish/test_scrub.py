import json
import re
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


# --- fix round 4: every failing case from the third adversarial review (r3/a1.py-a4.py), plus our own --------

from astrobench.publish import scrub as scrub_mod  # noqa: E402
from astrobench.publish.scrub import TRUNCATED, argv_redactions, clean, cut_safely  # noqa: E402

PW = "hunter2xx"
EXACT = "Xq7secretEXACTvalue99"
SK = "sk-" + "A1b2C3d4" * 4
BS = "\\"


def test_lone_surrogates_are_replaced_not_raised():
    out = Scrubber(cap=2000).value({"hi \ud800": ["x \udfff", {"\ud83d": "password: \udc00" + PW}]})
    text = json.dumps(out, ensure_ascii=False)
    text.encode("utf-8")  # would raise on a lone surrogate
    assert PW not in text and "\ud800" not in text
    assert clean("ok \ud800 é") == "ok ? é" and clean("plain") == "plain"


R4_LEAKS = {
    # 3. DB clients: `-p<secret>` / `-p <secret>` in a command string, after any wrapper
    "mysql -p glued": "mysql -u root -phunter2xx mydb",
    "mysql -p space": "mysql -u root -p hunter2xx mydb",
    "mysql -p quoted": "mysql -p'hunter2xx' db",
    "mysql -p dquoted": 'mysql -p"hunter2xx"',
    "mysqldump": "mysqldump -u root -p'hunter2xx' db > x.sql",
    "mongosh": "mongosh -u admin -p hunter2xx",
    "psql path": "/usr/bin/psql -U x -phunter2xx",
    "sudo mysql str": "sudo mysql -phunter2xx",
    "env mysql str": "env LANG=C mysql -phunter2xx",
    "docker exec mysql str": "docker exec -it db mysql -uroot -phunter2xx",
    "kubectl exec mysql str": "kubectl exec pod -- mysql -phunter2xx",
    "mysql after pipe": "echo hi | mysql -uroot -phunter2xx",
    "mysql after &&": "cd x && mysql -phunter2xx",
    "MYSQL upper": "MYSQL -phunter2xx",
    # 4. wrappers in lists: the client may be any element
    "sudo mysql list": ["sudo", "mysql", "-p", PW],
    "sudo curl list": ["sudo", "curl", "-u", "admin:" + PW, "http://x"],
    "sudo -E curl glued": ["sudo", "-E", "curl", "-uadmin:" + PW],
    "sudo -u psql glued": ["sudo", "-u", "postgres", "psql", "-p" + PW],
    "docker exec list": ["docker", "exec", "db", "mysql", "-p", PW],
    "bash -c list": ["bash", "-c", "mysql -p" + PW],
    "curl path list": ["/usr/bin/curl", "-u", "admin:" + PW],
    "curl --user= list": ["curl", "--user=admin:" + PW],
    "curl -su list": ["curl", "-su", "admin:" + PW],
    "curl -suX list": ["curl", "-suadmin:" + PW],
    "wget --password list": ["wget", "--password", PW],
    # 6. backslash escapes inside a quoted value
    "escaped quote": 'Response: {"password": "hun\\"ter2xx", "u": 1}',
    "escaped quote single": "password='hun\\'ter2xx'",
    "escaped backslashes": 'password: "a\\\\\\"hunter2xx"',
    "double-escaped JSON": 'x {\\\\\\"password\\\\\\": \\\\\\"hunter2xx\\\\\\"} y',
    # 8. YAML blocks under a sensitive key with a non-empty value, quoted keys, CRLF
    "yaml |": "password: |\n  hunter2xx",
    "yaml >-": "token: >-\n  hunter2xx",
    "yaml |- comment": "secret: |-  # pem\n  hunter2xx",
    "yaml >+2": "token: >+2\n    hunter2xx",
    "yaml comment": "auth: # creds\n  hunter2xx",
    "yaml quoted key": '"password":\n  hunter2xx',
    "yaml single-quoted key": "'password':\n  hunter2xx",
    "yaml crlf": "auth:\r\n  password hunter2xx\r\n",
    "yaml crlf block": "password: |\r\n  hunter2xx\r\n",
    "yaml tab": "auth:\n\tpassword hunter2xx",
    "yaml tag": "password: !!binary |\n  hunter2xx",
    "yaml anchor": "password: &pw\n  hunter2xx",
    "yaml list item": "- password: |\n    hunter2xx",
    "pretty JSON list": 'Response:\n{\n  "password": [\n    "hunter2xx"\n  ]\n}',
    "pretty JSON dict": 'Response:\n{\n  "credentials": {\n    "user": "hunter2xx"\n  }\n}',
    "python paren": "PASSWORD = (\n    'hunter2xx'\n)",
    "json value on next line": '"password":\n    "hunter2xx"',
    # 9. curl -u forms
    "curl -u glued": "curl -uadmin:hunter2xx http://x",
    "curl -u glued dquoted": 'curl -u"admin:hunter 2xx" http://x',
    "curl -u glued squoted": "curl -u'admin:hunter 2xx' http://x",
    "curl -u quoted": "curl -u 'admin:hunter2xx' http://x",
    "curl -u dquoted space": 'curl -u "admin:hunter 2xx" http://x',
    "curl -u squoted space": "curl -u 'admin:hunter 2xx' http://x",
    "curl --user": "curl --user admin:hunter2xx http://x",
    "curl --user=": "curl --user=admin:hunter2xx http://x",
    "curl -su": "curl -su admin:hunter2xx http://x",
    "curl -fsSLu": "curl -fsSLu admin:hunter2xx http://x",
    "sudo curl -u": "sudo curl -u admin:hunter2xx http://x",
    # 10. a secret before `key=` in one token
    "sk before _key= list": [SK + "_key=v"],
    "sk before _key= str": SK + "_key=v",
    "exact before _key= list": [EXACT + "_key=v"],
    "exact as a flag": ["--" + EXACT],
    # 11. PASS / PASSWORD as an uppercase suffix, and in key position after lowercase
    "DBPASS": "DBPASS=hunter2xx",
    "ROOTPASSWD": "ROOTPASSWD=hunter2xx",
    "SMTP_PASS": "SMTP_PASS: hunter2xx",
    "dbpass key": "dbpass=hunter2xx",
    "dbpass dict key": {"dbpass": PW},
    "dbpass flag": ["--dbpass", PW],
    # our own: quoted argv lists written as text (truncated JSON tool results, Python reprs, JSON-in-string)
    "truncated JSON mysql": 'Output: {"cmd": ["mysql", "-p", "hunter2xx", "db"], "x": [1,',
    "truncated JSON mysql glued": '{"cmd": ["mysql", "-phunter2xx"], "x": [1,',
    "truncated JSON curl -u": '{"cmd": ["curl", "-u", "admin:hunter2xx"], "x": [',
    "truncated JSON --password": '{"argv": ["--password", "hunter2xx"], "x": [',
    "truncated JSON header pair": '{"h": [["X-Api-Key", "hunter2xx"]], "x": [',
    "truncated JSON name/value": '{"env": [{"name": "DB_PASSWORD", "value": "hunter2xx"}, {',
    "escaped JSON mysql": '{\\"cmd\\": [\\"mysql\\", \\"-p\\", \\"hunter2xx\\"]',
    "escaped JSON --token": '{\\"a\\": [\\"--token\\", \\"hunter2xx\\"]',
    "python repr argv": "Command '['mysql', '-p', 'hunter2xx']' returned non-zero exit status 1.",
    "python repr curl": "['sudo', 'curl', '-u', 'admin:hunter2xx']",
    "python repr in quotes curl": "Command '['curl', '-u', 'admin:hunter2xx', 'x']' returned 1",
    "python repr in quotes glued": "Command '['sudo', 'mysql', '-phunter2xx']' returned 1",
    "python repr in quotes --password": "Command '['mysql', '--password', 'hunter 2xx']' returned 1",
    "python repr in quotes --token": "Command '['x', '--token', 'hunter2xx']' failed",
    # our own: other shapes
    "xml element": "<password>hunter2xx</password>",
    "xml dotted": "<db.password>hunter2xx</db.password>",
    "toml triple": 'password = """hunter2xx"""',
    "toml triple multiline": 'password = """\nhunter2xx\n"""',
    "toml literal multiline": "token = '''\nhunter2xx\n'''",
    "url userinfo @ in pw": "https://admin:hun@ter2xx@host/x",
    "url userinfo / in pw": "https://admin:hun/ter2xx@host/x",
    "url token only": "https://hunter2xx@github.com/x",
    "url fragment param": "https://h/x#access_token=hunter2xx",
    "nbsp sep": "token\u00a0=\u00a0hunter2xx",
}


@pytest.mark.parametrize("name", sorted(R4_LEAKS))
def test_round4_leaks_are_closed(name):
    value = R4_LEAKS[name]
    for scrubber in (Scrubber([EXACT], cap=2000), Scrubber([EXACT])):
        out = json.dumps(scrubber.value(value), ensure_ascii=False)
        for secret in (PW, "ter2xx", "hunter 2xx", SK[3:], EXACT):
            assert secret not in out, out


@pytest.mark.parametrize("text", [
    "python -u script.py", "ls -lu build/", "cd build && make -j4", "pip install -U numpy",
    "Ran ['python', 'stack.py', '--sigma', '3.0'] fine",
    "params={'-source': 'II/246/out', '-c': f'{ra} {dec}', '-out.max': 50, '-unit': 'deg'}",
    "don't stop, it's fine, isn't it",
    '<b>bold</b> and <title>Token ring</title>',
    'x = """docstring"""',
    "mysql is a database; psql -h localhost -U me -d astro",
    "auth flow uses a callback: see docs\nnext line",
    "the test is passing\nbypass the cache\ncompass heading: 3.0",
])
def test_round4_rules_have_no_false_positives(text):
    assert Scrubber().string(text) == text


def test_argv_redactions_read_flags_after_the_client():
    items = ["sudo", "-u", "postgres", "psql", "-p", "x", "-pY", "curl", "-u", "a:b", "--token", "t", "k_key=v"]
    assert argv_redactions(items) == [None, None, None, None, None, "", "-p", None, None, "", None, "", "k_key="]
    assert argv_redactions(["python", "-u", "a:b"]) == [None, None, None]  # -u is curl's only after curl


# 2 and 5: embedded JSON is parsed whole before any cut, and nothing that straddles a cut keeps a visible head.

@pytest.mark.parametrize("pad", [9_000, 70_000, 500_000])
def test_big_json_strings_are_scrubbed_structurally_before_the_cut(pad):
    from astrobench.publish.manifest import reduce_transcript

    scrubber = Scrubber([EXACT], cap=2000)
    for args in ({"api_key": PW, "pad": "q" * pad}, {"headers": [["X-Api-Key", PW]], "pad": "q" * pad},
                 {"cmd": ["mysql", "-p", PW], "pad": "q" * pad},
                 {"spec": {"env": [{"name": "DB_PASSWORD", "value": PW}], "pad": "z " * (pad // 2)}}):
        s = json.dumps(args, indent=2)
        atif = {"steps": [{"source": "agent", "tool_calls": [{"function_name": "f", "arguments": s}],
                           "observation": {"results": [{"content": s}]}}]}
        out = json.dumps(reduce_transcript(atif, scrubber))
        assert PW not in out


def _shrinking_filler(length: int) -> str:
    """Text of `length` chars that the scrubber shrinks to almost nothing (each 400-char run -> 17)."""
    blob = "aB3-" * 100
    text = ""
    while len(text) + len(blob) + 1 < length:
        text += blob + " "
    return text + "x" * (length - len(text))


STRADDLERS = ["http://admin:hunter2xx@host/x", EXACT, 'password: "hunter2 xx"', "curl -u admin:hunter2xx",
              "mysql -phunter2xx", "--token hunter2xx", SK, "x?access_token=hunter2xx"]


@pytest.mark.parametrize("boundary,scrubber", [
    (2_000, Scrubber([EXACT], cap=2000)), (8_000, Scrubber([EXACT], cap=2000)),
    (8_000, Scrubber([EXACT], cap=2000, window=8_000)), (64_000, Scrubber([EXACT], cap=2000)),
    (100_000, Scrubber([EXACT], window=100_000)),
])
def test_secrets_straddling_a_cut_point_never_show(boundary, scrubber):
    for tail in STRADDLERS:
        for offset in (1, 4, 9, 15, len(tail) - 2):
            text = _shrinking_filler(boundary - offset - 1) + " " + tail + " " + _shrinking_filler(500)
            out = scrubber.string(text)
            for secret in ("hunter2", "nter2xx", "2 xx", EXACT[:10], SK[3:15]):
                assert secret not in out, (tail, offset, out[-80:])
            json.dumps(out)


def test_cut_safely_never_splits_a_token():
    assert cut_safely("one two three", 9) == "one two " + TRUNCATED
    assert cut_safely("abc", 9) == "abc"
    assert cut_safely("x" * 50, 10) == " " + TRUNCATED  # no whitespace: dropped, not split
    head = "line one\n" + "w " * 100
    assert cut_safely(head + "z" * 50, len(head) + 10, "|") == "line one|"  # a line break wins in reach
    assert cut_safely("ab cdefghij", 6, "") == "ab"


# 7: every pattern is linear: 100K-char adversarial inputs for each regex in scrub.py (and collect's).

N = 100_000
PERF = {
    "_SENSITIVE": ["auth " * (N // 5), "PASS" * (N // 4), "_pwd" * (N // 4), "dbpass" + " " * N],
    "_SENSITIVE_NAME": [["--" + "a" * 199] * 500, "-" * N],
    "_KEY_ARG": [["key" * (N // 3)], ["-" * N], ["key=" + "\n" * N]],
    "_CURL_U": [["curl", "-" + "u" * N, "x:y"], "-u" * (N // 2) + ":"],
    "_KEY_TAIL": ["token" + "a" * N, "auth." * (N // 5)],
    "_AFTER_KEY": ['password: "' + BS * N, 'password="' + "a" * N, "password:" + " " * N + "\n"],
    "_AFTER_FLAG": ["--token" + " " * N, "-token " * (N // 7), "--token" + " " * N + "\n"],
    "_YAML_KEY": [" " * N + "\nx", "-" * N + ":\n  x", BS * N + ":\n x", "a" * N + ":\n x"],
    "_COMMENT": ["password: " + " #" * (N // 2) + "\n x"],
    "_BLOCK_INDICATOR": ["password: " + "!a " * (N // 3) + "\n x", "token=" * (N // 6) + "\n x"],
    "_NV_TEXT": ["name: x" + " " * N, "name: DB_PASSWORD" + " \t" * (N // 2), "name: x ," + " \n" * (N // 2),
                 "name: x " * (N // 8), "key=" * (N // 4)],
    "_QUOTED": ["'" * N, '"' * N, (BS + "'" + BS + '"') * (N // 4), BS * N + '"', '"' + BS * N,
                (BS * 2 + '"a') * (N // 4), BS + '"' + (BS + "a") * (N // 2), '"' + "a" * N],
    "_LIST_SEP": ['"a"' + " ," * N + '"b"', '"a", ' * (N // 5), '"mysql", "-p", ' * (N // 15)],
    "_XML": ["<password>" * (N // 10), "<" + "a" * N, "<password>" + "a" * N],
    "_TOKEN_STOP": ["://" * (N // 3), "a." * (N // 2) + "://", "a://a/@" * (N // 7)],
    "_URL_PARAM": ["?" + "key" * (N // 3), "?" + "pass" * (N // 4), "?a=" * (N // 3), "#" + "a" * N],
    "_PARAM_NAME": ["?" + "x" * N + "=1"],
    "_CURL_USER_GLUED": ["-u" + "a" * N, '-u"' + BS * N, "-u" * (N // 2), " -ua:" * (N // 5)],
    "_CURL_USER": ["-u" + " " * N, '-u "' + BS * N, "-u " * (N // 3)],
    "_DB_CMD": ["mysql " + "-p " * (N // 3), "mysql" * (N // 5)],
    "_DB_PASS_FLAG": ['mysql -p"' + BS * N, "mysql -p" + " " * N],
    "_PEM": ["-----BEGIN PRIVATE KEY-----" * (N // 27), "-----BEGIN" + " " * N,
             "-----BEGIN PRIVATE KEY-----" + "-----END" * (N // 8)],
    "_BEARER": ["bearer" + " " * N, "bearer " * (N // 7)],
    "_BASIC": ["Basic" + " " * N + "a", "Basic " + "a" * N],
    "_EMAIL": ["a" * N + "@", "a@" + "a." * (N // 2), "%40a." * (N // 5), "a%40" * (N // 4),
               "a" * 10 + "@" + "a-" * (N // 2)],
    "_ORG_VALUE": ["Organization:" + " " * N],
    "_RUN": ["aB3-" * (N // 4), "aB3" * (N // 3)],
    "_HASH": ["0123456789abcdef" * (N // 16)],
    "_FILE_EXTENSION": ["a." * (N // 2)],
    "_BENIGN": ["a" * N + "==", "A=" * (N // 2)],
    "collect": ["windsurf_api_key" + BS * N, "token:" + '"' * N, "key" + BS * N, "sk-" * (N // 3),
                ("sk-" + "a" * 23 + "!") * (N // 27)],
}


def test_every_regex_has_an_adversarial_perf_case():
    patterns = {name for name, value in vars(scrub_mod).items() if isinstance(value, re.Pattern)}
    assert patterns <= set(PERF), sorted(patterns - set(PERF))


@pytest.mark.parametrize("case", [(name, i) for name in sorted(PERF) for i in range(len(PERF[name]))],
                         ids=lambda c: f"{c[0]}-{c[1]}")
def test_adversarial_inputs_are_linear(case):
    value = PERF[case[0]][case[1]]
    for scrubber in (Scrubber(cap=2000), Scrubber()):  # transcript (windowed) and notes (whole string)
        start = time.perf_counter()
        scrubber.value(value)
        if isinstance(value, str):
            scrubber.value(["mysql", value, "curl", value])
        assert time.perf_counter() - start < 1.0, case
