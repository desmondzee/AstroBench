import json

import pytest

from astrobench.runner.devin import ModelSpec, initial_cmd
from astrobench.runner.loop import CONTINUE_TEXT, ExecResult, classify, run_model
from astrobench.runner.outputs import NUDGE_PREFIX

SPEC = ModelSpec("m", "swe-2-1-medium", (), 0, 0, 0)
SLUGS = ["ring", "m82"]


def ok(elapsed=100.0, out="done"):
    return ExecResult(exit_code=0, stdout=out, stderr="", elapsed_s=elapsed, timed_out=False)


def fail(code=1, out="", err="", elapsed=10.0):
    return ExecResult(exit_code=code, stdout=out, stderr=err, elapsed_s=elapsed, timed_out=False)


class FakeExecutor:
    """Replays a script of (ExecResult, side_effect) pairs; records every (cmd, timeout_s)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[tuple[list[str], float]] = []

    def run(self, inner_cmd, timeout_s):
        self.calls.append((list(inner_cmd), timeout_s))
        result, effect = self.script.pop(0)
        if effect:
            effect()
        return result


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "output").mkdir()
    return tmp_path


@pytest.fixture
def write(ws, png_writer):
    def _w(*slugs, bitdepth=16):
        return lambda: [png_writer(ws / "output" / s / "final.png", bitdepth=bitdepth) for s in slugs]
    return _w


def delivered(ws, *more):
    """Side effect: Devin's export now holds the user prompt (the task reached the model)."""
    def _d():
        (ws / ".astrobench").mkdir(exist_ok=True)
        (ws / ".astrobench" / "transcript.json").write_text(
            json.dumps({"steps": [{"source": "system", "message": "sys"}, {"source": "user", "message": "task"}]}))
        for m in more:
            m()
    return _d


class Sleeper:
    def __init__(self):
        self.calls = []

    def __call__(self, s):
        self.calls.append(s)


# --- classify ---

def test_classify_ok_on_zero_exit_even_if_text_mentions_quota():
    assert classify(ok(out="checked the API quota")) == "ok"


def test_classify_auth_error_signature():
    assert classify(fail(1, out="Logged in as nobody\nError: Login canceled")) == "auth_error"
    assert classify(fail(1, err="Error: Login canceled")) == "auth_error"


@pytest.mark.parametrize("text", ["Rate limit exceeded", "rate-limit hit", "ratelimited", "Quota exhausted",
                                  "Insufficient credits", "You are out of credits",
                                  "You have reached your usage limit"])
def test_classify_rate_limited(text):
    assert classify(fail(1, err=text)) == "rate_limited"


def test_classify_rate_limited_from_stdout_error_line():
    assert classify(fail(1, out="working...\nError: rate limit exceeded, try later")) == "rate_limited"


@pytest.mark.parametrize("out", ["I checked the photographer credit line and the API quota docs",
                                 "credits: NASA/ESA; rate limit of the Gaia archive is 10 req/s",
                                 "  Error: quota is mentioned mid-line"])
def test_classify_ignores_rate_words_in_ordinary_stdout(out):
    assert classify(fail(1, out=out)) == "crashed"


@pytest.mark.parametrize("err", ["Error response from daemon: No such container: astrobench-x",
                                 "Error response from daemon: container 1a2b is not running"])
def test_classify_dead_container(err):
    assert classify(fail(1, err=err)) == "container_gone"


def test_classify_container_reported_dead_by_executor():
    r = ExecResult(exit_code=137, stdout="", stderr="", elapsed_s=1.0, timed_out=False, container_alive=False)
    assert classify(r) == "container_gone"


def test_classify_crashed_otherwise():
    assert classify(fail(2, err="panic: something broke")) == "crashed"


# --- run_model ---

def test_completes_without_nudges_when_all_outputs_written(ws, write):
    ex = FakeExecutor([(ok(100), write("ring", "m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "complete" and r.nudges == 0 and r.active_s == 100
    assert ex.calls[0][0] == initial_cmd(SPEC)
    assert {s: o.status for s, o in r.outputs.items()} == {"ring": "ok", "m82": "ok"}
    assert len(r.attempts) == 1 and r.attempts[0].action == "initial"


def test_bad_format_is_nudged_with_reason_and_fixed(ws, write):
    ex = FakeExecutor([(ok(), write("ring", "m82", bitdepth=8)), (ok(), write("ring", "m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    nudge = ex.calls[1][0][-1]
    assert nudge.startswith(NUDGE_PREFIX)
    assert "output/ring/final.png — 8-bit RGB 4x3; must be a 16-bit RGB PNG" in nudge
    assert "output/m82/final.png — 8-bit RGB 4x3" in nudge
    assert r.exit_status == "complete" and r.nudges == 1
    assert {s: o.status for s, o in r.outputs.items()} == {"ring": "ok", "m82": "ok"}


def test_bad_format_left_after_max_nudges_is_incomplete(ws, write):
    ex = FakeExecutor([(ok(), write("ring", "m82", bitdepth=8))] + [(ok(), None)] * 5)
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "incomplete" and r.nudges == 5 and len(ex.calls) == 6
    assert r.outputs["ring"].status == "bad_format"


def test_dead_container_is_infra_error_not_nudged(ws):
    ex = FakeExecutor([(fail(1, err="Error response from daemon: No such container: c1"), None)])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "infra_error" and len(ex.calls) == 1
    assert r.attempts[0].kind == "container_gone"


def test_nudges_with_missing_slugs_until_complete(ws, write):
    ex = FakeExecutor([(ok(100), write("ring")), (ok(50), write("m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    second = ex.calls[1][0]
    assert "-c" in second and second[-1].startswith(NUDGE_PREFIX)
    assert "output/m82/final.png" in second[-1] and "output/ring/final.png" not in second[-1]
    assert r.exit_status == "complete" and r.nudges == 1 and r.active_s == 150


def test_stops_after_max_nudges_as_incomplete(ws):
    ex = FakeExecutor([(ok(10), None)] * 6)
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "incomplete" and r.nudges == 5 and len(ex.calls) == 6
    assert all(o.status == "missing" for o in r.outputs.values())


def test_crash_is_treated_like_a_normal_end_and_nudged(ws, write):
    ex = FakeExecutor([(fail(2, err="panic"), None), (ok(), write("ring", "m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "complete" and r.nudges == 1
    assert r.attempts[0].kind == "crashed"


def test_rate_limit_pauses_and_does_not_count_pause_or_nudge(ws, write):
    sleeper = Sleeper()
    ex = FakeExecutor([(fail(1, err="Error: rate limit exceeded", elapsed=50), delivered(ws, write("ring"))),
                       (ok(30), write("m82"))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=sleeper)
    assert sleeper.calls == [1800]
    assert r.active_s == 80 and r.nudges == 0 and r.exit_status == "complete"
    assert r.pauses == [{"after_active_s": 50, "pause_s": 1800}]
    second = ex.calls[1][0]
    assert "-c" in second and "output/m82/final.png" in second[-1]
    assert r.attempts[1].action == "resume_after_pause"


def test_rate_limit_resume_when_nothing_missing_uses_continue_text(ws, write):
    ex = FakeExecutor([(fail(1, err="quota", elapsed=5), delivered(ws, write("ring", "m82"))), (ok(5), None)])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert ex.calls[1][0][-1] == CONTINUE_TEXT and r.exit_status == "complete"


def test_rate_limit_before_prompt_delivered_retries_the_initial_turn(ws, write):
    """Rate-limited before the model saw the task: `-c` would resume an empty session, so resend it."""
    ex = FakeExecutor([(fail(1, err="Error: rate limit reached", elapsed=2), None),
                       (fail(1, err="Error: rate limit reached", elapsed=2), None),
                       (ok(40), delivered(ws, write("ring", "m82")))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert [c[0] for c in ex.calls] == [initial_cmd(SPEC)] * 3
    assert [a.action for a in r.attempts] == ["initial"] * 3
    assert r.exit_status == "complete" and len(r.pauses) == 2


def test_rate_limit_with_transcript_lacking_user_step_retries_initial(ws):
    (ws / ".astrobench").mkdir()
    (ws / ".astrobench" / "transcript.json").write_text(json.dumps({"steps": [{"source": "system"}]}))
    ex = FakeExecutor([(fail(1, err="quota", elapsed=1), None), (ok(1), None)] + [(ok(1), None)] * 5)
    run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert ex.calls[1][0] == initial_cmd(SPEC)


def test_pause_is_logged(ws, write, capsys):
    ex = FakeExecutor([(fail(1, out="Logged in as someone@example.com\nError: rate limit reached", elapsed=1), None),
                       (ok(1), delivered(ws, write("ring", "m82")))])
    run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    err = capsys.readouterr().err
    assert "rate limited" in err and "Error: rate limit reached" in err and "example.com" not in err


def test_too_many_pauses_is_rate_limit_exhausted(ws):
    ex = FakeExecutor([(fail(1, err="usage limit", elapsed=1), None)] * 4)
    sleeper = Sleeper()
    r = run_model(SPEC, ws, ex, SLUGS, sleep=sleeper, max_pauses=3)
    assert r.exit_status == "rate_limit_exhausted" and len(r.pauses) == 3 and len(ex.calls) == 4


def test_auth_error_returns_infra_error(ws):
    ex = FakeExecutor([(fail(1, out="Error: Login canceled", elapsed=2), None)])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "infra_error" and len(ex.calls) == 1
    assert set(r.outputs) == set(SLUGS)


def test_auth_error_mid_run_returns_infra_error(ws, write):
    ex = FakeExecutor([(ok(100), write("ring")), (fail(1, err="Error: Login canceled"), None)])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "infra_error" and r.outputs["ring"].status == "ok"


def test_safety_cap_stops_run(ws, write):
    ex = FakeExecutor([(ok(36000), write("ring", bitdepth=8))])
    r = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert r.exit_status == "safety_cap" and len(ex.calls) == 1
    assert r.outputs["ring"].status == "bad_format" and r.outputs["m82"].status == "missing"


def test_executor_timeout_is_safety_cap(ws):
    timed_out = ExecResult(exit_code=-1, stdout="", stderr="", elapsed_s=35999.0, timed_out=True)
    r = run_model(SPEC, ws, FakeExecutor([(timed_out, None)]), SLUGS, sleep=Sleeper())
    assert r.exit_status == "safety_cap"


def test_timeout_passed_to_executor_is_remaining_budget(ws, write):
    ex = FakeExecutor([(ok(1000), None), (ok(10), write("ring", "m82"))])
    run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper())
    assert ex.calls[0][1] == 36000 and ex.calls[1][1] == 35000


def test_attempts_keep_output_for_the_log(ws, write):
    ex = FakeExecutor([(ok(1, out="hello"), write("ring", "m82"))])
    a = run_model(SPEC, ws, ex, SLUGS, sleep=Sleeper()).attempts[0]
    assert (a.stdout, a.exit_code, a.kind, a.cmd) == ("hello", 0, "ok", initial_cmd(SPEC))
