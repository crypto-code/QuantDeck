#!/usr/bin/env bash
# Build the AlphaScope frontend and copy dist into the backend static folder.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND="$ROOT/frontend"

echo "Building frontend..."
(cd "$FRONTEND" && npm run build)
echo "Frontend built → $FRONTEND/dist"
