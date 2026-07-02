#!/usr/bin/env bash
# Wrapper for job 983573625640 (爬虫-preprocess-batch-兜底)
# delegates to the real script under skills/ tree.
#
# scheduler resolves non-absolute script paths relative to HERMES_HOME/scripts/.
# The real script lives under HERMES_HOME/skills/ (not scripts/), so we need
# this wrapper in the scripts/ tree to bridge the path.
#
# Mode: 成功静默，出错报告
set -euo pipefail

JOB_ID='983573625640'
JOB_NAME='爬虫-preprocess-batch-兜底'
LOG_DIR="/tmp/cron_logs/983573625640"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${stamp}.log"

# 将委托脚本的全部输出写入日志文件，不写 stdout
/Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh "$@" > "$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # 成功静默
  exit 0
fi

echo "【ERROR】$JOB_NAME (job_id=$JOB_ID) 执行失败，exit_code=$rc"
echo "--- log: $run_log ---"
tail -n 40 "$run_log" 2>/dev/null
exit 0
