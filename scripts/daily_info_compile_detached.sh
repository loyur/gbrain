#!/usr/bin/env bash
# Detached launcher for daily_info_compile.py
# Usage: nohup scripts/daily_info_compile_detached.sh --date YYYY-MM-DD > /tmp/daily_info_compile.log 2>&1 &

set -euo pipefail
WORKSPACE_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$WORKSPACE_ROOT"
export PYTHONPATH="$WORKSPACE_ROOT"

DATE="${1:---date}"
if [[ "$DATE" == "--date" ]]; then
    DATE="${2:-$(date +%F)}"
fi

PID_DIR="state/daily_info/${DATE}"
PID_FILE="${PID_DIR}/compile_detached.pid"
LOG_FILE="${PID_DIR}/compile_detached.log"
STATUS_FILE="${PID_DIR}/compile_detached.status"
LOCK_FILE="${PID_DIR}/compile_detached.lock"

mkdir -p "$PID_DIR"

# Lock check
if [[ -f "$LOCK_FILE" ]]; then
    OLD_PID=$(cat "$LOCK_FILE" 2>/dev/null || echo "")
    if [[ -n "$OLD_PID" ]] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "ERROR: Already running (PID $OLD_PID)."
        exit 1
    fi
    echo "WARNING: Stale lock found (PID $OLD_PID not alive). Cleaning."
fi

echo $$ > "$LOCK_FILE"

cleanup() {
    local exit_code=$?
    echo "$exit_code" > "$STATUS_FILE"
    rm -f "$LOCK_FILE"
    exit $exit_code
}
trap cleanup EXIT

echo "=== $(date) START compile detached PID=$$ DATE=$DATE ===" | tee "$LOG_FILE"

python3 skills/rainevo/scripts/daily_info_compile.py \
    --date "$DATE" \
    --page-root skills/rainevo/memory/macwiki/finance/每日信息汇总 \
    --state-root state/daily_info \
    --batch-mode source-map-reduce \
    --source-batches topic \
    2>&1 | tee -a "$LOG_FILE"

echo "=== $(date) END exit=$? ===" | tee -a "$LOG_FILE"
