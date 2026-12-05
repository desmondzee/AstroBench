# Running a model (on the Docker host)

One-time setup (image + credentials volume) is in `login.md`.

A run takes hours. Start it inside `tmux` on the Docker host so an SSH drop does not end it:

```bash
tmux new -s ab-<model>            # or: tmux attach -t ab-<model>
cd ~/AstroBench
uv run astrobench runner run --model <model-slug> 2>&1 | tee runs/<model-slug>.console.log
# detach with Ctrl-b d; reattach later with: tmux attach -t ab-<model>
```

- The runner prints the workspace and the container name first. On SIGTERM/SIGHUP/Ctrl-C it removes the
  container before exiting; if the process is killed hard (SIGKILL, host reboot), remove it yourself:
  `docker rm -f astrobench-<workspace-name>` (all of them: `docker ps -aq --filter label=project=astrobench`).
- Exit status 1 means the run did not produce a model result: `infra_error` (auth failure or the
  container died, after one automatic retry in a fresh workspace) or `rate_limit_exhausted` (rate-limit
  pauses ran out; not retried). The failed first workspace stays under `runs/` and is listed in
  `run.json` `previous_attempts`.
- If collection fails or you need to redo it, re-collect an existing workspace without re-running the model:

  ```bash
  uv run astrobench runner collect --model <model-slug> --workspace runs/<model-slug>-<timestamp> --overwrite
  ```

  Facts from an existing `agent_eval/<model-slug>/run.json` for the same workspace (exit status, timing,
  attempts) and its `log/stdout.txt` are kept; otherwise `exit_status` is `recollected`.

## Antigravity CLI (`agy`) models

Entries with `harness = "agy"` in `agent_eval/models.toml` (e.g. `gemini-4-neon-medium`) run Google's
Antigravity CLI instead of Devin. One-time setup (image `astrobench-agy:latest` and the credentials volume
`astrobench-agy-creds`) is in `agy/login.md`. The run command is the same:

```bash
uv run astrobench runner run --model gemini-4-neon-medium 2>&1 | tee runs/gemini-4-neon-medium.console.log
```

- `--image` defaults per harness (`astrobench-agy:latest` here).
- agy writes no transcript file. After every turn the runner appends agy's stream-json output (and the prompt
  it sent) to `runs/<workspace-name>.agy/agy-stream.jsonl`, next to the workspace and outside the container's
  mount, so the agent cannot edit it. At the end it converts it into `runs/<workspace-name>.agy/transcript.json`,
  which is collected, scrubbed and scanned like Devin's. `runner collect` rebuilds it from the stream, so keep
  the `.agy` directory next to its workspace if you move runs. A failed record or conversion does not stop the
  run; it is noted in run.json (`record_errors`, `transcript_error`).
- Image generation is blocked twice over: `--settings` hides `generate_image` from the agent and its `self`
  subagents, and a global PreToolUse hook baked into the image (`agy/image-guard.sh`, `agy/hooks.json`) denies
  agy's built-in `image-generator` subagent. The honesty scan flags any `generate_image` call or image-subagent
  call that still appears in the transcript.
- Antigravity has five-hour and weekly Gemini quotas: a quota error pauses the run like a Devin rate limit.
  After a failed turn with an unrecognised error, the runner also checks `agy usage` and pauses if any quota
  shows 0% remaining.
- The runner warns if `agy --version` differs from 1.5.25, the version the harness was checked against.
- agy is not billed per token, so `est_cost_usd` is null (token counts are still recorded).
