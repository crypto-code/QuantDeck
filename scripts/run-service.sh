#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
PYTHON="$BACKEND/.venv/bin/python"
LOG_DIR="$ROOT/logs"
API_PORT="${ALPHASCOPE_API_PORT:-8011}"
WORKER_PORT="${ALPHASCOPE_WORKER_PORT:-8010}"
export ALPHASCOPE_API_PORT="$API_PORT" ALPHASCOPE_WORKER_PORT="$WORKER_PORT"

mkdir -p "$LOG_DIR"

if [[ ! -x "$PYTHON" ]]; then
  echo "Missing backend virtualenv at $BACKEND/.venv" >&2
  exit 1
fi

if [[ ! -f "$FRONTEND/dist/index.html" ]]; then
  echo "Frontend build missing. Run: ./scripts/service.sh build" >&2
  exit 1
fi

for port in "$WORKER_PORT" "$API_PORT"; do
  for _ in $(seq 1 10); do
    if ! lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  if lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Port $port is already in use; refusing to start." >&2
    exit 1
  fi
done

export PYTORCH_ENABLE_MPS_FALLBACK=1
export KMP_DUPLICATE_LIB_OK=TRUE
export OMP_NUM_THREADS=1

ML_PID=""
API_PID=""
cleanup() {
  trap - INT TERM EXIT
  [[ -n "$API_PID" ]] && kill "$API_PID" 2>/dev/null || true
  [[ -n "$ML_PID" ]] && kill "$ML_PID" 2>/dev/null || true
  [[ -n "$API_PID" ]] && wait "$API_PID" 2>/dev/null || true
  [[ -n "$ML_PID" ]] && wait "$ML_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "$(date '+%Y-%m-%d %H:%M:%S') starting ML worker" >> "$LOG_DIR/worker.log"
(
  cd "$BACKEND"
  exec "$PYTHON" -u -m app.cli worker
) >> "$LOG_DIR/worker.log" 2>&1 &
ML_PID=$!

echo "$(date '+%Y-%m-%d %H:%M:%S') starting API" >> "$LOG_DIR/api.log"
(
  cd "$BACKEND"
  exec "$PYTHON" -u -m app.cli api
) >> "$LOG_DIR/api.log" 2>&1 &
API_PID=$!

while kill -0 "$API_PID" 2>/dev/null && kill -0 "$ML_PID" 2>/dev/null; do
  sleep 5
done

echo "$(date '+%Y-%m-%d %H:%M:%S') a service process exited" >> "$LOG_DIR/service.log"
exit 1
