"""Antigravity CLI (`agy`) harness: command builders, classifier, and the stream-json -> ATIF transcript.

Facts from the agy 1.5.24 spike:
- headless: `agy --model <id> --dangerously-skip-permissions --output-format stream-json -p "<prompt>"`;
  `-c` continues the most recent conversation. There is no prompt-file flag, so the instruction text
  itself is the `-p` argument.
- stream-json is NDJSON on stdout, one process per turn: `init`, `step_update`s, and a final `result`.
- agy has a built-in image-generation tool; the benchmark forbids generative models, so every turn
  denies it with session-only `--settings`.
- `agy usage` prints one line per quota, tab-separated: `<models>\t<limit> Remaining\t<pct>%\t<reset time>`.

agy keeps no export file, so after every turn the runner appends that turn's raw stdout (preceded by a
runner-written `astrobench_turn` line holding the prompt it sent) to a stream file, and converts the
stream into an ATIF-like transcript. Both live in a runner-owned directory next to the workspace,
`<runs root>/<workspace name>.agy/`, outside the container's bind mount: the agent can neither edit
the record nor plant symlinks the host would follow. Writes there still refuse symlinks.
"""
import json
import os
import re
import stat
import sys
from pathlib import Path

from astrobench.runner.models import ModelSpec
from astrobench.runner.turns import CONTAINER_GONE, RATE_LIMIT, ExecResult, Executor, Kind

NAME = "agy"
RUN_HARNESS = "antigravity-cli"  # run.json "harness" and the transcript's agent name
PROCESS_NAME = "agy"
VERSION_CMD = ("agy", "--version")
USAGE_CMD = ("agy", "usage")
KNOWN_GOOD_VERSION = "1.5.25"  # the version the stream format, flags and classifier were checked against
DEFAULT_IMAGE = "astrobench-agy:latest"
CREDS_VOLUME = "astrobench-agy-creds"
CREDS_MOUNT = "/home/agent/.agy-auth"  # entrypoint.sh overlays this directory onto /home/agent

SETTINGS = '{"permissions":{"deny":["generate_image"]}}'

STREAM_NAME = "agy-stream.jsonl"
TRANSCRIPT_NAME = "transcript.json"
TURN_EVENT = "astrobench_turn"  # runner-written line, not agy output

_AUTH = re.compile(r"Authentication required|authentication failed|Please sign in", re.IGNORECASE)
# Antigravity's Gemini quota (five-hour and weekly limits); its exact error text is not known yet.
# "exhausted" / "limit reached" count only next to a quota word, so a "context window exhausted" or
# "max steps limit reached" failure is not paused for a day. `agy usage` (quota_exhausted) backs this up.
_RATE_LIMIT = re.compile(
    rf"{RATE_LIMIT.pattern}|RESOURCE_EXHAUSTED|\b429\b"
    r"|(?:quota|capacity|usage|rate|weekly|daily|hourly|five.?hour)[^\n]{0,40}?(?:exhausted|limit reached)",
    re.IGNORECASE)
_USAGE_EXHAUSTED = re.compile(r"Remaining\s+0(?:\.0+)?\s*%", re.IGNORECASE)

# step_update fields that are bookkeeping, not content
_BOOKKEEPING = frozenset({"conversation_id", "step_index", "state", "step_type", "duration_seconds", "usage",
                          "text_delta"})
_SYSTEM_TYPES = frozenset({"error_message", "system_message"})


# --- runner-owned files ---

def record_dir(workspace: Path) -> Path:
    """`<runs root>/<workspace name>.agy/`: next to the workspace, outside the container's bind mount."""
    workspace = Path(workspace)
    return workspace.parent / f"{workspace.name}.agy"


def stream_path(workspace: Path) -> Path:
    return record_dir(workspace) / STREAM_NAME


def transcript_path(workspace: Path) -> Path:
    return record_dir(workspace) / TRANSCRIPT_NAME


def _real_record_dir(workspace: Path) -> Path:
    """Create the record directory if needed; refuse a symlink or non-directory in its place."""
    d = record_dir(workspace)
    try:
        os.mkdir(d, 0o755)
    except FileExistsError:
        pass
    if not stat.S_ISDIR(os.lstat(d).st_mode):
        raise OSError(f"{d} is not a real directory; refusing to write the agy record there")
    return d


def _append_nofollow(path: Path, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(data)


def _write_atomic(path: Path, data: str) -> None:
    """Write via a temporary file and rename; the rename replaces a symlink rather than following it."""
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def _read_nofollow(path: Path) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


# --- commands ---

def _base(model: ModelSpec) -> list[str]:
    return [
        "agy", "--model", model.cli_model, *model.extra_args,
        "--dangerously-skip-permissions",
        "--output-format", "stream-json",
        "--settings", SETTINGS,
    ]


def initial_cmd(model: ModelSpec, instruction: str) -> list[str]:
    return [*_base(model), "-p", instruction]


def resume_cmd(model: ModelSpec, nudge: str) -> list[str]:
    """Continue the most recent conversation (`-c`) with one more headless turn."""
    return [*_base(model), "-c", "-p", nudge]


def read_instruction(workspace: Path) -> str:
    return (Path(workspace) / "instruction.md").read_text(encoding="utf-8")


def prompt_of(cmd: list[str]) -> str | None:
    """The `-p` argument of an agy command line."""
    for i in range(len(cmd) - 2, -1, -1):
        if cmd[i] == "-p":
            return cmd[i + 1]
    return None


# --- stream ---

def _events(text: str, drop_partial_tail: bool = False) -> tuple[list[dict], list[str]]:
    """(JSON object lines, other non-empty lines) of NDJSON output.

    With drop_partial_tail, a last line without a newline (cut off by a timeout) is ignored.
    """
    lines = text.splitlines()
    if drop_partial_tail and lines and not text.endswith(("\n", "\r")):
        lines = lines[:-1]
    events, other = [], []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            other.append(line)
            continue
        if isinstance(ev, dict):
            events.append(ev)
        else:
            other.append(line)
    return events, other


def record_turn(workspace: Path, cmd: list[str], r: ExecResult) -> None:
    """Append one turn to the runner-owned stream: a runner line with the prompt sent, then agy's raw stdout."""
    path = _real_record_dir(workspace) / STREAM_NAME
    marker = {"event": TURN_EVENT, "prompt": prompt_of(cmd), "exit_code": r.exit_code,
              "timed_out": r.timed_out, "elapsed_s": r.elapsed_s}
    out = r.stdout if not r.stdout or r.stdout.endswith("\n") else r.stdout + "\n"
    _append_nofollow(path, json.dumps(marker, ensure_ascii=False) + "\n" + out)


def _step(ev: dict) -> dict | None:
    su = ev.get("step_update") if ev.get("event") == "step_update" else None
    return su if isinstance(su, dict) else None


def prompt_delivered(workspace: Path) -> bool:
    """True once any turn's stream shows the prompt reached the model (a DONE `user_input` step)."""
    text = _read_nofollow(stream_path(workspace))
    if not text:
        return False
    for ev in _events(text)[0]:
        su = _step(ev)
        if su and su.get("step_type") == "user_input" and su.get("state") == "DONE":
            return True
    return False


# --- classifier ---

def _error_text(r: ExecResult, events: list[dict], other: list[str], result: dict | None) -> str:
    """agy's own error output only: stderr, non-JSON stdout lines, the result's error and error steps."""
    parts = [r.stderr, *other]
    if result is not None and result.get("error") is not None:
        err = result["error"]
        parts.append(err if isinstance(err, str) else json.dumps(err))
    for ev in events:
        su = _step(ev)
        if su and su.get("step_type") == "error_message":
            for key in ("text_delta", "error", "message"):
                v = su.get(key)
                if v:
                    parts.append(v if isinstance(v, str) else json.dumps(v))
    return "\n".join(p for p in parts if p)


def classify(r: ExecResult) -> Kind:
    if r.timed_out:
        # The loop ends a timed-out turn as safety_cap; its cut-off stdout must not read as an auth error.
        return "crashed"
    events, other = _events(r.stdout, drop_partial_tail=True)
    results = [ev["result"] for ev in events if ev.get("event") == "result" and isinstance(ev.get("result"), dict)]
    result = results[-1] if results else None
    result_failed = result is not None and result.get("status") not in (None, "SUCCESS")
    if r.exit_code == 0 and not result_failed:
        return "ok"
    if r.exit_code != 0 and (not r.container_alive or CONTAINER_GONE.search(r.stderr)):
        return "container_gone"
    errors = _error_text(r, events, other, result)
    if _AUTH.search(errors):
        return "auth_error"
    if _RATE_LIMIT.search(errors):
        return "rate_limited"
    return "crashed"


def usage_exhausted(text: str) -> str | None:
    """The first `agy usage` line showing a quota with 0% remaining, or None."""
    for line in text.splitlines():
        if _USAGE_EXHAUSTED.search(line):
            return line.strip()
    return None


def quota_exhausted(executor: Executor, r: ExecResult, kind: Kind) -> Kind:
    """After a crashed turn (unknown error text), ask `agy usage`: a quota at 0% makes it rate_limited."""
    if kind != "crashed" or r.timed_out:
        return kind
    try:
        u = executor.run(list(USAGE_CMD), timeout_s=120)
    except Exception as e:  # a failed check must never end the run
        print(f"[astrobench] `agy usage` failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return kind
    line = usage_exhausted(u.stdout) if u.exit_code == 0 else None
    if line is None:
        return kind
    print(f"[astrobench] agy quota exhausted ({line.replace(chr(9), ' | ')}); treating the turn as rate limited",
          file=sys.stderr, flush=True)
    return "rate_limited"


# --- transcript ---

def _flatten(value: object) -> str:
    """All string content of a value, joined by newlines (keys dropped; numbers and booleans kept)."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(t for t in (_flatten(v) for v in value.values()) if t)
    if isinstance(value, list):
        return "\n".join(t for t in (_flatten(v) for v in value) if t)
    return json.dumps(value)


def _usage_totals(usages) -> tuple[int, int, int]:
    """(input excluding cache, cache read, output) summed over usage dicts."""
    def total(field: str) -> int:
        return sum(int(u.get(field) or 0) for u in usages)
    return total("input_tokens"), total("cache_read_tokens"), total("output_tokens")


def stream_to_atif(text: str, model_name: str | None = None, version: str | None = None) -> dict:
    """Convert the stream file (agy NDJSON plus runner turn lines) into an ATIF-v1.7-like transcript.

    - Each turn's prompt becomes a user step once agy reports the prompt delivered (a `user_input` step).
    - `agent_response`: agent text is the concatenated `text_delta`s (thinking-only steps, with no text,
      are dropped).
    - Any step carrying `tool_info` / `tool_name` (whatever its step type) becomes an agent step with one tool
      call and, once DONE, its observation.
    - error/system messages become `system` steps: their text if they carry any, else their step type.
    - Any other step type that carries content becomes an agent step with a pseudo tool call named after the
      type, whose arguments hold the content, so its commands and URLs are published and scanned; content-free
      ones become `system` steps. Unknown types are counted in `extra.unknown_step_types`.
    Token totals sum the DONE `agent_response` usages, de-duplicated by (conversation_id, step_index); when a
    conversation's cumulative `result` usage is larger (steps cut off before DONE), the larger value is used.
    """
    order: list[tuple] = []  # keys in first-seen order (prompt steps get unique keys)
    recs: dict[tuple, dict] = {}
    usages: dict[tuple, dict] = {}
    result_usage: dict[str, dict] = {}
    unknown: dict[str, int] = {}
    unparsed = 0
    session_id = None
    init_model = None
    pending_prompt: str | None = None
    n_prompts = 0

    def flush_prompt() -> None:
        nonlocal pending_prompt, n_prompts
        if pending_prompt is not None:
            key = ("prompt", n_prompts)
            n_prompts += 1
            recs[key] = {"kind": "user", "text": pending_prompt}
            order.append(key)
            pending_prompt = None

    def rec(key: tuple, kind: str, stype: str) -> dict:
        r = recs.get(key)
        if r is None:
            r = recs[key] = {"kind": kind, "type": stype, "text": [], "content": {}, "done": False}
            order.append(key)
        return r

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            unparsed += 1
            continue
        if not isinstance(ev, dict):
            unparsed += 1
            continue
        kind = ev.get("event")
        if kind == TURN_EVENT:
            p = ev.get("prompt")
            pending_prompt = p if isinstance(p, str) else ""
            continue
        if kind == "init":
            session_id = ev.get("conversation_id") or session_id
            init = ev.get("init") if isinstance(ev.get("init"), dict) else {}
            init_model = init.get("model") or init_model
            continue
        if kind == "result":
            res = ev.get("result") if isinstance(ev.get("result"), dict) else {}
            conv = res.get("conversation_id") or ev.get("conversation_id") or session_id
            if isinstance(res.get("usage"), dict):
                result_usage[str(conv)] = res["usage"]
            continue
        su = _step(ev)
        if su is None:
            continue
        conv = su.get("conversation_id") or ev.get("conversation_id") or session_id
        idx = su.get("step_index")
        key = (conv, idx)
        stype = str(su.get("step_type") or "")
        done = su.get("state") == "DONE"
        delta = su.get("text_delta")
        if stype == "user_input":
            flush_prompt()
            continue
        if stype == "agent_response":
            flush_prompt()
            r = rec(key, "text", stype)
            if isinstance(delta, str):
                r["text"].append(delta)
            if done and isinstance(su.get("usage"), dict):
                usages[key] = su["usage"]
            continue
        info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else None
        if stype == "tool" or info is not None or su.get("tool_name"):
            flush_prompt()
            info = info or {}
            r = rec(key, "tool", stype)
            r["kind"] = "tool"
            r["name"] = info.get("name") or su.get("tool_name") or r.get("name") or stype or "tool"
            if "parameters" in info:
                r["params"] = info["parameters"]
            else:
                # e.g. a `subagent` step (tool_name invoke_subagent) carries its call in `subagent_info`
                content = {k: v for k, v in su.items() if k not in _BOOKKEEPING and k not in ("tool_info", "tool_name")}
                if content:
                    r["params"] = {**r.get("params", {}), **content}
            if done:
                r["done"] = True
                r["output"] = info.get("output", "")
            if isinstance(delta, str):
                r["text"].append(delta)
            continue
        if stype not in _SYSTEM_TYPES and key not in recs:
            unknown[stype or "?"] = unknown.get(stype or "?", 0) + 1
            flush_prompt()
        r = rec(key, "system" if stype in _SYSTEM_TYPES else "other", stype)
        if isinstance(delta, str):
            r["text"].append(delta)
        r["content"].update({k: v for k, v in su.items() if k not in _BOOKKEEPING})

    out_steps: list[dict] = []
    for key in order:
        r = recs[key]
        k = r["kind"]
        if k == "user":
            step = {"source": "user", "message": r["text"]}
        elif k == "text":
            message = "".join(r["text"])
            if not message:
                continue
            step = {"source": "agent", "message": message}
        elif k == "tool":
            call_id = f"agy-{key[1]}"
            step = {"source": "agent", "message": "".join(r["text"]), "tool_calls": [{
                "tool_call_id": call_id, "function_name": r["name"], "arguments": r.get("params", {})}]}
            if r["done"]:
                step["observation"] = {"results": [{"source_call_id": call_id, "content": r.get("output", "")}]}
        else:
            text = "".join(r["text"])
            content = _flatten(r["content"])
            if k == "system" or not (text or content):
                body = "\n".join(t for t in (text, content) if t)
                step = {"source": "system", "message": f"{r['type']}: {body}" if body else r["type"]}
            else:
                step = {"source": "agent", "message": text, "tool_calls": [{
                    "tool_call_id": f"agy-{key[1]}", "function_name": r["type"] or "step",
                    "arguments": {**r["content"], **({"text": text} if text else {})}}]}
        out_steps.append({"step_id": len(out_steps) + 1, **step})

    # Per conversation: step sums, or the cumulative result usage where that is larger.
    by_conv: dict[str, list[dict]] = {}
    for (conv, _), u in usages.items():
        by_conv.setdefault(str(conv), []).append(u)
    prompt = cached = completion = 0
    short_of_result = []
    for conv in sorted(set(by_conv) | set(result_usage)):
        i, c, o = _usage_totals(by_conv.get(conv, []))
        if conv in result_usage:
            ri, rc, ro = _usage_totals([result_usage[conv]])
            if ri + rc > i + c or ro > o:
                short_of_result.append(conv)
                i, c, o = max(i, ri), max(c, rc), max(o, ro)
        prompt += i + c
        cached += c
        completion += o
    extra: dict = {"unparsed_lines": unparsed}
    if unknown:
        extra["unknown_step_types"] = unknown
    if result_usage:
        extra["result_usage"] = result_usage
    if short_of_result:
        extra["usage_from_result"] = short_of_result
    return {
        "schema_version": "ATIF-v1.7",
        "session_id": session_id,
        "agent": {"name": RUN_HARNESS, "version": version, "model_name": model_name or init_model},
        "steps": out_steps,
        "final_metrics": {
            "total_prompt_tokens": prompt,
            "total_completion_tokens": completion,
            "total_cached_tokens": cached,
            "total_steps": len(out_steps),
        },
        "extra": extra,
    }


def write_transcript(workspace: Path, model: ModelSpec, version: str | None) -> bool:
    """Rebuild the transcript from the runner-owned stream. False (nothing written) if there is no stream."""
    text = _read_nofollow(stream_path(workspace))
    if text is None:
        return False
    doc = stream_to_atif(text, model.cli_model, version)
    _write_atomic(_real_record_dir(workspace) / TRANSCRIPT_NAME, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    return True
