#!/usr/bin/env bash
# Stop the Chrome/CDP resources started for a Xueqiu crawler window.
set -u

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes/workspace}"
SUPREME_DIR="$WORKSPACE/skills/SupremeFormless"
STATE_DIR="$SUPREME_DIR/run/xueqiu_cdp_window"
STATE_FILE="${XUEQIU_CDP_STATE_FILE:-$STATE_DIR/current.env}"
LOG_FILE="${XUEQIU_CDP_WINDOW_LOG:-$WORKSPACE/logs/supremeformless/crawler_runs/xueqiu_cdp_window.log}"
FORCE="${XUEQIU_CDP_STOP_FORCE:-0}"

mkdir -p "$(dirname "$LOG_FILE")"

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*" | tee -a "$LOG_FILE"
}

safe_kill() {
    local pid="$1"
    local label="$2"
    if [[ -z "$pid" ]] || ! kill -0 "$pid" >/dev/null 2>&1; then
        return 0
    fi
    log "stop $label pid=$pid"
    kill "$pid" >/dev/null 2>&1 || true
    sleep 2
    if kill -0 "$pid" >/dev/null 2>&1; then
        log "force stop $label pid=$pid"
        kill -9 "$pid" >/dev/null 2>&1 || true
    fi
}

STARTED_CHROME=0
STARTED_PROXY=0
CHROME_PID=""
PROXY_PID=""
CHROME_PROFILE="${XUEQIU_CHROME_PROFILE:-$WORKSPACE/.chrome-profile-zsxq}"
CHROME_PORT="${XUEQIU_CHROME_PORT:-9223}"
PROXY_PORT="${XUEQIU_CDP_PORT:-3456}"

if [[ -f "$STATE_FILE" ]]; then
    # shellcheck disable=SC1090
    . "$STATE_FILE"
else
    log "state missing: $STATE_FILE"
fi

if [[ "$FORCE" == "1" ]]; then
    log "force mode: stopping all known Xueqiu CDP resources"
    pgrep -f "chrome_cdp_proxy.py.*--listen-port ${PROXY_PORT}" | while read -r pid; do
        safe_kill "$pid" "proxy"
    done
    pgrep -f "Google Chrome.*--user-data-dir=${CHROME_PROFILE}.*--remote-debugging-port=${CHROME_PORT}" | while read -r pid; do
        safe_kill "$pid" "chrome"
    done
    rm -f "$STATE_FILE"
    exit 0
fi

if [[ "$STARTED_PROXY" == "1" ]]; then
    safe_kill "$PROXY_PID" "proxy"
else
    log "keep proxy: not started by this window"
fi

if [[ "$STARTED_CHROME" == "1" ]]; then
    safe_kill "$CHROME_PID" "chrome"
else
    log "keep chrome: not started by this window"
fi

rm -f "$STATE_FILE"
exit 0
