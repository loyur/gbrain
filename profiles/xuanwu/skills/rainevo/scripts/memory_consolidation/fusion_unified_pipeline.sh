#!/bin/bash
# fusion_unified_pipeline.sh — Fusion memory unified daily pipeline
#
# Schedule: 每日 23:55 (Asia/Shanghai)
#
# Step 1 (always):     memory_l1_search.py --reindex
# Step 2 (weekday):    positions_to_datapoint.py --from-db
# Step 3 (Monday):     fusion_write.py review
#
# Usage:
#   bash skills/rainevo/scripts/memory_consolidation/fusion_unified_pipeline.sh [--dry-run]

set -euo pipefail

WORKSPACE_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOG_DIR="${WORKSPACE_ROOT}/logs"
mkdir -p "$LOG_DIR"

LOG_FILE="${LOG_DIR}/fusion_unified_$(date +%Y%m%d_%H%M%S).log"

# Redirect all output to log file AND stdout
exec > >(tee -a "$LOG_FILE") 2>&1

echo "========================================"
echo "Fusion Unified Pipeline  $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "========================================"

DRY_RUN=false
if [[ "${1:-}" == "--dry-run" ]]; then
    DRY_RUN=true
    echo "[DRY RUN] No commands will be executed."
fi

WORKSPACE_VENV="${WORKSPACE_ROOT}/.venv/bin/python"
COGNEE_VENV="${WORKSPACE_ROOT}/skills/SupremeFormless/venv/bin/python"
SCRIPTS_DIR="${WORKSPACE_ROOT}/skills/rainevo/scripts/memory_consolidation"

STEP_ERRORS=0

# ── Step 1: memory_l1_search.py --reindex (always) ──
echo ""
echo ">>> [Step 1/3] memory_l1_search.py --reindex  (always)"

if $DRY_RUN; then
    echo "[DRY RUN] Would run: $WORKSPACE_VENV $SCRIPTS_DIR/memory_l1_search.py --reindex"
else
    if "$WORKSPACE_VENV" "$SCRIPTS_DIR/memory_l1_search.py" --reindex; then
        echo "    ✅ Step 1 completed successfully."
    else
        echo "    ❌ Step 1 FAILED (exit code: $?)"
        STEP_ERRORS=$((STEP_ERRORS + 1))
    fi
fi

# ── Step 2: positions_to_datapoint.py --from-db (weekday only) ──
DOW=$(date +%u)  # 1=Mon ... 7=Sun
echo ""
echo ">>> [Step 2/3] positions_to_datapoint.py --from-db  (weekday only, today=$DOW)"

if [[ "$DOW" -le 5 ]]; then
    if $DRY_RUN; then
        echo "[DRY RUN] Would run: $COGNEE_VENV $SCRIPTS_DIR/positions_to_datapoint.py --from-db"
    else
        if "$COGNEE_VENV" "$SCRIPTS_DIR/positions_to_datapoint.py" --from-db; then
            echo "    ✅ Step 2 completed successfully."
        else
            echo "    ❌ Step 2 FAILED (exit code: $?)"
            STEP_ERRORS=$((STEP_ERRORS + 1))
        fi
    fi
else
    echo "    ⏭️  Skipped (weekend)."
fi

# ── Step 3: fusion_write.py review (Monday only) ──
echo ""
echo ">>> [Step 3/3] fusion_write.py review  (Monday only, today=$DOW)"

if [[ "$DOW" -eq 1 ]]; then
    if $DRY_RUN; then
        echo "[DRY RUN] Would run: $WORKSPACE_VENV $SCRIPTS_DIR/fusion_write.py review"
    else
        if "$WORKSPACE_VENV" "$SCRIPTS_DIR/fusion_write.py" review; then
            echo "    ✅ Step 3 completed successfully."
        else
            echo "    ❌ Step 3 FAILED (exit code: $?)"
            STEP_ERRORS=$((STEP_ERRORS + 1))
        fi
    fi
else
    echo "    ⏭️  Skipped (not Monday)."
fi

# ── Summary ──
echo ""
echo "========================================"
echo "Pipeline finished at $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "Errors: $STEP_ERRORS"
echo "Log: $LOG_FILE"
echo "========================================"

if [[ "$STEP_ERRORS" -gt 0 ]]; then
    exit 1
fi
exit 0
