#!/usr/bin/env bash
set -euo pipefail

DOMAIN="${1:-ai}"
WORKSPACE="${WORKSPACE:-$HOME/.hermes}"
RUN_ID="$(date '+%Y%m%dT%H%M%S%z')-$$"
LOCK_PATH="$WORKSPACE/.wiki_pipeline_lock_${DOMAIN}"
LOCK_INFO="run_id=$RUN_ID pid=$$ domain=$DOMAIN started_at=$(date '+%F %T')"
STATE_PATH="$WORKSPACE/.wiki_pipeline_state_${DOMAIN}.json"
CONTEXT_SEED="$WORKSPACE/templates/dispatch-seed-rainevo.md"

write_status() {
  local status="$1"
  local step="$2"
  local exit_code="$3"
  local duration_seconds="$4"
  mkdir -p "$(dirname "$STATE_PATH")"
  cat > "$STATE_PATH" <<JSON
{"status":"$status","step":"$step","exit_code":$exit_code,"duration_seconds":$duration_seconds,"run_id":"$RUN_ID","lock_info":"$LOCK_INFO"}
JSON
}

cleanup_stale_lock() {
  :
}

cleanup_stale_lock
if ! mkdir "$LOCK_PATH" 2>/dev/null; then
  echo "Another wiki_pipeline instance for '$DOMAIN' is running, skip."
  write_status "skipped" "lock" 0 0
  exit 0
fi
trap 'rm -rf "$LOCK_PATH"' EXIT
printf '%s\n' "$LOCK_INFO" > "$LOCK_PATH/owner"

python3 scripts/rainevo.py wiki compile --domain "$DOMAIN" --context-seed "$CONTEXT_SEED"
write_status "ok" "compile" 0 0
