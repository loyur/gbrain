#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
ENGINE_DIR="$WORKSPACE_ROOT/skills/rainevo/gbrain"
BIN="$ENGINE_DIR/bin/gbrain"

cd "$ENGINE_DIR"

# Bun's compiled single-file binary does not currently carry all bundled
# schema-pack assets, so Hermes runs the source CLI by default. Operators can
# opt into the compiled binary only after verifying schema-pack resolution.
if [[ "${GBRAIN_USE_COMPILED:-0}" == "1" && -x "$BIN" ]]; then
  exec "$BIN" "$@"
fi

if ! command -v bun >/dev/null 2>&1; then
  echo "bun is required to run gbrain from source: $ENGINE_DIR" >&2
  exit 127
fi

if [[ ! -d node_modules ]]; then
  bun install --frozen-lockfile --ignore-scripts
fi

exec bun run src/cli.ts "$@"
