#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port "${LOCUSCONNECT_PORT:-8000}" --workers 1
