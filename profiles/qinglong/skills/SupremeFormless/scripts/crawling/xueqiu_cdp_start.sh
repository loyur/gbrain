#!/usr/bin/env bash
# Start the dedicated Xueqiu Chrome/CDP proxy only for a crawler window.
set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes/workspace}"
SUPREME_DIR="$WORKSPACE/skills/SupremeFormless"
VENV_PYTHON="${VENV_PYTHON:-$SUPREME_DIR/venv/bin/python}"
CHROME_BIN="${XUEQIU_CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
CHROME_PROFILE="${XUEQIU_CHROME_PROFILE:-$WORKSPACE/.chrome-profile-zsxq}"
CHROME_HOST="${XUEQIU_CHROME_HOST:-127.0.0.1}"
CHROME_PORT="${XUEQIU_CHROME_PORT:-9223}"
PROXY_HOST="${XUEQIU_CDP_HOST:-127.0.0.1}"
PROXY_PORT="${XUEQIU_CDP_PORT:-3456}"
STATE_DIR="$SUPREME_DIR/run/xueqiu_cdp_window"
STATE_FILE="${XUEQIU_CDP_STATE_FILE:-$STATE_DIR/current.env}"
LOG_FILE="${XUEQIU_CDP_WINDOW_LOG:-$WORKSPACE/logs/supremeformless/crawler_runs/xueqiu_cdp_window.log}"
PROXY_SCRIPT="$SUPREME_DIR/scripts/crawling/chrome_cdp_proxy.py"
PROXY_LOG="${XUEQIU_CDP_PROXY_LOG:-$WORKSPACE/logs/supremeformless/crawler_runs/xueqiu_cdp_proxy.log}"
START_TIMEOUT_SECONDS="${XUEQIU_CDP_START_TIMEOUT_SECONDS:-30}"

mkdir -p "$STATE_DIR" "$(dirname "$LOG_FILE")" "$(dirname "$PROXY_LOG")" "$CHROME_PROFILE"

log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*" | tee -a "$LOG_FILE"
}

tcp_available() {
    local host="$1"
    local port="$2"
    "$VENV_PYTHON" - "$host" "$port" <<'PY' >/dev/null 2>&1
import socket
import sys

host = sys.argv[1]
port = int(sys.argv[2])
with socket.create_connection((host, port), 2):
    pass
PY
}

chrome_available() {
    "$VENV_PYTHON" - "$CHROME_HOST" "$CHROME_PORT" <<'PY' >/dev/null 2>&1
import json
import sys
import urllib.request

host = sys.argv[1]
port = int(sys.argv[2])
with urllib.request.urlopen(f"http://{host}:{port}/json/version", timeout=2) as resp:
    payload = json.loads(resp.read().decode("utf-8"))
if "webSocketDebuggerUrl" not in payload:
    raise SystemExit(1)
PY
}

wait_until() {
    local label="$1"
    local cmd="$2"
    local deadline=$((SECONDS + START_TIMEOUT_SECONDS))
    while (( SECONDS < deadline )); do
        if eval "$cmd"; then
            return 0
        fi
        sleep 1
    done
    log "timeout waiting for $label"
    return 1
}

find_chrome_pid() {
    pgrep -f "Google Chrome.*--user-data-dir=${CHROME_PROFILE}.*--remote-debugging-port=${CHROME_PORT}" | head -1 || true
}

find_proxy_pid() {
    pgrep -f "chrome_cdp_proxy.py.*--listen-port ${PROXY_PORT}" | head -1 || true
}

started_chrome=0
started_proxy=0

if chrome_available; then
    log "reuse chrome: ${CHROME_HOST}:${CHROME_PORT}"
else
    if [[ ! -x "$CHROME_BIN" ]]; then
        log "error: Chrome binary not found: $CHROME_BIN"
        exit 1
    fi
    log "start chrome: profile=$CHROME_PROFILE port=$CHROME_PORT"
    "$CHROME_BIN" \
        --user-data-dir="$CHROME_PROFILE" \
        --remote-debugging-address="$CHROME_HOST" \
        --remote-debugging-port="$CHROME_PORT" \
        --remote-allow-origins='*' \
        --no-first-run \
        --disable-background-networking \
        https://xueqiu.com >/dev/null 2>&1 &
    chrome_pid=$!
    started_chrome=1
    wait_until "chrome CDP" chrome_available
fi

if tcp_available "$PROXY_HOST" "$PROXY_PORT"; then
    log "reuse proxy: ${PROXY_HOST}:${PROXY_PORT}"
else
    log "start proxy: ${PROXY_HOST}:${PROXY_PORT} -> ${CHROME_HOST}:${CHROME_PORT}"
    "$VENV_PYTHON" "$PROXY_SCRIPT" \
        --listen-host "$PROXY_HOST" \
        --listen-port "$PROXY_PORT" \
        --chrome-host "$CHROME_HOST" \
        --chrome-port "$CHROME_PORT" \
        --log-file "$PROXY_LOG" >/dev/null 2>&1 &
    proxy_pid=$!
    started_proxy=1
    wait_until "CDP proxy" "tcp_available '$PROXY_HOST' '$PROXY_PORT'"
fi

chrome_pid="${chrome_pid:-$(find_chrome_pid)}"
proxy_pid="${proxy_pid:-$(find_proxy_pid)}"

cat > "$STATE_FILE" <<EOF
STARTED_CHROME=$started_chrome
STARTED_PROXY=$started_proxy
CHROME_PID=${chrome_pid:-}
PROXY_PID=${proxy_pid:-}
CHROME_PROFILE=$CHROME_PROFILE
CHROME_PORT=$CHROME_PORT
PROXY_PORT=$PROXY_PORT
EOF

log "ready: started_chrome=$started_chrome chrome_pid=${chrome_pid:-unknown} started_proxy=$started_proxy proxy_pid=${proxy_pid:-unknown}"
