#!/bin/bash
# rainevo_sunday.sh — merged Sunday workflow: cognitive profile + promote + harness evolution
# Replaces rainevo-sunday-workflow + harness-evolution-weekly (both at Sun 22:00).
#
# Cron: 0 22 * * 0 @ Asia/Shanghai

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes/workspace}"
LOG_DIR="$WORKSPACE/logs"
mkdir -p "$LOG_DIR"

LOG_FILE="$LOG_DIR/rainevo_sunday.log"

# Log rotation: keep 7 days or 50MB
find "$LOG_DIR" -name "rainevo_sunday.log" -type f -size +50M -delete 2>/dev/null || true
find "$LOG_DIR" -name "rainevo_sunday.log" -type f -mtime +7 -delete 2>/dev/null || true
echo "[$(date -Iseconds)] rainevo_sunday: starting" >> "$LOG_FILE"

# Step 1: Sunday workflow (cognitive profile + promote weekly)
echo "[$(date -Iseconds)] Step 1/2: sunday workflow..." >> "$LOG_FILE"
python3 "$WORKSPACE/skills/rainevo/scripts/sunday_workflow.py" >> "$LOG_FILE" 2>&1 || {
    echo "[$(date -Iseconds)] sunday workflow: FAILED" >> "$LOG_FILE"
}

# Step 2: Harness evolution
echo "[$(date -Iseconds)] Step 2/2: harness evolution..." >> "$LOG_FILE"
python3 "$WORKSPACE/skills/rainevo/scripts/memory_consolidation/procedure_evolution.py" --detect-patterns --json >> "$LOG_FILE" 2>&1 || {
    echo "[$(date -Iseconds)] harness evolution: FAILED" >> "$LOG_FILE"
}

echo "[$(date -Iseconds)] rainevo_sunday: done" >> "$LOG_FILE"

