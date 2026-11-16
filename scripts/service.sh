#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.alphascope.local"
DOMAIN="gui/$(id -u)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$ROOT/logs"
RUNNER="$ROOT/scripts/run-service.sh"
API_PORT="${ALPHASCOPE_API_PORT:-8011}"
WORKER_PORT="${ALPHASCOPE_WORKER_PORT:-8010}"
UI_URL="http://127.0.0.1:$API_PORT"

usage() {
  cat <<EOF
Usage: ./scripts/service.sh <command>

Commands:
  install    Build the frontend, install the LaunchAgent and start AlphaScope
  start      Start the installed service
  stop       Stop the service (plist stays installed)
  restart    Restart the service
  status     Show launchd state, health and ports
  logs       Follow API, worker and service logs
  build      Build the frontend for the service
  uninstall  Stop the service and remove the LaunchAgent
EOF
}

build_frontend() {
  echo "Building frontend..."
  (cd "$ROOT/frontend" && npm run build)
}

write_plist() {
  mkdir -p "$(dirname "$PLIST")"
  python3 - "$PLIST" "$ROOT" "$RUNNER" "$LOG_DIR" <<'PY'
import plistlib
import sys

path, root, runner, log_dir = sys.argv[1:5]
payload = {
    "Label": "com.alphascope.local",
    "ProgramArguments": ["/bin/bash", runner],
    "WorkingDirectory": root,
    "RunAtLoad": True,
    "KeepAlive": True,
    "ThrottleInterval": 10,
    "ProcessType": "Background",
    "EnvironmentVariables": {
        "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTORCH_ENABLE_MPS_FALLBACK": "1",
        "KMP_DUPLICATE_LIB_OK": "TRUE",
        "OMP_NUM_THREADS": "1",
    },
    "StandardOutPath": f"{log_dir}/launchd.log",
    "StandardErrorPath": f"{log_dir}/launchd.err.log",
}
with open(path, "wb") as handle:
    plistlib.dump(payload, handle, fmt=plistlib.FMT_XML)
PY
}

is_loaded() {
  launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1
}

wait_ready() {
  for _ in $(seq 1 90); do
    if curl -fsS --max-time 1 "$UI_URL/api/health" >/dev/null 2>&1 \
      && curl -fsS --max-time 1 "http://127.0.0.1:$WORKER_PORT/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "Timed out waiting for API and ML worker." >&2
  return 1
}

install_service() {
  build_frontend
  mkdir -p "$LOG_DIR"
  write_plist
  launchctl bootout "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
  bootstrap_job
  launchctl enable "$DOMAIN/$LABEL"
  launchctl kickstart -k "$DOMAIN/$LABEL"
  wait_ready || true
  status_service
}

bootstrap_job() {
  for _ in $(seq 1 6); do
    if launchctl bootstrap "$DOMAIN" "$PLIST" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  launchctl bootstrap "$DOMAIN" "$PLIST"
}

reload_job() {
  launchctl bootout "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
  for _ in $(seq 1 40); do
    if ! lsof -ti tcp:$WORKER_PORT -sTCP:LISTEN >/dev/null 2>&1 \
      && ! lsof -ti tcp:$API_PORT -sTCP:LISTEN >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done
  sleep 1
  bootstrap_job
  launchctl enable "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
}

start_service() {
  if [[ ! -f "$PLIST" ]]; then
    echo "LaunchAgent not installed. Run: ./scripts/service.sh install" >&2
    exit 1
  fi
  reload_job
  wait_ready || true
  status_service
}

stop_service() {
  if is_loaded; then
    launchctl bootout "$DOMAIN/$LABEL"
    for _ in $(seq 1 40); do
      if ! lsof -ti tcp:$WORKER_PORT -sTCP:LISTEN >/dev/null 2>&1 \
        && ! lsof -ti tcp:$API_PORT -sTCP:LISTEN >/dev/null 2>&1; then
        break
      fi
      sleep 0.5
    done
    if lsof -ti tcp:$WORKER_PORT -sTCP:LISTEN >/dev/null 2>&1 \
      || lsof -ti tcp:$API_PORT -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Stop requested, but a port is still closing." >&2
    else
      echo "AlphaScope stopped."
    fi
  else
    echo "AlphaScope is not loaded."
  fi
}

restart_service() {
  if [[ ! -f "$PLIST" ]]; then
    echo "LaunchAgent not installed. Run: ./scripts/service.sh install" >&2
    exit 1
  fi
  echo "Restarting AlphaScope..."
  reload_job
  wait_ready || true
  status_service
}

status_service() {
  if is_loaded; then
    echo "LaunchAgent: loaded ($LABEL)"
  else
    echo "LaunchAgent: not loaded"
  fi
  if curl -fsS --max-time 3 "$UI_URL/api/health" >/dev/null 2>&1; then
    echo "API: healthy at $UI_URL"
  else
    echo "API: not responding at $UI_URL"
  fi
  if curl -fsS --max-time 3 "http://127.0.0.1:$WORKER_PORT/health" >/dev/null 2>&1; then
    echo "ML worker: healthy at http://127.0.0.1:$WORKER_PORT"
  else
    echo "ML worker: not responding at http://127.0.0.1:$WORKER_PORT"
  fi
  for port in "$WORKER_PORT" "$API_PORT"; do
    if lsof -ti "tcp:$port" -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Port $port: listening"
    else
      echo "Port $port: free"
    fi
  done
  echo "Open: $UI_URL"
}

logs_service() {
  touch "$LOG_DIR/api.log" "$LOG_DIR/worker.log" "$LOG_DIR/service.log"
  tail -n 60 -f "$LOG_DIR/api.log" "$LOG_DIR/worker.log" "$LOG_DIR/service.log"
}

uninstall_service() {
  stop_service || true
  rm -f "$PLIST"
  echo "LaunchAgent removed."
}

command="${1:-}"
case "$command" in
  install) install_service ;;
  start) start_service ;;
  stop) stop_service ;;
  restart) restart_service ;;
  status) status_service ;;
  logs) logs_service ;;
  build) build_frontend ;;
  uninstall) uninstall_service ;;
  *) usage; exit 1 ;;
esac
