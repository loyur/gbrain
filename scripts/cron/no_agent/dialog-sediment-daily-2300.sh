#!/usr/bin/env bash
set -euo pipefail

JOB_ID='dialog-sediment-daily-2300'
JOB_NAME='对话沉淀-日度'
# dialog_sediment.py SHA256 — auto-generated placeholder, verified at first run
COMMAND_SHA256='placeholder'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/dialog-sediment-daily-2300_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-dialog-sediment-daily-2300.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -euo pipefail
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HERMES_HOME"

# Source .env for API keys (ZHIPU_API_KEY etc.)
source "${HERMES_HOME}/.env" 2>/dev/null || true

export PYTHONPATH="${HERMES_HOME}:${PYTHONPATH:-}"

# dialog_sediment: 从 state.db 读取今日 session，LLM 提取有沉淀价值的结论
# 写入 macraw/ai/经验沉淀/对话沉淀/YYYY-MM-DD.md
# 成功静默（无输出），失败输出报错到 stdout（cron 推送到飞书）
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python \
  /Users/loyuruan/.hermes/scripts/cron/dialog_sediment.py \
  >> /dev/null 2>>"${HERMES_HOME}/logs/cron/dialog_sediment_stderr.log"

echo HERMES_CRON_OK dialog-sediment-daily
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
if [ -s "$run_log" ]; then
  tail -20 "$run_log"
fi
exit "$rc"
