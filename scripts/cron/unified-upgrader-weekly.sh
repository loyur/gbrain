#!/usr/bin/env bash
set -uo pipefail

# Unified Upgrader Weekly — 每周六 07:00 Asia/Shanghai
# Mode (B): 全自动 apply + 安全网
#   - auto_update=true 组件：snapshot → update → smoke → rollback on failure
#   - 高风险组件首跑 dry-run，后续仍只检测
#   - 失败/ smoke 不通/ rollback 失败 → 飞书报警
#
# Usage (manual):
#   bash scripts/cron/unified-upgrader-weekly.sh
#
# Via Hermes cron:
#   Registered as no-agent job "unified-upgrader-weekly" in cron/jobs.json

JOB_ID='unified-upgrader-weekly'
JOB_NAME='Unified Upgrader Weekly (B-auto)'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/unified-upgrader"
REPORT_DIR="$HERMES_HOME/reports/unified-upgrader"
STATE_DIR="$HERMES_HOME/state/unified-upgrader"

mkdir -p "$LOG_DIR" "$REPORT_DIR" "$STATE_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
today="$(date +%Y-%m-%d)"
run_log="$LOG_DIR/${stamp}.log"
report_json="$REPORT_DIR/${today}.json"

cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-unified-upgrader.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes

# Mode (B): 全自动 apply
# cli.py run --all 会自动处理：
#   - auto_update=true 组件：snapshot → update → smoke → rollback on failure
#   - auto_update=false 组件：只检测不更新
#   - 高风险首跑 dry-run 标记
#   - 失败自动回滚 + 报告
python3 skills/unified-upgrader/cli.py run --all

EXIT_RC=$?

# Exit code mapping:
# 0 = all ok
# 1 = internal error (registry not found, etc.)
# 2 = update failures or rollback failures
if [ $EXIT_RC -ne 0 ]; then
  echo "ERROR: unified-upgrader exited with rc=$EXIT_RC"
  exit $EXIT_RC
fi

echo "[SILENT] OK: auto-apply completed"
exit 0
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# Success = silent (no output = no Feishu push)
# Failure = output job metadata + log tail for Feishu alarm
if [ "$rc" -ne 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$started_at"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=$elapsed"
  echo "status=failed"
  echo "exit_code=$rc"
  if [ -s "$run_log" ]; then
    echo "--- output_tail ---"
    tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
  fi
fi
exit "$rc"
