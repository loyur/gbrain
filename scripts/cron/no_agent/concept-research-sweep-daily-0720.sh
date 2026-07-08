#!/usr/bin/env bash
set -euo pipefail

# concept-research-sweep-daily-0720 — 每日随机 3 概念研报扫描
# 流程：concept_research_sweep.py（搜研报→去重→入 macraw/concept-stock）
#       → 编译交由既有 Wiki 增量路由编译窗口 cron（13:20/21:20）自动收编
# 成功静默（无 stdout），失败输出 【ERROR】到 stdout（cron 推飞书）

JOB_ID='concept-research-sweep-daily-0720'
JOB_NAME='概念研报日扫-随机3概念'
# concept_research_sweep.py SHA256 — verified
COMMAND_SHA256='65dbca512f3d77b7bd7b0cdacd0be48f24489463e2ec30744ac55556688e12f9'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Users/loyuruan/.local/bin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/concept-research-sweep-daily-0720_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-concept-research-sweep.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断）
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -uo pipefail
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Users/loyuruan/.local/bin"
cd "$HERMES_HOME"

# Source .env for API keys (FXBAOGAO_API_KEY). .env 用 KEY=VALUE 格式不带 export，
# 故先 set -a 让 sourced 变量自动导出给 fxbaogao 子进程（cron 无登录 shell 不会预载）
set -a
source "${HERMES_HOME}/.env" 2>/dev/null || true
set +a

export PYTHONPATH="${HERMES_HOME}:${PYTHONPATH:-}"

# ── Stage 1: 概念研报扫描（搜研报→去重→入 macraw/concept-stock）──
# 成功静默（无 stdout），失败 echo 【ERROR】到 stdout
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python \
  /Users/loyuruan/.hermes/scripts/cron/concept_research_sweep.py
sweep_rc=$?

# Stage 1 失败：直接上报，不进编译（可能没落盘任何文件）
if [ "$sweep_rc" -ne 0 ]; then
  echo "【ERROR】concept-research-sweep Stage1 (fxbaogao 扫描) failed rc=$sweep_rc"
  exit 0
fi

# ── Stage 2: 编译交由既有 Wiki 增量路由编译窗口 cron 收编 ──
# 不在本任务自己跑 compile：wiki_manager 全量编译会跑几千个 raw（600s timeout 跑不完），
# 且与既有编译 cron（01:20/05:20/13:20/21:20/22:20 的 compile route --domains all）撞车抢锁。
# concept-stock 在 wiki_classification.yaml 的 macraw_compile_route 里注册为 concept-or-stock，
# 既有增量编译窗口会自动 rglob 扫到并编译进 macwiki/finance/{概念板块}/{概念名}.md。
# 本任务只负责把 raw 落盘 + 记确认日志。
WIKI_LOG="${HERMES_HOME}/logs/cron/concept_research_sweep_wiki.log"
RAW_COUNT=$(ls "${HERMES_HOME}/skills/rainevo/memory/macraw/finance/concept-stock/"*.md 2>/dev/null | wc -l | tr -d ' ')
echo "[$(date -Iseconds)] concept-sweep done, concept-stock raw count=${RAW_COUNT}, awaiting 13:20/21:20 compile window" >>"$WIKI_LOG" 2>&1

echo HERMES_CRON_OK concept-research-sweep-daily
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

start=$SECONDS
/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默
  exit 0
fi

echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
if [ -s "$run_log" ]; then
  tail -20 "$run_log"
fi
exit "$rc"
