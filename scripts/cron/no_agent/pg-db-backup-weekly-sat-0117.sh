#!/usr/bin/env bash
# pg-db-backup-weekly: 每周六 01:17 dump 本地 PG 库（dayinxisheng + supremeformless）到 ~/.hermes/backups
# 触发：cron job pg-db-backup-weekly-sat-0117（no-agent），排在 wiki-backup(01:00) 之后
# 失败（非零退出 / 有输出）才投递 feishu；成功静默。
set -uo pipefail

HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/pg-db-backup-weekly-sat-0117_${stamp}.log"

start=$SECONDS
/bin/bash "$HERMES_HOME/scripts/backup-db.sh" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # 成功：stdout 留空，scheduler 按"无输出"规则静默；本地日志 $run_log 完整保留
  exit 0
fi

echo "job_name=pg-db-backup-weekly"
echo "mode=no_agent"
echo "script=scripts/backup-db.sh"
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
