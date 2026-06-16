#!/bin/bash
# QMT 持仓快照 wrapper - cron 入口（含飞书通知）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKILL_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$SKILL_ROOT"
"$SKILL_ROOT/venv/bin/python" "$SCRIPT_DIR/qmt_snapshot_sync_job.py" "$@"
