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

# ============================================================
# D1: 预防性扩展重启，消除长期运行退化
# ============================================================
echo "[maintenance] 强重启 Chrome 扩展..."
opencli daemon restart 2>/dev/null || true
# 终止旧扩展进程
for pid in $(ps aux | grep -E "[C]odex for Chrome|[e]xtension-host" | grep -v grep | awk '{print $2}'); do
  kill -9 "$pid" 2>/dev/null || true
done
sleep 5

# ============================================================
# A: 强化版 chrome_guard — 带 opencli doctor 实际验证
# ============================================================
chrome_guard() {
  if command -v opencli &>/dev/null; then
    local status_before status_after
    status_before=$(opencli daemon status 2>&1)
    echo "[guard] 初始状态: $(echo "$status_before" | grep 'Extension:' || echo 'unknown')"

    if echo "$status_before" | grep -q "Extension: connected"; then
      # 即使显示 connected，也做一次实际验证
      local test_result
      test_result=$(opencli doctor 2>&1 || echo "doctor_failed")
      echo "[guard] doctor 验证: ${test_result:0:100}"
      if ! echo "$test_result" | grep -qi "fail\|error\|disconnect"; then
        echo "[guard] doctor 验证正常 ✓"
        return 0
      fi
      echo "[guard] doctor 显示异常，启动修复流程"
    fi

    echo "[guard] 启动修复流程..."
    open -a "Google Chrome" "chrome://extensions/?id=hehggadaopoacecdllhhajmbjkdcmajg"
    sleep 2
    opencli daemon restart 2>/dev/null || true
    sleep 5

    for i in 1 2 3; do
      sleep 3
      local st
      st=$(opencli daemon status 2>&1)
      echo "[guard] 第${i}轮状态: $(echo "$st" | grep 'Extension:' || echo 'disconnected')"
      if echo "$st" | grep -q "Extension: connected"; then
        sleep 2
        local test2
        test2=$(opencli doctor 2>&1 && echo "OK" || echo "FAIL")
        if [ "$test2" = "OK" ]; then
          echo "[guard] 扩展已重连且 doctor 验证通过 ✓"
          return 0
        fi
        echo "[guard] 扩展虽显示 connected 但 doctor 失败，继续修复"
      fi
      opencli daemon restart 2>/dev/null || true
    done
    echo "[guard] 所有修复尝试失败，继续执行（脚本会 graceful 降级）"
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

# ============================================================
# B: 兜底层 — 失败自动补跑（exit=3 时重试一次）
# ============================================================
if [ "$rc" -eq 3 ]; then
  echo "[retry] 采集失败(exit=3)，30秒后自动重试..."
  sleep 30
  # 强制清理
  pkill -f "Codex for Chrome" 2>/dev/null || true
  opencli daemon restart 2>/dev/null || true
  sleep 5
  echo "[retry] 第2次尝试..."
  PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" python3 scripts/crawlers/retail_sentiment_a_share.py --window evening >>"$run_log" 2>&1
  rc2=$?
  if [ "$rc2" -eq 0 ]; then
    echo "[retry] 补跑成功 ✓"
    rc=0  # 覆盖退出码
  else
    echo "[retry] 补跑仍失败，exit=$rc2"
  fi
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
