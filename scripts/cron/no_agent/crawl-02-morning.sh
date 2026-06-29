#!/usr/bin/env bash
set -uo pipefail

JOB_ID='crawl-02-morning'
JOB_NAME='爬虫-早间'
COMMAND_SHA256='fdc115a9d91a64cc488192cbd19c4c816e55372d7298725175c371413c9e37e5'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/crawl-02-morning_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-crawl-02-morning.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
# 详见 incidents/2026-06-17..18-I001~I005：macOS 机会性 SIGKILL 反复杀 cron 进程
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

# --- FINGERPRINT SKIP ---
FP_SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
if python3 "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/fingerprint.py" check --job-id "$JOB_ID" --script "$FP_SCRIPT" 2>/dev/null; then
  echo "[SKIPPED] fingerprint match, no change — $(date)" >> "$run_log"
  exit 0
fi
# --- END FINGERPRINT SKIP ---

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/run/crawler_cron && CRAWLER_SOURCES='zsxq jiuyan sina_finance eastmoney_report eastmoney_news fxbaogao jinfutou_zsxq' RUN_XUEQIU_STAGE=0 SF_CRAWLER_PREPROCESS_ENABLED=0 SF_CRAWLER_PREPROCESS_BATCH_BACKEND=remote SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL='https://open.bigmodel.cn/api/coding/paas/v4' SF_CRAWLER_PREPROCESS_REMOTE_API_KEY=\"$GLM_API_KEY\" SF_CRAWLER_PREPROCESS_REMOTE_MODEL=glm-4.7 CRAWLER_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_ZSXQ_SEC=600 CRAWLER_BROWSER_TIMEOUT_SEC=600 CRAWLER_SHELL_TIMEOUT_SEC=900 CRAWLER_FORWARD_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_JINFUTOU_ZSXQ_SEC=900 CRAWLER_TIMEOUT_JIUYAN_SEC=600 /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_all_cron_launcher.sh crawl-02-morning"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # --- UPDATE FINGERPRINT ---
  python3 "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/fingerprint.py" update --job-id "$JOB_ID" --script "$FP_SCRIPT" --rc 0 2>/dev/null || true
  # --- END FINGERPRINT ---
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "status=failed"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
