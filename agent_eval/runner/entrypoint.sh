#!/usr/bin/env bash
# Copy the Devin credentials from the read-only auth volume into place, then run the command.
set -euo pipefail
if [ -f /home/agent/.devin-auth/credentials.toml ]; then
  mkdir -p /home/agent/.local/share/devin
  install -m 600 /home/agent/.devin-auth/credentials.toml /home/agent/.local/share/devin/credentials.toml
fi
exec "$@"
