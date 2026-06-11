#!/usr/bin/env bash
set -euo pipefail

HERMES_BIN="${HERMES_BIN:-/Users/loyuruan/.local/bin/hermes}"
JOBS_FILE="${JOBS_FILE:-$HOME/.hermes/cron/jobs.json}"
JOBS_STATE_FILE="${JOBS_STATE_FILE:-$HOME/.hermes/cron/jobs-state.json}"
MAX_AGE_MINUTES="${MAX_AGE_MINUTES:-12}"
MAX_FIX_PER_RUN="${MAX_FIX_PER_RUN:-8}"

stamp() {
  date +"%Y-%m-%dT%H:%M:%S%z"
}

log() {
  printf '%s [cron-stale-guard] %s\n' "$(stamp)" "$*"
}

# Robust Hermes binary resolution (multi-fallback):
# 1. If HERMES_BIN is a bare name, try to resolve via command -v first
# 2. Try primary pnpm wrapper
# 3. Try secondary .local/bin wrapper (uses absolute node path, more resilient)
# 4. Final check: verify the resolved path is executable
_PRIMARY_HERMES_BIN="/Users/loyuruan/.local/bin/hermes"
_SECONDARY_HERMES_BIN="/Users/loyuruan/Library/pnpm/hermes"

if [[ "$HERMES_BIN" != /* ]]; then
  _resolved="$(command -v "$HERMES_BIN" 2>/dev/null || true)"
  if [[ -n "$_resolved" && -x "$_resolved" ]]; then
    HERMES_BIN="$_resolved"
  elif [[ -x "$_PRIMARY_HERMES_BIN" ]]; then
    HERMES_BIN="$_PRIMARY_HERMES_BIN"
  elif [[ -x "$_SECONDARY_HERMES_BIN" ]]; then
    HERMES_BIN="$_SECONDARY_HERMES_BIN"
  fi
elif [[ ! -x "$HERMES_BIN" ]]; then
  if [[ -x "$_PRIMARY_HERMES_BIN" ]]; then
    HERMES_BIN="$_PRIMARY_HERMES_BIN"
  elif [[ -x "$_SECONDARY_HERMES_BIN" ]]; then
    HERMES_BIN="$_SECONDARY_HERMES_BIN"
  fi
fi

if [[ -z "$HERMES_BIN" ]] || [[ ! -x "$HERMES_BIN" ]]; then
  log "skip: hermes not found (tried=${HERMES_BIN:-unset}, primary=$_PRIMARY_HERMES_BIN, secondary=$_SECONDARY_HERMES_BIN, PATH=$PATH)"
  exit 0
fi

if ! command -v jq >/dev/null 2>&1; then
  log "skip: jq not found"
  exit 0
fi

if [[ ! -f "$JOBS_FILE" ]]; then
  log "skip: jobs file missing ($JOBS_FILE)"
  exit 0
fi

now_ms=$(( $(date +%s) * 1000 ))
min_age_ms=$(( MAX_AGE_MINUTES * 60 * 1000 ))

if [[ -f "$JOBS_STATE_FILE" ]]; then
  stale_ids="$(jq -nr \
    --argjson now "$now_ms" \
    --argjson age "$min_age_ms" \
    --slurpfile jobs "$JOBS_FILE" \
    --slurpfile state "$JOBS_STATE_FILE" '
      $jobs[0].jobs[]
      | select(.enabled == true)
      | .id as $id
      | (($state[0].jobs[$id].state.runningAtMs) // (.state.runningAtMs // 0)) as $runningAtMs
      | select($runningAtMs > 0)
      | select(($now - $runningAtMs) >= $age)
      | $id
    ' | sort -u)"
else
  stale_ids="$(jq -r --argjson now "$now_ms" --argjson age "$min_age_ms" '
    .jobs[]
    | select(.enabled == true)
    | select((.state.runningAtMs // 0) > 0)
    | select(($now - (.state.runningAtMs // 0)) >= $age)
    | .id
  ' "$JOBS_FILE" | sort -u)"
fi

if [[ -z "$stale_ids" ]]; then
  log "ok: no stale running markers"
  exit 0
fi

# Only query task registry when we actually have stale markers to process.
active_ids="$($HERMES_BIN tasks list --json --runtime cron --status running 2>/dev/null | jq -r '.tasks[]?.sourceId' | sort -u || true)"

fixed=0
while IFS= read -r id; do
  [[ -n "$id" ]] || continue

  if grep -Fxq "$id" <<< "$active_ids"; then
    log "skip(active): $id"
    continue
  fi

  if (( fixed >= MAX_FIX_PER_RUN )); then
    log "limit reached (${MAX_FIX_PER_RUN}), remaining markers deferred"
    break
  fi

  if "$HERMES_BIN" cron edit "$id" --disable >/dev/null 2>&1 && "$HERMES_BIN" cron edit "$id" --enable >/dev/null 2>&1; then
    fixed=$((fixed + 1))
    log "fixed: $id"
  else
    log "failed: $id"
  fi
done <<< "$stale_ids"

log "done: fixed=${fixed}"
