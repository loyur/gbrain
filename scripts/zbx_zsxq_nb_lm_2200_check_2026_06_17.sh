#!/bin/bash
# zsxq-notebooklm-md-ingest-2200 22:00 跑完查证 (one-shot 2026-06-17 22:10)
# 查证任务 2 22:00 那次是否真正跑 + WIKI 编译入库是否有落地
JOB_ID="zsxq-notebooklm-md-ingest-2200"
DATE=$(date +%Y-%m-%d)
NOW=$(date "+%Y-%m-%d %H:%M:%S %Z")
JOBS="/Users/loyuruan/.hermes/cron/jobs.json"
OUT_BASE="/Users/loyuruan/.hermes/cron/output/${JOB_ID}"

echo "=== 任务 2 跑完查证 @ ${NOW} ==="
echo ""
echo "【1. jobs.json live 状态】"
python3 -c "
import json
with open('${JOBS}') as f:
    data = json.load(f)
for j in data.get('jobs', []):
    if j.get('id') == '${JOB_ID}':
        last_run = j.get('last_run_at', '')
        print(f\"last_status: {j.get('last_status', 'N/A')}\")
        print(f\"last_run_at: {last_run}\")
        print(f\"last_error: {j.get('last_error') or 'N/A'}\")
        print(f\"last_delivery_error: {j.get('last_delivery_error') or 'N/A'}\")
        print(f\"next_run_at: {j.get('next_run_at', 'N/A')}\")
        print(f\"state: {j.get('state', 'N/A')}\")
        if last_run and last_run.startswith('${DATE}'):
            print()
            print('>>> 今日已跑 ✅')
        elif last_run:
            print()
            print('>>> 今日 last_run_at 未更新（仍显示 ' + last_run + '） ❌ 22:00 调度可能 missed')
        else:
            print()
            print('>>> last_run_at 为空 ❌ 任务从未跑过')
"
echo ""
echo "【2. 今日 output 产物】"
if [ -d "${OUT_BASE}/${DATE}" ]; then
    ls -la "${OUT_BASE}/${DATE}/"
else
    echo "❌ 今日目录不存在: ${OUT_BASE}/${DATE}/"
    echo "  最近 output:"
    ls -lat "${OUT_BASE}/" 2>/dev/null | head -3
fi
echo ""
echo "【3. WIKI 编译入库落地（最近 6h 改动）】"
echo "  --- rainevo/memory 改动（最近 6h） ---"
find /Users/loyuruan/.hermes/skills/rainevo/memory -name "*.md" -mmin -360 2>/dev/null | head -10
echo "  --- state/ 下 wiki/nb 相关改动 ---"
find /Users/loyuruan/.hermes/state -name "*.md" -mmin -360 2>/dev/null | grep -iE "wiki|nb" | head -10
echo ""
echo "【4. 脚本本身状态】"
ls -la /Users/loyuruan/.hermes/scripts/cron/no_agent/zsxq-notebooklm-md-ingest-2200.sh 2>/dev/null
sha256sum /Users/loyuruan/.hermes/scripts/cron/no_agent/zsxq-notebooklm-md-ingest-2200.sh 2>/dev/null
echo "  jobs.json command_sha256: 551dd186e3b489567eda5b0fe0979fcab3fe24485768dab93e98b2aca954f7aa (白虎回传)"
echo ""
echo "【5. cron tick 触发痕迹（最近 1h 改动）】"
find /Users/loyuruan/.hermes -path "*/state/cron*" -mmin -60 2>/dev/null | head -10
find /Users/loyuruan/.hermes/cron -mmin -60 2>/dev/null | head -20
