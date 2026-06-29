#!/usr/bin/env bash
# =====================================================================
# GLM Router Proxy — 运维脚本
# =====================================================================
# 用法:
#   scripts/glm_router.sh start         启动 proxy（后台）
#   scripts/glm_router.sh stop          停止 proxy
#   scripts/glm_router.sh status        检查 proxy 是否运行
#   scripts/glm_router.sh restart       重启 proxy
# =====================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HERMES_HOME="${HERMES_HOME:-${HOME}/.hermes}"
PROXY_SCRIPT="${SCRIPT_DIR}/glm_router_proxy.py"
LOG_DIR="${HERMES_HOME}/logs"
LOG_FILE="${LOG_DIR}/glm_router.log"
PID_FILE="/tmp/hermes-glm-router.pid"
PORT="${GLM_ROUTER_PORT:-8888}"
PROXY_NAME="GLM Router Proxy"

mkdir -p "$LOG_DIR"

# ── Helpers ───────────────────────────────────────────────────────────────────────

get_pid() {
    if [[ -f "$PID_FILE" ]]; then
        cat "$PID_FILE"
    fi
}

is_running() {
    local pid
    pid="$(get_pid)"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
        return 0
    fi
    # stale PID file
    if [[ -f "$PID_FILE" ]]; then
        rm -f "$PID_FILE"
    fi
    return 1
}

health_check() {
    local healthz_url="http://127.0.0.1:${PORT}/healthz"
    if curl -sf "$healthz_url" >/dev/null 2>&1; then
        return 0
    fi
    return 1
}

# ── Commands ─────────────────────────────────────────────────────────────────────

start_proxy() {
    if is_running; then
        local pid
        pid="$(get_pid)"
        echo "[$PROXY_NAME] Already running (PID $pid)"
        return 0
    fi

    echo "[$PROXY_NAME] Starting on port $PORT..."
    nohup python3 "$PROXY_SCRIPT" --port "$PORT" --healthz >> "$LOG_FILE" 2>&1 &
    local pid=$!
    echo "$pid" > "$PID_FILE"

    # Wait briefly to check startup
    sleep 1
    if kill -0 "$pid" 2>/dev/null; then
        echo "[$PROXY_NAME] Started (PID $pid)"
        echo "[$PROXY_NAME] Log: $LOG_FILE"
    else
        echo "[$PROXY_NAME] Failed to start — check log: $LOG_FILE"
        rm -f "$PID_FILE"
        return 1
    fi

    # Verify healthz
    sleep 2
    if health_check; then
        echo "[$PROXY_NAME] Health check passed"
    else
        echo "[$PROXY_NAME] Warning: health check not yet responding"
    fi
}

stop_proxy() {
    local pid
    pid="$(get_pid)"
    if [[ -z "$pid" ]]; then
        echo "[$PROXY_NAME] Not running"
        return 0
    fi

    echo "[$PROXY_NAME] Stopping (PID $pid)..."
    kill "$pid" 2>/dev/null || true

    # Wait for graceful shutdown
    local waited=0
    while kill -0 "$pid" 2>/dev/null; do
        sleep 1
        waited=$((waited + 1))
        if [[ $waited -ge 10 ]]; then
            echo "[$PROXY_NAME] Force killing..."
            kill -9 "$pid" 2>/dev/null || true
            break
        fi
    done

    rm -f "$PID_FILE"
    echo "[$PROXY_NAME] Stopped"
}

status_proxy() {
    if is_running; then
        local pid
        pid="$(get_pid)"
        echo "[$PROXY_NAME] Running (PID $pid)"
        if health_check; then
            echo "[$PROXY_NAME] Health check: OK (http://127.0.0.1:${PORT}/healthz)"
        else
            echo "[$PROXY_NAME] Health check: FAILED"
        fi
        return 0
    else
        echo "[$PROXY_NAME] Not running"
        return 1
    fi
}

# ── Main ──────────────────────────────────────────────────────────────────────────

case "${1:-}" in
    start)
        start_proxy
        ;;
    stop)
        stop_proxy
        ;;
    status)
        status_proxy
        ;;
    restart)
        stop_proxy
        sleep 1
        start_proxy
        ;;
    *)
        echo "Usage: $0 {start|stop|status|restart}"
        exit 1
        ;;
esac
