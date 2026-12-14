#!/usr/bin/env bash
# Build the unsigned desktop app: SPA -> PyInstaller backend -> Electron package.
# Usage: scripts/build-desktop.sh [mac|win]   (default: current platform)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-$( [[ "$(uname)" == "Darwin" ]] && echo mac || echo win )}"

echo "==> frontend"
(cd "$ROOT/frontend" && npm ci && npm run build)

echo "==> backend (PyInstaller)"
PY="$ROOT/backend/.venv/bin/python"
"$PY" -m pip show pyinstaller >/dev/null 2>&1 || "$PY" -m pip install "pyinstaller>=6.10"
(cd "$ROOT" && "$PY" -m PyInstaller desktop/pyinstaller/alphascope.spec \
  --distpath build/pyinstaller --workpath build/pyinstaller-work --noconfirm)

echo "==> electron ($TARGET)"
(cd "$ROOT/desktop" && npm install && npm run "dist:$TARGET")
echo "Done -> desktop/release/"
