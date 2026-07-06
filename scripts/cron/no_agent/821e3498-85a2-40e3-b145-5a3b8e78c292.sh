#!/usr/bin/env bash
set -uo pipefail

JOB_ID='821e3498-85a2-40e3-b145-5a3b8e78c292'
JOB_NAME='Wiki 增量路由编译窗口 05:20'
COMMAND_SHA256='d6b014eb9c27d5e38d0796688f878c35c047a1bb3d827f76eb95654a9b0b63a2'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/821e3498-85a2-40e3-b145-5a3b8e78c292_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-821e3498-85a2-40e3-b145-5a3b8e78c292.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && mkdir -p logs && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python skills/rainevo/scripts/wiki_compile_router.py --domains all --tiers all --json >> logs/wiki_compile_router_cron.log 2>&1 && echo HERMES_CRON_OK wiki-compile-medium-0520'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# === A1 SIGKILL retry (pitfall 14, 2026-06-18 I-002) ===
# 一次性 SIGKILL 兜底：家族 B 运行中段被杀（7:57 wiki_compile_router_cron.log 评分中段 returncode -9）
# 不写 while 循环防叠跑；不依赖 finance/compiled 产物判定（plan 截断时 mtime 不可信）
# 验证：SIGKILL 1 次内 30s 重试，2 次仍 fail 则让 cron scheduler 报告
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[A1-retry] $(date -Iseconds) exit -9 (SIGKILL) detected, retrying once in 30s" >>"$run_log"
  sleep 30
  start=$SECONDS
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
  elapsed=$((SECONDS - start))
  echo "[A1-retry] $(date -Iseconds) retry rc=$rc duration=${elapsed}s" >>"$run_log"
fi

if [ "$rc" -eq 0 ]; then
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
exit 0
