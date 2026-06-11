#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${HERMES_WORKSPACE:-$(cd "$SCRIPT_DIR/.." && pwd)}"
LOG_DIR="$ROOT/logs/llama"
LAUNCH_AGENT_DIR="$ROOT/config/launch_agents"
mkdir -p "$LOG_DIR"

LAUNCHCTL="${LAUNCHCTL:-/bin/launchctl}"
LAUNCH_DOMAIN="gui/$(id -u)"

wait_http() {
  local name="$1"
  local port="$2"
  local deadline=$((SECONDS + ${LOCALMODEL_START_TIMEOUT_SECONDS:-180}))

  until curl -fsS "http://127.0.0.1:${port}/v1/models" >/dev/null 2>&1; do
    if (( SECONDS >= deadline )); then
      echo "$name did not become healthy on :$port" >&2
      return 1
    fi
    sleep 2
  done

  echo "$name healthy on :$port"
}

wait_embedding_proxy() {
  local deadline=$((SECONDS + ${LOCALMODEL_START_TIMEOUT_SECONDS:-180}))

  until curl -fsS "http://127.0.0.1:18088/v1/models" >/dev/null 2>&1; do
    if (( SECONDS >= deadline )); then
      echo "llama-embedding-proxy did not become healthy on :18088" >&2
      return 1
    fi
    sleep 2
  done

  echo "llama-embedding-proxy healthy on :18088"
}

start_one() {
  local name="$1"
  local port="$2"
  local label="com.hermes.localmodel.${name}"
  local plist="$LAUNCH_AGENT_DIR/${label}.plist"

  if curl -fsS "http://127.0.0.1:${port}/v1/models" >/dev/null 2>&1; then
    echo "$name already healthy on :$port"
    return 0
  fi
  if [[ ! -s "$plist" ]]; then
    echo "missing launch agent plist for $name: $plist" >&2
    return 1
  fi

  "$LAUNCHCTL" bootout "$LAUNCH_DOMAIN" "$plist" >/dev/null 2>&1 || true
  "$LAUNCHCTL" bootstrap "$LAUNCH_DOMAIN" "$plist"
  "$LAUNCHCTL" kickstart -k "${LAUNCH_DOMAIN}/${label}"
  echo "$name starting on :$port via launchctl"
  wait_http "$name" "$port"
}

stop_one() {
  local name="$1"
  local label="com.hermes.localmodel.${name}"
  local plist="$LAUNCH_AGENT_DIR/${label}.plist"

  "$LAUNCHCTL" bootout "$LAUNCH_DOMAIN" "$plist" >/dev/null 2>&1 || true
  echo "$name stopped"
}

case "${1:-}" in
  start|all)
    start_one "llama-27b" 18085
    start_one "llama-embedding" 18086
    start_one "llama-embedding-proxy" 18088
    wait_embedding_proxy
    ;;
  chat|llama-27b)
    start_one "llama-27b" 18085
    ;;
  embedding|llama-embedding)
    start_one "llama-embedding" 18086
    start_one "llama-embedding-proxy" 18088
    wait_embedding_proxy
    ;;
  embedding-upstream|llama-embedding-upstream)
    start_one "llama-embedding" 18086
    ;;
  stop|stop-all)
    stop_one "llama-27b"
    stop_one "llama-embedding-proxy"
    stop_one "llama-embedding"
    ;;
  stop-chat|stop-llama-27b)
    stop_one "llama-27b"
    ;;
  stop-embedding|stop-llama-embedding)
    stop_one "llama-embedding-proxy"
    stop_one "llama-embedding"
    ;;
  *)
    echo "usage: $0 {start|chat|embedding|stop|stop-chat|stop-embedding}" >&2
    exit 2
    ;;
esac
