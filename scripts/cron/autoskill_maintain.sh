#!/bin/bash
set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$WORKSPACE/logs/autoskill"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$LOG_DIR"

python3 "$WORKSPACE/scripts/autoskill_cli.py" --json maintain --domain rainevo \
  > "$LOG_DIR/autoskill_maintain_rainevo_${TIMESTAMP}.json"
python3 "$WORKSPACE/scripts/autoskill_cli.py" --json maintain --domain supremeformless \
  > "$LOG_DIR/autoskill_maintain_supremeformless_${TIMESTAMP}.json"

echo "autoskill maintain reports written to $LOG_DIR"
