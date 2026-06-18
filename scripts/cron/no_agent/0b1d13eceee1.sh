#!/usr/bin/env bash
set -uo pipefail

JOB_ID='0b1d13eceee1'
JOB_NAME='回望闭环健康检查'
COMMAND_SHA256='2d39c4e24af76f83f14429fd77d5d64f8134d512a656fb52573ccec7067649d0'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/0b1d13eceee1_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-0b1d13eceee1.XXXXXX")"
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
cd ~/.hermes/skills/SupremeFormless && venv/bin/python -c "
from core.settings import get_db_url
import psycopg2
conn = psycopg2.connect(get_db_url())
cur = conn.cursor()

# 1. 回望表行数
tables = ['hindsight_claim','hindsight_evidence','hindsight_artifact','hindsight_score','hindsight_decision','hindsight_validation','hindsight_task','hindsight_trade_link']
print('=== 回望表状态 ===')
for t in tables:
    try:
        cur.execute(f'SELECT count(*) FROM hindsight.{t}')
        cnt = cur.fetchone()[0]
        status = '✅' if cnt > 0 else '⚠️ 空'
        print(f'  {t}: {cnt} {status}')
    except Exception as e:
        print(f'  {t}: ❌ {e}')

# 2. 今日新增 claim
cur.execute('''
SELECT count(*), count(CASE WHEN created_at::date = CURRENT_DATE THEN 1 END)
FROM hindsight.hindsight_claim
''')
r = cur.fetchone()
print(f'\n总 claim: {r[0]}, 今日新增: {r[1]}')

# 3. S7→S3 转化率
cur.execute('''
SELECT stage, status, count(*)
FROM hindsight.hindsight_claim
GROUP BY stage, status
ORDER BY stage, status
''')
rows = cur.fetchall()
if rows:
    print('\n=== Claim 阶段分布 ===')
    for r in rows:
        print(f'  {r[0]} / {r[1]}: {r[2]}')
else:
    print('\n⚠️ 无 claim 数据，回望闭环未启动')

# 4. 评分再平衡最新状态
cur.execute('''
SELECT created_at, count(*)
FROM public.stock_score
WHERE created_at >= CURRENT_DATE
GROUP BY created_at
ORDER BY created_at DESC LIMIT 3
''')
rows = cur.fetchall()
if rows:
    print('\n=== 今日评分记录 ===')
    for r in rows:
        print(f'  {r[0]}: {r[1]} 条')
else:
    print('\n⚠️ 今日无评分记录')

conn.close()
"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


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
exit "$rc"
