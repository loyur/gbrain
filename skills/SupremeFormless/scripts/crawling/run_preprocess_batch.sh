#!/usr/bin/env bash
# Batch preprocess: 串行消费 news_data 中未预处理的条目
#
# 用法:
#   ./run_preprocess_batch.sh [--max-items 200] [--source zsxq] [--dry-run]
#
# 环境:
#   SF_CRAWLER_PREPROCESS_BATCH_MODEL=bge-m3   # 轻量模型优先（可选）
#   SF_CRAWLER_PREPROCESS_BACKEND=llama  # 覆盖后端（可选，旧名 SF_CRAWLER_PREPROCESS_BATCH_BACKEND 保留 fallback）
#
# 默认使用 remote (glm-5-turbo, coding/paas/v4) backend
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-${HOME}/.hermes}"
SUPREME_DIR="${HERMES_HOME}/skills/SupremeFormless"
VENV_PYTHON="${SUPREME_DIR}/venv/bin/python3"

export HERMES_HOME

# Cron (no_agent) 运行在极简环境中，不会 source 登录 profile，GLM_API_KEY 等
# 凭据不可用（详见 2026-06-29 line 24 unbound variable 事故）。这里显式加载
# HERMES 凭据库使 remote 后端拿到 key；仅当 key 尚未设置时加载，不覆盖调用方注入值。
if [[ -z "${GLM_API_KEY:-}" && -r "${HERMES_HOME}/.env" ]]; then
    set +u
    # shellcheck disable=SC1091
    source "${HERMES_HOME}/.env"
    set -u
fi

# 默认使用 GLM (glm-5-turbo) remote 后端（不设环境变量时），设了就覆盖。
# 与 crawl-0N cron 一致，统一走 coding/paas/v4 + GLM_API_KEY。
export SF_CRAWLER_PREPROCESS_BACKEND="${SF_CRAWLER_PREPROCESS_BACKEND:-remote}"
# 兼容旧名 SF_CRAWLER_PREPROCESS_BATCH_BACKEND（保留 fallback，优先用新名）
export SF_CRAWLER_PREPROCESS_BATCH_BACKEND="${SF_CRAWLER_PREPROCESS_BATCH_BACKEND:-}"
export SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL="${SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL:-${GLM_BASE_URL:-https://open.bigmodel.cn/api/coding/paas/v4}}"
export SF_CRAWLER_PREPROCESS_REMOTE_API_KEY="${SF_CRAWLER_PREPROCESS_REMOTE_API_KEY:-${GLM_API_KEY:-}}"
export SF_CRAWLER_PREPROCESS_REMOTE_MODEL="${SF_CRAWLER_PREPROCESS_REMOTE_MODEL:-glm-5-turbo}"

# 默认 timeout 1800s (30 min)
PREPROCESS_BATCH_TIMEOUT="${PREPROCESS_BATCH_TIMEOUT:-1800}"

if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "ERROR: $VENV_PYTHON not found" >&2
    exit 1
fi

# Resolve timeout command
timeout_cmd=""
if command -v timeout >/dev/null 2>&1; then
    timeout_cmd="timeout"
elif command -v gtimeout >/dev/null 2>&1; then
    timeout_cmd="gtimeout"
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

args=("$@")
if [[ $# -eq 0 ]]; then
    args=("--max-items" "200")
fi

echo "=== preprocess_batch $(date) ==="
echo "timeout=${PREPROCESS_BATCH_TIMEOUT}s, python=${VENV_PYTHON}"
echo "args: ${args[*]}"

if [[ -n "$timeout_cmd" ]]; then
    "$timeout_cmd" "$PREPROCESS_BATCH_TIMEOUT" "$VENV_PYTHON" "$SCRIPT_DIR/preprocess_batch.py" "${args[@]}"
else
    "$VENV_PYTHON" "$SCRIPT_DIR/preprocess_batch.py" "${args[@]}"
fi

exit_code=$?
echo "=== preprocess_batch exit=$exit_code $(date) ==="
exit "$exit_code"
