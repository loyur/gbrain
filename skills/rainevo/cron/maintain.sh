#!/bin/bash
# rainevo_maintain.sh — lightweight maintenance: auto_confirm + retry_pending
# Runs every 4h via cron.  Skips entirely on Sunday (rainevo-sunday handles weekly work).
# Non-Sunday: only lightweight fusion-write ops (auto_confirm + retry_pending).
#
# Light vs Heavy boundary:
#   LIGHT (this script, every 4h, non-Sunday):
#     - auto_confirm: validate pending fusion entries
#     - retry_pending: retry failed fusion writes
#   HEAVY (rainevo-sunday, Sun 22:15 + rainevo-forget-prune + dream-fallback):
#     - cognitive profile + promote
#     - harness evolution
#     - forget/prune consolidation
#     - dream cycle (sync + embed + extract + backlinks + orphans)
#     - index rebuilds

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$WORKSPACE/logs"
LOG_FILE="$LOG_DIR/rainevo_maintain.log"
LOCK_ROOT="$WORKSPACE/.locks"
LOCK_PATH="$LOCK_ROOT/rainevo_maintain.lock"
STAMP_FILE="$LOCK_ROOT/rainevo_maintain.last_success"
RAINEVO_MAINTAIN_MIN_INTERVAL_SECONDS="${RAINEVO_MAINTAIN_MIN_INTERVAL_SECONDS:-300}"

mkdir -p "$LOG_DIR"
mkdir -p "$LOCK_ROOT"

# Log rotation: keep 7 days or 50MB
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -size +50M -delete 2>/dev/null || true
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -mtime +7 -delete 2>/dev/null || true

# ── Sunday guard: let rainevo-sunday handle all maintenance ──
day_of_week="$(date +%u)"  # 1=Mon .. 7=Sun
if [ "$day_of_week" -eq 7 ]; then
    echo "[$(date -Iseconds)] rainevo_maintain: skipping (Sunday — rainevo-sunday handles weekly maintenance)" | tee -a "$LOG_FILE"
    exit 0
fi

if [ -e "$LOCK_PATH" ] && [ ! -d "$LOCK_PATH" ]; then
    rm -f "$LOCK_PATH"
fi

if ! mkdir "$LOCK_PATH" 2>/dev/null; then
    echo "[$(date -Iseconds)] rainevo_maintain: skipped, another run is active" | tee -a "$LOG_FILE"
    exit 0
fi
trap 'rmdir "$LOCK_PATH" 2>/dev/null || true' EXIT

now_epoch="$(date +%s)"
if [ -f "$STAMP_FILE" ]; then
    last_epoch="$(cat "$STAMP_FILE" 2>/dev/null || true)"
    if [[ "$last_epoch" =~ ^[0-9]+$ ]] && (( now_epoch - last_epoch < RAINEVO_MAINTAIN_MIN_INTERVAL_SECONDS )); then
        echo "[$(date -Iseconds)] rainevo_maintain: skipped, last successful run was $((now_epoch - last_epoch))s ago" | tee -a "$LOG_FILE"
        exit 0
    fi
fi

echo "[$(date -Iseconds)] rainevo_maintain: starting (lightweight — non-Sunday)" | tee -a "$LOG_FILE"
status=0

# ── LIGHT maintenance only ──

# Step 1: auto_confirm (validates pending fusion entries)
echo "[$(date -Iseconds)] auto_confirm..." | tee -a "$LOG_FILE"
python3 "$WORKSPACE/skills/rainevo/scripts/memory_consolidation/fusion_write.py" auto_confirm 2>&1 | tee -a "$LOG_FILE" || {
    echo "[$(date -Iseconds)] auto_confirm: FAILED" | tee -a "$LOG_FILE"
    status=1
}

# Step 2: retry_pending (retries failed writes)
echo "[$(date -Iseconds)] retry_pending..." | tee -a "$LOG_FILE"
python3 "$WORKSPACE/skills/rainevo/scripts/memory_consolidation/fusion_write.py" retry_pending 2>&1 | tee -a "$LOG_FILE" || {
    echo "[$(date -Iseconds)] retry_pending: FAILED" | tee -a "$LOG_FILE"
    status=1
}

if [ "$status" -eq 0 ]; then
    date +%s > "$STAMP_FILE"
fi

echo "[$(date -Iseconds)] rainevo_maintain: done status=$status" | tee -a "$LOG_FILE"
exit "$status"
