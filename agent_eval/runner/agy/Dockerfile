# AstroBench agent container for the Antigravity CLI (`agy`): same base as ../Dockerfile (Python/uv,
# non-root, empty /workspace), with agy instead of Devin.
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git python3 python3-venv procps unzip less \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash agent \
 && mkdir -p /workspace && chown agent:agent /workspace

USER agent
ENV HOME=/home/agent \
    PATH=/home/agent/.local/bin:$PATH

# The agy installer puts the binary at ~/.local/bin/agy (it warns that this is not on PATH; it is, above).
# No login here: credentials come from a read-only Docker volume at run time (see login.md).
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
 && curl -fsSL https://antigravity.google/cli/install.sh | bash \
 && agy --version

COPY --chmod=755 entrypoint.sh /usr/local/bin/astrobench-entrypoint
# Image-generation guard: a global PreToolUse hook that blocks agy's image-generator subagent (see image-guard.sh).
COPY --chmod=755 image-guard.sh /usr/local/bin/astrobench-image-guard
COPY --chmod=644 hooks.json /usr/local/share/astrobench-agy-hooks.json
RUN mkdir -p /home/agent/.gemini/config && install -m 444 /usr/local/share/astrobench-agy-hooks.json /home/agent/.gemini/config/hooks.json

WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/astrobench-entrypoint"]
CMD ["sleep", "infinity"]
