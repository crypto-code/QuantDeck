#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
PYTHON="$BACKEND/.venv/bin/python"

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing backend virtualenv at $BACKEND/.venv" >&2
  echo "Create it with: python3.12 -m venv backend/.venv && backend/.venv/bin/pip install -e backend" >&2
  exit 1
fi

if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "Installing frontend dependencies..."
  (cd "$FRONTEND" && npm install)
fi

export PYTORCH_ENABLE_MPS_FALLBACK=1
export KMP_DUPLICATE_LIB_OK=TRUE
export OMP_NUM_THREADS=1

ML_PID=""
API_PID=""

cleanup() {
  trap - INT TERM EXIT
  [[ -n "$API_PID" ]] && kill "$API_PID" 2>/dev/null || true
  [[ -n "$ML_PID" ]] && kill "$ML_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "Starting ML worker on :8010"
(cd "$BACKEND" && "$PYTHON" -u -m app.ml.worker) &
ML_PID=$!

echo "Starting API on :8011"
(cd "$BACKEND" && "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port 8011 --reload) &
API_PID=$!

echo "Starting web UI on :5173"
cd "$FRONTEND"
npm run dev -- --host 127.0.0.1 --port 5173
