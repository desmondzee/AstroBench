# AstroBench agent container: stock Devin CLI + Python/uv, non-root, empty /workspace.
FROM debian:bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git python3 python3-venv procps unzip less \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash agent \
 && mkdir -p /workspace && chown agent:agent /workspace

USER agent
ENV HOME=/home/agent \
    PATH=/home/agent/.local/bin:/home/agent/.devin/bin:$PATH

# The Devin installer ends by running `devin setup` (interactive login), which fails in a
# non-interactive build; the install itself has succeeded by then, so verify the binary instead.
# Login happens later, once, into a Docker volume (see login.md).
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
 && curl -fsSL https://cli.devin.ai/install.sh -o /tmp/devin-install.sh \
 && (bash /tmp/devin-install.sh </dev/null || true) && rm -f /tmp/devin-install.sh \
 && devin --version

COPY --chmod=755 entrypoint.sh /usr/local/bin/astrobench-entrypoint

WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/astrobench-entrypoint"]
CMD ["sleep", "infinity"]
