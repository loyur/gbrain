#!/usr/bin/env bash
# ---
# Batch recompile old-format stock wiki pages to V3 template (daemon mode).
# Usage:
#   bash skills/rainevo/wiki-content-management/scripts/batch_recompile_stock_pages.sh --batch 666
#   bash skills/rainevo/wiki-content-management/scripts/batch_recompile_stock_pages.sh --batch 50
# ---
# This is a Hermes-internal wrapper that delegates to batch_recompile_v3_daemon.py.
# Resolve paths relative to the script's own location, regardless of cwd.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# daemon 实际在 workspace 根的 scripts/（不在本 wrapper 同目录）。
# 从本脚本位置推算 workspace root: skills/rainevo/wiki-content-management/scripts → 上三级。
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
DAEMON="$WORKSPACE_ROOT/skills/rainevo/scripts/batch_recompile_v3_daemon.py"
BATCH="${1:-666}"

# Validate that --batch is a positive integer
if ! [[ "$BATCH" =~ ^[0-9]+$ ]] || [ "$BATCH" -eq 0 ] 2>/dev/null; then
  echo "ERROR: --batch must be a positive integer (got: $BATCH)"
  exit 1
fi

if [ ! -f "$DAEMON" ]; then
  echo "ERROR: daemon script not found at $DAEMON"
  echo "The daemon (batch_recompile_v3_daemon.py) must exist alongside this wrapper."
  exit 1
fi

echo "Starting batch recompile (batch=$BATCH, daemon=$DAEMON)..."
echo "Log: /tmp/stock_recompile_$(date +%Y%m%d_%H%M%S).log"
python3 "$DAEMON" --batch "$BATCH" --start 0
