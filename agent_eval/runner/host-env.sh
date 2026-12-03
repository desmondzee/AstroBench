# Source on a shared Docker host to keep uv, its cache and Python inside the repo clone:
#   source agent_eval/runner/host-env.sh
# First time only: curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$PWD/.tools" UV_NO_MODIFY_PATH=1 sh
_repo="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/../.." && pwd)"
export PATH="$_repo/.tools:$PATH"
export UV_CACHE_DIR="$_repo/.uv-cache"
export UV_PYTHON_INSTALL_DIR="$_repo/.tools/python"
export UV_PYTHON_PREFERENCE=only-system
unset _repo
