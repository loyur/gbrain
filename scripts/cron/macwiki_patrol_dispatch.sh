#!/bin/bash
# macwiki_patrol_dispatch.sh — 每日 macwiki 巡检派工脚本
# 由 cron 调度，早晚各一次 (09:00 / 21:00)
# 派玄武（xuanwu profile）执行巡检并输出报告
#
# no_agent=true 指 wrapper 本身是 shell（非 agent），wrapper 内部 dispatch 玄武 agent。
# 这是 hermes-cron-ops 的 Profile-Specific Cron Dispatch 既定模式。
#
# Brief 来源：从仓库内模板抽取（skills/devops/hermes-cron-ops/references/
# macwiki-patrol-brief-template.md 第一个 ```markdown 围栏），跟随仓库版本化，
# 重启后不丢失。不再依赖 /tmp。
#
# 成功静默策略：
# - 玄武报告一切正常时输出"一切正常 ✅"+ 各域计数（轻量证明）
# - 玄武发现异常时输出完整报告（cron 自动投递）+ 落盘到 logs/wiki_health/
#
# 可观测性：
# - stdout+stderr 落盘到 logs/cron/macwiki_patrol_<stamp>.log
# - timeout 600s 防止 LLM 挂起
# - 玄武非 0 退出 → 日志记录 + exit 非 0 让 cron 标记失败

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
BRIEF_TEMPLATE="$HERMES_HOME/skills/devops/hermes-cron-ops/references/macwiki-patrol-brief-template.md"

LOG_DIR="$HERMES_HOME/logs/cron"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/macwiki_patrol_${stamp}.log"

# === 抽取 brief：从仓库模板第一个 ```markdown 围栏内取正文 ===
if [ ! -f "$BRIEF_TEMPLATE" ]; then
    echo "[ERROR] Brief template not found: $BRIEF_TEMPLATE" | tee "$run_log"
    exit 2
fi

BRIEF=$(awk '/^```markdown$/{flag=1;next} /^```$/{if(flag){flag=0;exit}} flag' "$BRIEF_TEMPLATE")
if [ -z "$BRIEF" ]; then
    echo "[ERROR] Failed to extract brief from template: $BRIEF_TEMPLATE" | tee "$run_log"
    exit 2
fi

# 源 .env 确保 API key 可用
if [ -f "$HERMES_HOME/.env" ]; then
    set -a
    source "$HERMES_HOME/.env"
    set +a
fi

# === 派玄武执行巡检（带超时 + 落盘日志）===
cd "$HERMES_HOME"
# timeout 600s = 10 分钟上限，防止 LLM 挂起
timeout 600 hermes --profile xuanwu chat -q "$BRIEF" --yolo >"$run_log" 2>&1
rc=$?

# === 退出码转译 ===
if [ "$rc" -eq 124 ]; then
    # timeout 触发
    echo "[macwiki_patrol] TIMEOUT after 600s, log: $run_log" >&2
    exit 124
elif [ "$rc" -ne 0 ]; then
    # 玄武非 0 退出（API 故障/被中断等）
    echo "[macwiki_patrol] xuanwu exit rc=$rc, log: $run_log" >&2
    exit "$rc"
fi

# 正常完成：报告已在 stdout（cron 自动投递），日志也已落盘
exit 0
