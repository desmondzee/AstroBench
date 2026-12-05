"""Antigravity CLI (`agy`) harness: commands, classifier, turn stream, ATIF conversion and the run loop."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from astrobench.publish.manifest import reduce_transcript
from astrobench.runner import agy, devin
from astrobench.runner.docker import start_container_cmd
from astrobench.runner.docker_executor import DockerExecutor, cli_version
from astrobench.runner.harness import AGY, DEVIN, harness_for
from astrobench.runner.loop import ExecResult, run_model
from astrobench.runner.models import ModelSpec
from astrobench.runner.outputs import NUDGE_PREFIX
from astrobench.runner.usage import Usage, estimate_cost, load_usage

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "agy"
TURN1 = (FIXTURES / "turn1.jsonl").read_text()
TURN2 = (FIXTURES / "turn2.jsonl").read_text()
SPEC = ModelSpec("gemini-4-neon-medium", None, (), harness="agy", cli_model="gemini-4-neon-medium")
SETTINGS = '{"permissions":{"deny":["generate_image"]}}'
BASE = ["agy", "--model", "gemini-4-neon-medium", "--dangerously-skip-permissions",
        "--output-format", "stream-json", "--settings", SETTINGS]
SLUGS = ["ring", "m82"]
CONV = "c0ffee00-0000-4000-8000-000000000001"


def ok(out="", elapsed=100.0):
    return ExecResult(exit_code=0, stdout=out, stderr="", elapsed_s=elapsed, timed_out=False)


def fail(code=1, out="", err="", elapsed=10.0, alive=True):
    return ExecResult(exit_code=code, stdout=out, stderr=err, elapsed_s=elapsed, timed_out=False,
                      container_alive=alive)


def ndjson(*events) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


def step(index, step_type, state="DONE", conv=CONV, **extra):
    return {"event": "step_update", "step_update": {"conversation_id": conv, "step_index": index, "state": state,
                                                    "step_type": step_type, **extra}}


def result(status="SUCCESS", conv=CONV, **extra):
    return {"event": "result", "result": {"conversation_id": conv, "status": status, "response": "",
                                          "duration_seconds": 1.0, "num_turns": 1, "usage": {}, **extra}}


def turn(first_index, text="done", usage=(100, 10, 50), conv=CONV, status="SUCCESS"):
    """stdout of one delivered agy turn: init, user_input, one agent response with usage, result."""
    i, o, c = usage
    return ndjson({"event": "init", "conversation_id": conv, "init": {"model": "gemini-4-neon-medium"}},
                  step(first_index, "user_input", conv=conv),
                  step(first_index + 1, "agent_response", state="ACTIVE", conv=conv, text_delta=text[:2]),
                  step(first_index + 1, "agent_response", conv=conv, text_delta=text[2:],
                       usage={"input_tokens": i, "output_tokens": o, "thinking_tokens": 0,
                              "cache_read_tokens": c, "total_tokens": i + o}),
                  result(status, conv=conv))


# --- commands ---

def test_initial_cmd_passes_instruction_text_and_denies_image_generation():
    assert agy.initial_cmd(SPEC, "# Task\nDo it.") == [*BASE, "-p", "# Task\nDo it."]
    assert "--settings" in BASE and SETTINGS == agy.SETTINGS


def test_resume_cmd_continues_conversation_with_nudge():
    assert agy.resume_cmd(SPEC, "Continue.") == [*BASE, "-c", "-p", "Continue."]


def test_extra_args_follow_the_model():
    spec = ModelSpec("x", None, ("--foo", "bar"), harness="agy", cli_model="m")
    assert agy.initial_cmd(spec, "t")[:5] == ["agy", "--model", "m", "--foo", "bar"]


def test_harness_initial_cmd_reads_instruction_from_host_workspace(tmp_path):
    (tmp_path / "instruction.md").write_text("Render five targets — ünïcode.\n")
    assert AGY.initial_cmd(SPEC, tmp_path) == [*BASE, "-p", "Render five targets — ünïcode.\n"]


def test_prompt_of():
    assert agy.prompt_of([*BASE, "-c", "-p", "nudge"]) == "nudge"
    assert agy.prompt_of(["agy", "--version"]) is None


def test_harness_constants():
    assert harness_for(SPEC) is AGY
    assert (AGY.process_name, AGY.version_cmd, AGY.default_image) == ("agy", ("agy", "--version"),
                                                                       "astrobench-agy:latest")
    assert (AGY.creds_volume, AGY.creds_mount) == ("astrobench-agy-creds", "/home/agent/.agy-auth")
    assert AGY.run_harness == "antigravity-cli"


def test_start_container_mounts_agy_creds_read_only(tmp_path):
    c = start_container_cmd("n", "img", tmp_path, creds_volume=AGY.creds_volume, creds_mount=AGY.creds_mount)
    assert c[c.index("-v", c.index("-v") + 1) + 1] == "astrobench-agy-creds:/home/agent/.agy-auth:ro"


def test_executor_kills_agy_on_timeout_and_reads_version():
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, 5, output=b"partial", stderr=None)
        return SimpleNamespace(returncode=0, stdout=b"1.5.24\n", stderr=b"")

    ticks = iter([0.0, 5.0])
    r = DockerExecutor("c1", runner=fake, clock=lambda: next(ticks), process_name="agy").run(["agy"], 5)
    assert r.timed_out and calls[1] == ["docker", "exec", "-w", "/workspace", "c1", "pkill", "-f", "agy"]
    assert cli_version("c1", AGY.version_cmd, runner=fake) == "1.5.24"
    assert calls[2] == ["docker", "exec", "-w", "/workspace", "c1", "agy", "--version"]


# --- classifier ---

def test_classify_ok_on_real_turns():
    assert agy.classify(ok(TURN1)) == "ok" and agy.classify(ok(TURN2)) == "ok"


def test_classify_ok_even_if_agent_text_mentions_quota_or_sign_in():
    out = turn(0, text="The archive quota is exhausted; Please sign in to MAST. 429 rows.")
    assert agy.classify(ok(out)) == "ok"


@pytest.mark.parametrize("out,err", [
    ("Authentication required. Please visit the URL to log in:\nhttps://accounts.example/x\n"
     "Error: authentication timed out.\n", ""),
    ("", "error: authentication failed or timed out\n"),
    ("Please sign in to continue\n", ""),
])
def test_classify_auth_error(out, err):
    assert agy.classify(fail(1, out=out, err=err)) == "auth_error"


@pytest.mark.parametrize("err", ["RESOURCE_EXHAUSTED: quota", "HTTP 429 Too Many Requests", "Daily limit reached",
                                 "Your five-hour Gemini usage is exhausted", "Rate limit exceeded"])
def test_classify_rate_limited_from_stderr(err):
    assert agy.classify(fail(1, err=err)) == "rate_limited"


def test_classify_rate_limited_from_result_error_even_with_zero_exit():
    out = ndjson(step(0, "user_input"), step(1, "error_message"),
                 result("ERROR", error="RESOURCE_EXHAUSTED: weekly limit reached"))
    assert agy.classify(ok(out)) == "rate_limited"


def test_classify_rate_limited_from_error_message_step_text():
    out = ndjson(step(1, "error_message", text_delta="429 RESOURCE_EXHAUSTED"), result("ERROR"))
    assert agy.classify(fail(1, out=out)) == "rate_limited"


def test_classify_ignores_rate_words_in_agent_text_and_tool_output():
    out = ndjson(step(1, "agent_response", text_delta="the API quota is exhausted, rate limit 429"),
                 step(2, "tool", tool_info={"name": "run_command", "parameters": {},
                                            "output": "Error: quota exceeded"}),
                 result("ERROR", error="internal error"))
    assert agy.classify(fail(1, out=out)) == "crashed"
    assert agy.classify(ok(out)) == "crashed"  # status ERROR without a rate-limit message


def test_classify_container_gone():
    assert agy.classify(fail(1, err="Error response from daemon: No such container: c1")) == "container_gone"
    assert agy.classify(fail(137, alive=False)) == "container_gone"


def test_classify_crashed_otherwise():
    assert agy.classify(fail(2, err="panic: boom")) == "crashed"
    assert agy.classify(ok(ndjson(result("CANCELED")))) == "crashed"


# --- stream file ---

def _record(ws, cmd, stdout, exit_code=0):
    agy.record_turn(ws, cmd, ExecResult(exit_code, stdout, "", 1.0))


def test_record_turn_appends_prompt_line_then_raw_stdout(tmp_path):
    _record(tmp_path, [*BASE, "-p", "task"], TURN1)
    _record(tmp_path, [*BASE, "-c", "-p", "nudge"], TURN2.rstrip("\n"))
    lines = (tmp_path / ".astrobench" / "agy-stream.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["event"] == "astrobench_turn" and json.loads(lines[0])["prompt"] == "task"
    assert lines[1:13] == TURN1.splitlines()
    assert json.loads(lines[13])["prompt"] == "nudge" and lines[14:] == TURN2.splitlines()


def test_prompt_delivered_needs_a_done_user_input(tmp_path):
    assert not agy.prompt_delivered(tmp_path)
    _record(tmp_path, [*BASE, "-p", "task"], "Authentication required.\n", exit_code=1)
    assert not agy.prompt_delivered(tmp_path)
    _record(tmp_path, [*BASE, "-p", "task"], ndjson(step(0, "user_input", state="ACTIVE")))
    assert not agy.prompt_delivered(tmp_path)
    _record(tmp_path, [*BASE, "-p", "task"], TURN1)
    assert agy.prompt_delivered(tmp_path)


# --- stream -> ATIF ---

def _sample_stream(tmp_path) -> Path:
    _record(tmp_path, [*BASE, "-p", "Write hello to a.txt, read it back, and say it."], TURN1)
    _record(tmp_path, [*BASE, "-c", "-p", "Say it again."], TURN2)
    return tmp_path


def test_atif_from_real_sample_turns(tmp_path):
    doc = agy.stream_to_atif((_sample_stream(tmp_path) / agy.STREAM_REL).read_text(), "gemini-4-neon-medium",
                             "1.5.24")
    assert doc["schema_version"] == "ATIF-v1.7"
    assert doc["session_id"] == "aa5bcaa1-d0ac-4f45-81e9-9d974a08d7a3"
    assert doc["agent"] == {"name": "antigravity-cli", "version": "1.5.24", "model_name": "gemini-4-neon-medium"}
    steps = doc["steps"]
    assert [s["step_id"] for s in steps] == list(range(1, len(steps) + 1))
    assert [(s["source"], s["message"]) for s in steps] == [
        ("user", "Write hello to a.txt, read it back, and say it."),
        ("system", "error_message"),
        ("agent", ""),  # run_command
        ("agent", ""),  # read_file
        ("agent", "hello\n"),
        ("user", "Say it again."),
        ("system", "system_message"),
        ("agent", "hello\n"),
    ]
    run_cmd = steps[2]
    assert run_cmd["tool_calls"] == [{"tool_call_id": "agy-3", "function_name": "run_command",
                                      "arguments": {"CommandLine": "echo hello > a.txt"}}]
    assert run_cmd["observation"] == {"results": [{
        "source_call_id": "agy-3", "content": "Command exited with code 0.\n\nNo output from the command."}]}
    assert steps[3]["tool_calls"][0]["function_name"] == "read_file"
    assert steps[3]["observation"]["results"][0]["content"] == "1 lines, 6 bytes"
    assert doc["final_metrics"] == {"total_prompt_tokens": 8755 + 30403, "total_completion_tokens": 298,
                                    "total_cached_tokens": 30403, "total_steps": 8}
    assert doc["extra"] == {"unparsed_lines": 0}


def test_atif_usage_matches_agy_cumulative_result(tmp_path):
    """The per-step sums equal the conversation's own cumulative result usage from the second turn."""
    final = json.loads(TURN2.splitlines()[-1])["result"]["usage"]
    doc = agy.stream_to_atif((_sample_stream(tmp_path) / agy.STREAM_REL).read_text())
    m = doc["final_metrics"]
    assert m["total_prompt_tokens"] == final["input_tokens"] + final["cache_read_tokens"]
    assert m["total_completion_tokens"] == final["output_tokens"]
    assert doc["agent"]["model_name"] == "gemini-4-neon-low"  # from init when no model is given


def test_write_transcript_and_usage(tmp_path):
    assert agy.write_transcript(tmp_path, SPEC, "1.5.24") is False
    assert not (tmp_path / ".astrobench" / "transcript.json").exists()
    _sample_stream(tmp_path)
    assert agy.write_transcript(tmp_path, SPEC, "1.5.24") is True
    assert load_usage(tmp_path / ".astrobench" / "transcript.json") == (Usage(39158, 298, 30403, None), None)


def test_atif_dedupes_usage_skips_bad_lines_and_keeps_unfinished_tools():
    text = (ndjson({"event": "astrobench_turn", "prompt": "go"}, step(0, "user_input"))
            + "not json\n[1, 2]\n"
            + ndjson(step(1, "agent_response", text_delta="hi", usage={"input_tokens": 10, "output_tokens": 5,
                                                                      "cache_read_tokens": 1}),
                     step(1, "agent_response", usage={"input_tokens": 10, "output_tokens": 5,
                                                      "cache_read_tokens": 1}),  # duplicate DONE
                     step(2, "tool", state="ACTIVE", tool_name="run_command",
                          tool_info={"name": "run_command", "parameters": {"CommandLine": "sleep 99"}}),
                     step(1, "agent_response", conv="other", usage={"input_tokens": 1, "output_tokens": 1,
                                                                    "cache_read_tokens": 0})))
    doc = agy.stream_to_atif(text)
    assert doc["extra"]["unparsed_lines"] == 2
    assert doc["final_metrics"] == {"total_prompt_tokens": 12, "total_completion_tokens": 6,
                                    "total_cached_tokens": 1, "total_steps": 3}
    tool = doc["steps"][2]
    assert tool["tool_calls"][0]["arguments"] == {"CommandLine": "sleep 99"} and "observation" not in tool


def test_atif_drops_prompt_of_undelivered_turn():
    text = ndjson({"event": "astrobench_turn", "prompt": "task"}) + "Authentication required.\n" + ndjson(
        {"event": "astrobench_turn", "prompt": "task"}, step(0, "user_input"),
        step(1, "agent_response", text_delta="ok"))
    doc = agy.stream_to_atif(text)
    assert [(s["source"], s["message"]) for s in doc["steps"]] == [("user", "task"), ("agent", "ok")]
    assert doc["extra"]["unparsed_lines"] == 1


def test_converted_transcript_publishes_like_devin(tmp_path):
    doc = agy.stream_to_atif((_sample_stream(tmp_path) / agy.STREAM_REL).read_text())
    reduced = reduce_transcript(doc)
    assert [s["role"] for s in reduced] == ["user", "agent", "tool", "agent", "tool", "agent", "user", "agent"]
    assert reduced[1]["tools"] == [{"name": "run_command", "args": {"CommandLine": "echo hello > a.txt"}}]


# --- run loop ---

class FakeAgy:
    """Replays (ExecResult, side effect) pairs; records every command."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[list[str]] = []

    def run(self, inner_cmd, timeout_s):
        self.calls.append(list(inner_cmd))
        r, effect = self.script.pop(0)
        if effect:
            effect()
        return r


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "output").mkdir()
    (tmp_path / "instruction.md").write_text("# The task\n")
    return tmp_path


def test_run_model_initial_nudge_complete(ws, png_writer):
    def write(*slugs):
        return lambda: [png_writer(ws / "output" / s / "final.png") for s in slugs]

    ex = FakeAgy([(ok(turn(0, usage=(100, 10, 50)), elapsed=60), write("ring")),
                  (ok(turn(2, usage=(200, 20, 70)), elapsed=40), write("m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=lambda s: None)
    assert r.exit_status == "complete" and r.nudges == 1 and r.active_s == 100
    assert ex.calls[0] == [*BASE, "-p", "# The task\n"]
    assert ex.calls[1][:-1] == [*BASE, "-c", "-p"] and ex.calls[1][-1].startswith(NUDGE_PREFIX)
    assert "output/m82/final.png" in ex.calls[1][-1]
    assert [a.action for a in r.attempts] == ["initial", "nudge"]

    AGY.finalize(ws, SPEC, "1.5.24")
    doc = json.loads((ws / ".astrobench" / "transcript.json").read_text())
    assert [(s["source"], s["message"][:9]) for s in doc["steps"]] == [
        ("user", "# The tas"), ("agent", "done"), ("user", NUDGE_PREFIX[:9]), ("agent", "done")]
    assert doc["final_metrics"]["total_prompt_tokens"] == 100 + 50 + 200 + 70
    assert doc["final_metrics"]["total_completion_tokens"] == 30


def test_run_model_rate_limit_resends_task_until_delivered_then_resumes(ws, png_writer):
    limited = ndjson(result("ERROR", error="RESOURCE_EXHAUSTED"))
    delivered_then_limited = turn(0, status="ERROR").replace('"response": ""', '"error": "429 RESOURCE_EXHAUSTED"')
    sleeps = []
    ex = FakeAgy([(fail(1, out=limited, elapsed=2), None),
                  (fail(1, out=delivered_then_limited, elapsed=5), None),
                  (ok(turn(2), elapsed=10), lambda: [png_writer(ws / "output" / s / "final.png") for s in SLUGS])])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=sleeps.append)
    assert [a.kind for a in r.attempts] == ["rate_limited", "rate_limited", "ok"]
    assert ex.calls[0] == ex.calls[1] == [*BASE, "-p", "# The task\n"]
    assert ex.calls[2][:-1] == [*BASE, "-c", "-p"] and r.attempts[2].action == "resume_after_pause"
    assert r.exit_status == "complete" and len(r.pauses) == 2 and sleeps == [1800, 1800]


def test_run_model_auth_failure_is_infra_error(ws):
    ex = FakeAgy([(fail(1, out="Authentication required. Please visit the URL to log in:\n"), None)])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=lambda s: None)
    assert r.exit_status == "infra_error" and r.attempts[0].kind == "auth_error"


# --- registry and cost ---

def test_load_models_with_and_without_prices(tmp_path):
    from astrobench.runner.models import load_models

    p = tmp_path / "models.toml"
    p.write_text('[models.d]\ndevin_model = "d-uid"\nprice_in_per_mtok = 4\nprice_cached_per_mtok = 0.2\n'
                 'price_out_per_mtok = 20\n'
                 '[models.g]\nharness = "agy"\ncli_model = "g-uid"\nextra_args = []\n'
                 '[models.n]\ndevin_model = "n-uid"\n')
    m = load_models(p)
    assert m["d"] == ModelSpec("d", "d-uid", (), 4.0, 0.2, 20.0)
    assert (m["d"].harness, m["d"].cli_model) == ("devin", "d-uid")
    assert m["g"] == ModelSpec("g", None, (), None, None, None, harness="agy", cli_model="g-uid")
    assert m["n"].price_in_per_mtok is None and estimate_cost(Usage(10, 10, 0), m["n"]) is None
    assert estimate_cost(Usage(10**6, 0, 0), m["g"]) is None


@pytest.mark.parametrize("body,match", [('harness = "codex"\ncli_model = "x"', "unknown harness"),
                                        ('harness = "agy"\ndevin_model = "x"', "needs cli_model"),
                                        ('cli_model = "x"', "needs devin_model")])
def test_load_models_rejects_bad_harness_entries(tmp_path, body, match):
    from astrobench.runner.models import load_models

    p = tmp_path / "models.toml"
    p.write_text(f"[models.a]\n{body}\n")
    with pytest.raises(ValueError, match=match):
        load_models(p)


def test_estimate_cost_with_one_price_missing_is_none():
    assert estimate_cost(Usage(1, 1, 0), ModelSpec("m", "x", (), 1.0, None, 1.0)) is None


def test_repo_registry_has_the_agy_entry():
    from astrobench.runner.models import load_models

    m = load_models(Path(__file__).resolve().parents[2] / "agent_eval" / "models.toml")["gemini-4-neon-medium"]
    assert m == ModelSpec("gemini-4-neon-medium", None, (), None, None, None, harness="agy",
                          cli_model="gemini-4-neon-medium")


def test_devin_harness_commands_are_unchanged(tmp_path):
    spec = ModelSpec("m", "claude-opus-5-5-medium", (), 4.0, 0.2, 20.0)
    common = ["devin", "--model", "claude-opus-5-5-medium", "--permission-mode", "dangerous",
              "--respect-workspace-trust", "false", "--process-model", "in-process",
              "--export", "/workspace/.astrobench/transcript.json"]
    assert harness_for(spec) is DEVIN
    assert DEVIN.initial_cmd(spec, tmp_path) == [*common, "--prompt-file", "instruction.md", "-p"]
    assert DEVIN.resume_cmd(spec, "n") == [*common, "-c", "-p", "n"]
    assert (DEVIN.process_name, DEVIN.version_cmd, DEVIN.default_image) == ("devin", ("devin", "--version"),
                                                                           "astrobench-devin:latest")
    assert (DEVIN.creds_volume, DEVIN.creds_mount) == ("astrobench-devin-creds", "/home/agent/.devin-auth")
    assert DEVIN.classify is devin.classify and DEVIN.prompt_delivered is devin.prompt_delivered
    DEVIN.after_turn(tmp_path, common, ok("x"))
    DEVIN.finalize(tmp_path, spec, "1")
    assert list(tmp_path.iterdir()) == []  # Devin hooks never touch the workspace
