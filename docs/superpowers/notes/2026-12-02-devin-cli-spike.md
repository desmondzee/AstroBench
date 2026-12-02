# Devin CLI spike — 2026-12-02 (Task 1)

Host: Brev box `watson` (DGX Spark, aarch64, Docker 29.6.2). Devin CLI **3000.16.11**.

## Result: GATE PASSED
Image viewing works inside the container. Prompt: "Open the image file test.png … describe exactly what
you see". Test image: red left half, blue right half, white "7" in the centre. All four described it
correctly, using only the image viewer:

| model | result | wall time |
|---|---|---|
| swe-2-1-medium | correct | 7 s |
| claude-opus-5-5-medium | correct (also gave 400×240 and the boundary at x≈200) | 10 s |
| kimi-k3-1-pro-medium | correct | 7 s |
| gpt-6-sol-medium | correct | 6 s |

## Image / install
- `agent_eval/runner/Dockerfile`: debian bookworm-slim, user `agent` (uid 1000), uv, Devin via the
  installer script. The installer ends by running `devin setup`, an interactive login that fails in
  `docker build`. We run it from a file with stdin closed and `|| true`, then check `devin --version`.
- The binary lives in `~/.local/share/devin/cli/_versions/<v>/bin/devin`, symlinked into
  `~/.local/bin`. So **never mount a volume over `~/.local/share/devin`**, because that would hide the
  binary.

## Auth
- Login: `devin auth login --force-manual-token-flow`. It prints an `app.devin.ai/auth/cli/continue?...`
  URL; the user signs in and pastes back a code.
- Credentials: `~/.local/share/devin/credentials.toml`. It holds a static `windsurf_api_key` plus server
  URLs. **No refresh token**, so a copied file stays valid.
- Storage: Docker volume `astrobench-devin-creds` holds `credentials.toml` (mode 600, uid 1000). It is
  mounted read-only at `/home/agent/.devin-auth`. `entrypoint.sh` copies it into place when the
  container starts.
- Auth failure signature: **exit 1**, with `Error: Login canceled` on stdout/stderr. Devin tries an
  interactive login, and stdin is closed.
- On startup the CLI prints a banner on stdout that includes the account email (`Logged in as …`).
  **Scrub stdout and transcripts before publishing.**

## Headless invocation (confirmed)
```
devin --model <model_uid> --permission-mode dangerous --respect-workspace-trust false \
      --process-model in-process --export /workspace/<file>.json [--prompt-file F | -p "<prompt>"]
```
- `-p/--print [<PROMPT>]` runs one non-interactive turn; the agent loops over tools until it is done,
  then exits 0.
- `--process-model in-process` avoids the background daemon, which suits containers.
- **Effort is part of the model id** (e.g. `claude-opus-5-5-medium`, `gpt-6-sol-medium`). There is no
  separate flag.

## Resume (confirmed)
Inside the same long-lived container, `devin … -c --export … -p "<nudge>"` continues the most recent
session in the working directory. The test kept the same `session_id` (`free-baryonyx`), and the model
remembered what it had done earlier. `-r <session_id>` also exists. `devin list` without a session
prints "No session selected".

## Export format
`--export` writes **ATIF-v1.7** JSON: `schema_version`, `session_id`, `agent{name,version,model_name,
tool_definitions,extra}`, `steps[{step_id,timestamp,source,message,extra}]`,
`final_metrics{total_prompt_tokens,total_completion_tokens,total_cached_tokens,total_steps}`.
The export is cumulative over the whole session, so on resume the last export is the full transcript.
It contains no credits field. We estimate cost from tokens using the per-model prices that
`devin models list` shows.

## Not observed
- Credit/rate-limit exhaustion. Fallback rule: a non-zero exit whose output matches
  `/rate.?limit|quota|credit|usage limit/i` counts as rate-limited.

## Models (snapshot in `agent_eval/models.snapshot.json`)
Round-1 candidates: `claude-opus-5-5-medium` ($4 in / $20 out per Mtok), `kimi-k3-1-pro-medium`
($2 / $10), GPT "Sol" (see the open question: the list has `gpt-6-sol-*` at $2 / $10 and
`gpt-5-6-sol-*` at $5 / $30, but no "6.2 Sol"; `gpt-6-2-astra-*` exists at $8 / $40).

## Deviation from the plan
Workspaces live **inside the repo clone** on the box (`~/AstroBench/runs/`, gitignored), not in
`~/astrobench-runs/`, because the user requires that all work on the Brev boxes stays inside the repo
clone. Containers mount only the workspace subfolder and never the repo root.
