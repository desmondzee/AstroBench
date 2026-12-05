#!/usr/bin/env bash
# Overlay the agy credentials from the read-only auth volume onto $HOME, then run the command.
# Everything under the volume is copied to the same relative path under $HOME (files 600, dirs 700);
# symlinks and other special files are ignored.
set -euo pipefail
src="${AGY_AUTH_DIR:-/home/agent/.agy-auth}"
dst="${HOME:-/home/agent}"
if [ -d "$src" ]; then
  while IFS= read -r -d '' d; do
    install -d -m 700 "$dst/${d#./}"
  done < <(cd "$src" && find . -mindepth 1 -type d -print0)
  while IFS= read -r -d '' f; do
    install -m 600 "$src/${f#./}" "$dst/${f#./}"
  done < <(cd "$src" && find . -type f -print0)
fi
exec "$@"
