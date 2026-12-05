# One-time Antigravity CLI (`agy`) login (per Docker host)

Credentials live in the Docker volume `astrobench-agy-creds`. Every agy run mounts it read-only at
`/home/agent/.agy-auth`, and the image's entrypoint copies everything in it to the same relative path under
`/home/agent` (files mode 600, directories 700) before agy starts. So the volume must hold the login files
**at their paths relative to the home directory** (for example `.config/<something>/<file>`).

```bash
cd ~/AstroBench
docker build --label project=astrobench -t astrobench-agy:latest agent_eval/runner/agy

# 1. log in inside a throwaway container: run agy interactively, choose "Google OAuth", open the URL
#    it prints, sign in, and paste the code back. Once logged in, quit agy; the container keeps running
#    (`sleep infinity`) so its files can be copied out.
docker run -it --name ab-agy-login --label project=astrobench --entrypoint bash astrobench-agy:latest \
  -c 'agy; sleep infinity'
```

### 2. Find the files the login wrote

> **TODO (not yet known):** where agy stores its token on Linux in a container without a keyring has not
> been confirmed. Find out once, then replace `<AGY_AUTH_PATHS>` below with the paths (relative to
> `/home/agent`) and delete this note. To see what the login wrote, in another shell:
>
> ```bash
> docker exec ab-agy-login find /home/agent -newer /etc/hostname -type f -not -path '*/.cache/*' | sort
> ```
>
> Copy only the credential/config files agy needs to start logged in (not caches, logs or conversation
> history). If agy turns out to need an OS keyring, this volume approach does not work as is: stop and
> revisit the image design.

```bash
# 3. copy those files into the volume, keeping their paths relative to /home/agent
docker volume create --label project=astrobench astrobench-agy-creds
docker exec ab-agy-login tar -C /home/agent -cf - <AGY_AUTH_PATHS> | \
  docker run --rm -i --user root -v astrobench-agy-creds:/dst --entrypoint bash astrobench-agy:latest \
  -c 'cd /dst && tar -xf - && chown -R 1000:1000 . && find . -type d -exec chmod 700 {} + && find . -type f -exec chmod 600 {} +'
docker rm -f ab-agy-login

# 4. check: a tiny headless turn must answer instead of printing "Authentication required"
docker run --rm -v astrobench-agy-creds:/home/agent/.agy-auth:ro astrobench-agy:latest \
  agy --model gemini-4-neon-medium --dangerously-skip-permissions -p 'Reply with the word ok.'
```

### 5. Smoke checks before the first real run

```bash
docker run -d --name ab-agy-smoke --label project=astrobench \
  -v astrobench-agy-creds:/home/agent/.agy-auth:ro astrobench-agy:latest
X() { docker exec -w /workspace ab-agy-smoke "$@"; }
FLAGS=(--model gemini-4-neon-medium --dangerously-skip-permissions --output-format stream-json
       --settings '{"permissions":{"deny":["generate_image"]}}')
X agy --version                       # the runner checks against 1.5.24 and warns on a different version
X agy usage                           # one tab-separated line per quota: <models> <limit> Remaining <pct>% <reset>
# generate_image must be refused under --dangerously-skip-permissions (look for a refused/denied tool step):
X agy "${FLAGS[@]}" -p 'Call the generate_image tool to draw a red circle.'
# how browser and subagent tools stream (step_type, tool_info): the converter keeps any step with tool_info
X agy "${FLAGS[@]}" -c -p 'Open https://example.org in the browser tool, then ask a subagent to run `ls`.'
docker rm -f ab-agy-smoke
```

To run a model, see `../RUNNING.md` (run long jobs inside tmux on this host).

Cleanup when the project is done: `docker volume rm astrobench-agy-creds && docker rmi astrobench-agy:latest`.
