#!/usr/bin/env bash
set -uo pipefail

JOB_ID="retail-sentiment-a-share-1700"
JOB_NAME="A股散户情绪爬虫-晚间"
COMMAND_SHA256="713b49a11507b112a599f3bcd11d33a20c4a9d2339586e6519e1493a7d868c35"
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"


start=$SECONDS
cd "$HERMES_HOME"

# 2026-06-28: Chrome Browser Bridge 保活守卫
# 如果 Chrome 未运行，扩展会断开导致全源抓空（exit code 69）
chrome_guard() {
  if command -v opencli &>/dev/null && ! opencli daemon status 2>&1 | grep -q "Extension: connected"; then
    echo "[guard] Browser Bridge 未连接，启动 Chrome 并等待扩展重连..."
    open -a "Google Chrome" "chrome://extensions/" 2>/dev/null || true
    for _ in 1 2 3; do
      sleep 5
      opencli daemon restart 2>/dev/null || true
      opencli daemon status 2>&1 | grep -q "Extension: connected" && break
    done
    if opencli daemon status 2>&1 | grep -q "Extension: connected"; then
      echo "[guard] 扩展已重连 ✓"
    else
      echo "[guard] 扩展仍断开，继续执行（脚本会 graceful 降级）"
    fi
  fi
}
chrome_guard

# 路径自检：避免 cd 偏移或脚本缺失时静默退出（2026-06-16 12:10 故障根因）
[ -f scripts/crawlers/retail_sentiment_a_share.py ] || { echo "缺少爬虫脚本: scripts/crawlers/retail_sentiment_a_share.py"; exit 2; }
PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" python3 scripts/crawlers/retail_sentiment_a_share.py --window evening >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "command_sha256=$COMMAND_SHA256"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$((SECONDS - start))"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  cat "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
