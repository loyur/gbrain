#!/bin/bash
set -euo pipefail

SUPREME_DIR="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless"
cd "$SUPREME_DIR/../.."
FORWARD_BROWSER_PROFILE_DIR="${HOME}/.hermes/browser_profiles/zsxq_forward"
mkdir -p "$FORWARD_BROWSER_PROFILE_DIR"

export PYTHONPATH="/Users/loyuruan/.hermes/workspace:${PYTHONPATH:-}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"
export FORWARD_BROWSER_PROFILE="${FORWARD_BROWSER_PROFILE:-$FORWARD_BROWSER_PROFILE_DIR}"
export FORWARD_ENABLE_27B_CLEANUP="${FORWARD_ENABLE_27B_CLEANUP:-1}"
export SF_CRAWLER_CLEANUP_27B_MODEL="${SF_CRAWLER_CLEANUP_27B_MODEL:-openclaw-smallcode-qwen36-27b-mtp}"
export SF_CRAWLER_CLEANUP_27B_TIMEOUT="${SF_CRAWLER_CLEANUP_27B_TIMEOUT:-45}"

# 发帖任务：主路径 HTTP API（zsxq-cli 转发），浏览器/CDP 仅作 fallback；增量全发，只保留 5s 帖子间隔（不设数量上限）。
ARGS=(
  --post-delay-seconds "${FORWARD_ZSXQ_DELAY_SECONDS:-5}"
  --post-delay-jitter-seconds "0"
  --browser-timeout "${FORWARD_BROWSER_TIMEOUT:-180}"
  --jiuyan-delay-seconds "${FORWARD_JIUYAN_DELAY_SECONDS:-5}"
  --jiuyan-delay-jitter-seconds "0"
  --no-use-pub-date-window
  --enable-27b-cleanup
  --pretty
)

# 仅在显式设置上限时传入，否则不限量全发
if [[ -n "${FORWARD_ZSXQ_LIMIT:-}" ]]; then
  ARGS+=(--max-forward-per-run "$FORWARD_ZSXQ_LIMIT")
fi
if [[ -n "${FORWARD_JIUYAN_LIMIT:-}" ]]; then
  ARGS+=(--jiuyan-limit "$FORWARD_JIUYAN_LIMIT")
fi

.venv/bin/python skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py "${ARGS[@]}" 2>&1
