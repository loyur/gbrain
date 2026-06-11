#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
ENGINE_DIR="$WORKSPACE_ROOT/skills/rainevo/gbrain"
BIN="$ENGINE_DIR/bin/gbrain"

if [[ ! -x "$BIN" ]]; then
  if ! command -v bun >/dev/null 2>&1; then
    echo "gbrain binary is missing and bun is not available to build it: $BIN" >&2
    exit 127
  fi

  mkdir -p "$ENGINE_DIR/bin"
  cd "$ENGINE_DIR"
  if [[ ! -d node_modules ]]; then
    bun install --frozen-lockfile --ignore-scripts
  fi
  bun build --compile --outfile "$BIN" src/cli.ts
fi

exec "$BIN" "$@"
