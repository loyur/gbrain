#!/usr/bin/env bash
# Hermes gateway preflight check.

set -euo pipefail

HERMES_HOME="${HERMES_HOME:-${HOME}/.hermes}"
CONFIG_FILE="${HERMES_CONFIG:-${HERMES_HOME}/config.yaml}"
HERMES_BIN="${HERMES_BIN:-/Users/loyuruan/.local/bin/hermes}"
JOBS_FILE="${HERMES_HOME}/cron/jobs.json"

if [[ ! -x "$HERMES_BIN" ]]; then
    echo "[gateway_preflight] ERROR: Hermes CLI 不可执行: $HERMES_BIN" >&2
    exit 1
fi

if [[ ! -f "$CONFIG_FILE" ]]; then
    echo "[gateway_preflight] ERROR: Hermes 配置文件不存在: $CONFIG_FILE" >&2
    exit 1
fi

if [[ -f "$JOBS_FILE" ]]; then
    python3 -m json.tool "$JOBS_FILE" >/dev/null
fi

"$HERMES_BIN" version >/dev/null

echo "[gateway_preflight] OK: Hermes CLI、config.yaml 与 cron store 可用"
exit 0
