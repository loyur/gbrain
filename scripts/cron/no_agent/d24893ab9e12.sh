#!/usr/bin/env bash
set -uo pipefail

JOB_ID='d24893ab9e12'
JOB_NAME='评分质量周报-闭环'
COMMAND_SHA256='3e3c4374e831d465f1141f93090d63392d69ec7c3677c99e73babf1320841086'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/d24893ab9e12_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-d24893ab9e12.XXXXXX")"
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

# 1. 本周每日评分数量
cur.execute('''
SELECT created_at::date, count(DISTINCT ts_code), count(*)
FROM public.stock_score
WHERE created_at >= CURRENT_DATE - INTERVAL '7 days'
GROUP BY created_at::date
ORDER BY created_at::date
''')
print('=== 本周评分记录 ===')
for r in cur.fetchall():
    print(f'  {r[0]}: {r[1]} 只股票, {r[2]} 条记录')

# 2. 回望闭环累计数据
print('\n=== 回望累计 ===')
for t in ['hindsight_claim','hindsight_validation','hindsight_task']:
    try:
        cur.execute(f'SELECT count(*) FROM hindsight.{t}')
        print(f'  {t}: {cur.fetchone()[0]}')
    except: pass

# 3. 高分股产出趋势
cur.execute('''
SELECT created_at::date,
       count(CASE WHEN total_score >= 70 THEN 1 END) as high_score,
       count(CASE WHEN total_score >= 60 THEN 1 END) as mid_score,
       count(*) as total
FROM public.stock_score
WHERE created_at >= CURRENT_DATE - INTERVAL '7 days'
GROUP BY created_at::date
ORDER BY created_at::date
''')
print('\n=== 高分股产出趋势 ===')
for r in cur.fetchall():
    pct70 = r[1]/r[3]*100 if r[3] else 0
    pct60 = r[2]/r[3]*100 if r[3] else 0
    print(f'  {r[0]}: 70+={r[1]}({pct70:.0f}%) 60+={r[2]}({pct60:.0f}%) 总={r[3]}')

# 4. 评分分布变化
cur.execute('''
WITH latest AS (
    SELECT DISTINCT ON (ts_code) ts_code, total_score, tech_score, fund_score, data_score
    FROM public.stock_score ORDER BY ts_code, created_at DESC
)
SELECT
    ROUND(AVG(total_score)::numeric,1),
    ROUND(STDDEV(total_score)::numeric,1),
    ROUND(AVG(tech_score)::numeric,1),
    ROUND(STDDEV(tech_score)::numeric,1),
    ROUND(AVG(fund_score)::numeric,1),
    ROUND(STDDEV(fund_score)::numeric,1),
    count(*)
FROM latest
''')
r = cur.fetchone()
if r:
    print(f'\n=== 最新评分分布 ===')
    print(f'  total: mean={r[0]} std={r[1]}')
    print(f'  tech:  mean={r[2]} std={r[3]}')
    print(f'  fund:  mean={r[4]} std={r[5]}')
    print(f'  样本数: {r[6]}')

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
