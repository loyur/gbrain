#!/usr/bin/env bash
set -uo pipefail

JOB_ID='crawl-fxbaogao-evening'
JOB_NAME='爬虫-fxbaogao-晚间'
COMMAND_SHA256='placeholder'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/crawl-fxbaogao-evening_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-crawl-fxbaogao-evening.XXXXXX")"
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


cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/run/crawler_cron && CRAWLER_SOURCES='fxbaogao' SF_CRAWLER_PREPROCESS_ENABLED=0 SF_CRAWLER_PREPROCESS_BATCH_BACKEND=remote SF_CRAWLER_PREPROCESS_REMOTE_BASE_URL='${GLM_BASE_URL:-https://open.bigmodel.cn/api/coding/paas/v4}' SF_CRAWLER_PREPROCESS_REMOTE_API_KEY=\"$GLM_API_KEY\" SF_CRAWLER_PREPROCESS_REMOTE_MODEL=glm-5-turbo CRAWLER_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_ZSXQ_SEC=600 CRAWLER_BROWSER_TIMEOUT_SEC=600 CRAWLER_SHELL_TIMEOUT_SEC=900 CRAWLER_FORWARD_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_JINFUTOU_ZSXQ_SEC=900 CRAWLER_TIMEOUT_JIUYAN_SEC=600 CRAWLER_TIMEOUT_FXBAOGAO_SEC=900 /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_all_cron_launcher.sh crawl-fxbaogao-evening"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # success: 继续执行 postcrawl_refine
  :
else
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
  exit 0
fi

# ─────────────────────────────────────────────────────────────────────────────
# 3. postcrawl_refine 跟进
# ─────────────────────────────────────────────────────────────────────────────
postcrawl_start=$SECONDS
"$HERMES_HOME/venvs/no-agent-runtime/bin/python" \
  "$HERMES_HOME/skills/rainevo/scripts/postcrawl_refine.py" \
  --window crawl-fxbaogao-evening \
  >> "$run_log" 2>&1
postcrawl_rc=$?
postcrawl_elapsed=$((SECONDS - postcrawl_start))

if [ "$postcrawl_rc" -ne 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=${JOB_NAME}-postcrawl_refine"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$(date -Iseconds)"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=$postcrawl_elapsed"
  echo "status=failed"
  echo "exit_code=$postcrawl_rc"
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
  exit 0
fi

# ─────────────────────────────────────────────────────────────────────────────
# 4. 低召回告警
# ─────────────────────────────────────────────────────────────────────────────

# 取最后 fxbaogao 运行日志（从 run_all_cron_launcher 的 fxbaogao 独立日志）
fxbaogao_log="$(ls -t /Users/loyuruan/.hermes/logs/supremeformless/crawler_runs/fxbaogao_*.log 2>/dev/null | head -1)"
saved=0
active_orgs=0

if [ -n "$fxbaogao_log" ] && [ -s "$fxbaogao_log" ]; then
  # 从完成日志行提取 saved 值（兼容单引号 dict 和双引号 JSON）
  saved_line="$(tr "'" '"' < "$fxbaogao_log" | grep -oE '"saved":[[:space:]]*[0-9]+' | tail -1 | grep -oE '[0-9]+$')"
  [ -n "$saved_line" ] && saved="$saved_line"

  # 从 HYBRID 日志行提取 active 值
  active_line="$(grep -oE 'active=[0-9]+' "$fxbaogao_log" | tail -1 | cut -d= -f2)"
  [ -n "$active_line" ] && active_orgs="$active_line"

  # 判断是否工作日（周一至周五）
  weekday="$(date +%u)"  # 1=Monday ... 7=Sunday
  if [ "$weekday" -ge 1 ] && [ "$weekday" -le 5 ]; then
    if [ "$saved" -lt 50 ] || [ "$active_orgs" -lt 10 ]; then
      echo "=== 【fxbaogao 低召回告警】==="
      echo "saved=$saved active_orgs=$active_orgs"
      echo "阈值: saved<50 或 active_orgs<10 (仅工作日触发)"
      echo "log=$fxbaogao_log"
      echo "详情请查看: $run_log"
      echo "================================"
    fi
  fi
fi

exit 0
