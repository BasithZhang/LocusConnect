#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ is required"'
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
mkdir -p .runtime/pip-cache
PIP_CACHE_DIR="$PWD/.runtime/pip-cache" PIP_DISABLE_PIP_VERSION_CHECK=1 \
  .venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
