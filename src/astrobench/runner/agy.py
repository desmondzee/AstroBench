"""Antigravity CLI (`agy`) harness: command builders, classifier, and the stream-json -> ATIF transcript.

Facts from the agy 1.5.24 spike:
- headless: `agy --model <id> --dangerously-skip-permissions --output-format stream-json -p "<prompt>"`;
  `-c` continues the most recent conversation in the cwd. There is no prompt-file flag, so the
  instruction text itself is the `-p` argument.
- stream-json is NDJSON on stdout, one process per turn: `init`, `step_update`s, and a final `result`.
- agy has a built-in image-generation tool; the benchmark forbids generative models, so every turn
  denies it with session-only `--settings`.

agy keeps no export file, so after every turn the runner appends that turn's raw stdout to
`<workspace>/.astrobench/agy-stream.jsonl` (preceded by a runner-written `astrobench_turn` line holding
the prompt it sent), and converts the stream into an ATIF-like transcript at the usual export path.
"""
import json
import re
from pathlib import Path

from astrobench.runner.models import CONTAINER_WORKSPACE, EXPORT_PATH, ModelSpec
from astrobench.runner.turns import CONTAINER_GONE, RATE_LIMIT, ExecResult, Kind

NAME = "agy"
RUN_HARNESS = "antigravity-cli"  # run.json "harness" and the transcript's agent name
PROCESS_NAME = "agy"
VERSION_CMD = ("agy", "--version")
DEFAULT_IMAGE = "astrobench-agy:latest"
CREDS_VOLUME = "astrobench-agy-creds"
CREDS_MOUNT = "/home/agent/.agy-auth"  # entrypoint.sh overlays this directory onto /home/agent

SETTINGS = '{"permissions":{"deny":["generate_image"]}}'

STREAM_REL = Path(".astrobench/agy-stream.jsonl")
TRANSCRIPT_REL = Path(EXPORT_PATH).relative_to(CONTAINER_WORKSPACE)
TURN_EVENT = "astrobench_turn"  # runner-written line, not agy output

_AUTH = re.compile(r"Authentication required|authentication failed|Please sign in", re.IGNORECASE)
# Antigravity's Gemini quota (five-hour and weekly limits); its exact error text is not known yet.
_RATE_LIMIT = re.compile(rf"{RATE_LIMIT.pattern}|RESOURCE_EXHAUSTED|\b429\b|limit reached|exhausted",
                         re.IGNORECASE)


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
    """Continue the most recent conversation in /workspace (`-c`) with one more headless turn."""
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

def _events(text: str) -> tuple[list[dict], list[str]]:
    """(JSON object lines, other non-empty lines) of NDJSON output."""
    events, other = [], []
    for line in text.splitlines():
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
    """Append one turn to the stream file: a runner line with the prompt sent, then agy's raw stdout."""
    path = Path(workspace) / STREAM_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    marker = {"event": TURN_EVENT, "prompt": prompt_of(cmd), "exit_code": r.exit_code,
              "timed_out": r.timed_out, "elapsed_s": r.elapsed_s}
    out = r.stdout if not r.stdout or r.stdout.endswith("\n") else r.stdout + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(marker, ensure_ascii=False) + "\n" + out)


def _read_stream(workspace: Path) -> str | None:
    try:
        return (Path(workspace) / STREAM_REL).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _step(ev: dict) -> dict | None:
    su = ev.get("step_update") if ev.get("event") == "step_update" else None
    return su if isinstance(su, dict) else None


def prompt_delivered(workspace: Path) -> bool:
    """True once any turn's stream shows the prompt reached the model (a DONE `user_input` step)."""
    text = _read_stream(workspace)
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
    events, other = _events(r.stdout)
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


# --- transcript ---

def stream_to_atif(text: str, model_name: str | None = None, version: str | None = None) -> dict:
    """Convert the stream file (agy NDJSON plus runner turn lines) into an ATIF-v1.7-like transcript.

    Each turn's prompt becomes a user step once agy reports the prompt delivered (a `user_input` step);
    agent text is the concatenated `text_delta`s of an `agent_response` step (steps with no text, i.e.
    thinking only, are dropped); a tool becomes an agent step with one tool call and, once DONE, its
    observation; error/system messages become `system` steps named by their step type. Token totals sum
    the DONE `agent_response` usages, de-duplicated by (conversation_id, step_index).
    """
    steps: list[dict] = []
    by_key: dict[tuple, dict] = {}
    texts: dict[int, list[str]] = {}  # id(step) -> text pieces
    usages: dict[tuple, dict] = {}
    unparsed = 0
    session_id = None
    init_model = None
    pending_prompt: str | None = None

    def flush_prompt() -> None:
        nonlocal pending_prompt
        if pending_prompt is not None:
            steps.append({"source": "user", "message": pending_prompt})
            pending_prompt = None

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
        su = _step(ev)
        if su is None:
            continue
        conv = su.get("conversation_id") or ev.get("conversation_id") or session_id
        idx = su.get("step_index")
        key = (conv, idx)
        stype = su.get("step_type")
        done = su.get("state") == "DONE"
        if stype == "user_input":
            flush_prompt()
            continue
        if stype == "agent_response":
            flush_prompt()
            step = by_key.get(key)
            if step is None:
                step = by_key[key] = {"source": "agent", "message": ""}
                texts[id(step)] = []
                steps.append(step)
            delta = su.get("text_delta")
            if isinstance(delta, str):
                texts[id(step)].append(delta)
            if done and isinstance(su.get("usage"), dict):
                usages[key] = su["usage"]
            continue
        if stype == "tool":
            flush_prompt()
            info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
            call_id = f"agy-{idx}"
            step = by_key.get(key)
            if step is None:
                step = by_key[key] = {"source": "agent", "message": "", "tool_calls": [{
                    "tool_call_id": call_id, "function_name": info.get("name") or su.get("tool_name") or "tool",
                    "arguments": {}}]}
                steps.append(step)
            if "parameters" in info:
                step["tool_calls"][0]["arguments"] = info["parameters"]
            if done:
                step["observation"] = {"results": [{"source_call_id": call_id, "content": info.get("output", "")}]}
            continue
        if key not in by_key and stype:
            by_key[key] = {"source": "system", "message": str(stype)}
            steps.append(by_key[key])

    out_steps = []
    for step in steps:
        if id(step) in texts:
            step["message"] = "".join(texts[id(step)])
            if not step["message"]:
                continue
        out_steps.append({"step_id": len(out_steps) + 1, **step})

    def total(field: str) -> int:
        return sum(int(u.get(field) or 0) for u in usages.values())

    cached = total("cache_read_tokens")
    return {
        "schema_version": "ATIF-v1.7",
        "session_id": session_id,
        "agent": {"name": RUN_HARNESS, "version": version, "model_name": model_name or init_model},
        "steps": out_steps,
        "final_metrics": {
            "total_prompt_tokens": total("input_tokens") + cached,
            "total_completion_tokens": total("output_tokens"),
            "total_cached_tokens": cached,
            "total_steps": len(out_steps),
        },
        "extra": {"unparsed_lines": unparsed},
    }


def write_transcript(workspace: Path, model: ModelSpec, version: str | None) -> bool:
    """Rebuild `.astrobench/transcript.json` from the stream file. False (nothing written) if there is no stream."""
    text = _read_stream(workspace)
    if text is None:
        return False
    doc = stream_to_atif(text, model.cli_model, version)
    path = Path(workspace) / TRANSCRIPT_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return True
