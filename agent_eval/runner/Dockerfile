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

RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
 && curl -fsSL https://cli.devin.ai/install.sh | bash

WORKDIR /workspace
CMD ["sleep", "infinity"]
