# One-time Devin login (per Docker host)

Credentials live in the Docker volume `astrobench-devin-creds`. Every run mounts it read-only. The key
is static, so you only need to redo this if you revoke it or move to a new host.

```bash
cd ~/AstroBench
docker build --label project=astrobench -t astrobench-devin:latest agent_eval/runner

# 1. log in inside a throwaway container (prints a URL; open it, sign in, paste the code back)
docker run -it --name ab-login --label project=astrobench --entrypoint bash astrobench-devin:latest \
  -c 'devin auth login --force-manual-token-flow && devin auth status && sleep infinity'
#    (in another shell, once "Logged in" shows:)

# 2. copy the credentials into the volume
docker volume create --label project=astrobench astrobench-devin-creds
docker cp ab-login:/home/agent/.local/share/devin/credentials.toml - | \
  docker run --rm -i --user root -v astrobench-devin-creds:/dst --entrypoint bash astrobench-devin:latest \
  -c 'cd /dst && tar -xf - && chown 1000:1000 credentials.toml && chmod 600 credentials.toml'
docker rm -f ab-login

# 3. check
docker run --rm -v astrobench-devin-creds:/home/agent/.devin-auth:ro astrobench-devin:latest devin auth status
```

To run a model, see `RUNNING.md` (run long jobs inside tmux on this host).

Cleanup when the project is done: `docker volume rm astrobench-devin-creds && docker rmi astrobench-devin:latest`.

Models with `harness = "agy"` (Antigravity CLI) use a separate image and volume: see `agy/login.md`.
