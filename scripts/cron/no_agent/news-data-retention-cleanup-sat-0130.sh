#!/usr/bin/env bash
# news-data-retention-weekly: 每周六 01:30 清理 supremeformless.news_data 超过 2 个月的行。
# 触发：cron job news-data-retention-cleanup-sat-0130（no-agent），排在 pg-db-backup(01:17) 之后。
# cron 包装层显式传 --apply（脚本本身默认 dry-run）。
# 失败（非零退出 / 有输出）才投递 feishu；成功静默。
set -uo pipefail

HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/news-data-retention-cleanup-sat-0130_${stamp}.log"

start=$SECONDS
# --apply: 真正删除（脚本默认 dry-run）；保留窗口默认 2 个月
/bin/bash "$HERMES_HOME/scripts/news_data_retention_cleanup.sh" --apply >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # 成功：stdout 留空，scheduler 按"无输出"规则静默；本地日志 $run_log 完整保留
  exit 0
fi

echo "job_name=news-data-retention-weekly"
echo "mode=no_agent"
echo "script=scripts/news_data_retention_cleanup.sh --apply"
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
