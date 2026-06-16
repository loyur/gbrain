#!/usr/bin/env bash
# SupremeFormless - Tushare 任务组脚本
#
# 用法：
#   bash run_tushare_group.sh                        # 默认 core_daily_all
#   bash run_tushare_group.sh <GROUP>                # 指定任务组
#   bash run_tushare_group.sh <GROUP> --print-report # 打印报告（不传给 Python）
#   bash run_tushare_group.sh <GROUP> --quiet-status # 静默模式（不传给 Python）
#
# 支持的 GROUP：
#   core_daily_all | ths_member | --all-weekly | enhanced_weekly_core | enhanced_weekly_fin

set -eo pipefail

# macOS 兼容：如果没有 GNU timeout，用 bash 原生实现
if ! command -v timeout &>/dev/null; then
  timeout() {
    local _secs=$1; shift
    local _tmpf; _tmpf=$(mktemp -t timeout_rc)
    echo 0 > "$_tmpf"
    ( "$@"; echo $? > "$_tmpf" ) &
    local _pid=$!
    ( sleep "$_secs" && kill -0 "$_pid" 2>/dev/null && kill "$_pid" 2>/dev/null && echo 124 > "$_tmpf" ) &
    local _kpid=$!
    wait "$_pid" 2>/dev/null || true
    kill "$_kpid" 2>/dev/null || true
    local _rc; _rc=$(cat "$_tmpf"); rm -f "$_tmpf"
    return "$_rc"
  }
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
LOCK_DIR="$ROOT_DIR/run/locks"
LOG_DIR="$ROOT_DIR/logs/supremeformless"
mkdir -p "$LOCK_DIR" "$LOG_DIR"

# 默认值
PRINT_REPORT=false
QUIET_STATUS=false
TARGET_DATE=""
GROUP=""
LOCK_TIMEOUT_MINUTES="${LOCK_TIMEOUT_MINUTES:-30}"

# 解析参数（剥离 --print-report / --quiet-status / --date，余下第一个非选项为 GROUP）
while [[ $# -gt 0 ]]; do
    case "$1" in
        --print-report)
            PRINT_REPORT=true
            shift
            ;;
        --quiet-status)
            QUIET_STATUS=true
            shift
            ;;
        --date)
            TARGET_DATE="$2"
            shift 2
            ;;
        --)
            shift
            break
            ;;
        *)
            # 第一个非选项参数视为 GROUP
            if [[ -z "$GROUP" ]]; then
                GROUP="$1"
            fi
            shift
            ;;
    esac
done

# 默认 GROUP
if [[ -z "$GROUP" ]]; then
    GROUP="core_daily_all"
fi

if $QUIET_STATUS; then
    exec 1>/dev/null
    exec 2>/dev/null
fi

LOCK_FILE="$LOCK_DIR/run_tushare_group_${GROUP//[^a-zA-Z0-9_-]/_}.lock"
TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/run_tushare_group_${GROUP//[^a-zA-Z0-9_-]/_}_${TS}.log"
TIMEOUT_SECONDS="${TUSHARE_GROUP_TIMEOUT_SECONDS:-7200}"
START_TIME=$(date +%s)

cleanup() {
  local EXIT_CODE=$?
  rm -f "$LOCK_FILE"

  # Print final summary to stdout. OpenClaw cron delivery captures this output
  # and routes it to the configured channel.
  local END_TIME=$(date +%s)
  local ELAPSED=$((END_TIME - START_TIME))
  local ELAPSED_STR
  if (( ELAPSED >= 3600 )); then
    ELAPSED_STR="$((ELAPSED / 3600))h$((ELAPSED % 3600 / 60))m"
  elif (( ELAPSED >= 60 )); then
    ELAPSED_STR="$((ELAPSED / 60))m$((ELAPSED % 60))s"
  else
    ELAPSED_STR="${ELAPSED}s"
  fi

  local STATUS_EMOJI="✅"
  local STATUS_TEXT="成功"
  if [[ $EXIT_CODE -ne 0 ]]; then
    STATUS_EMOJI="❌"
    STATUS_TEXT="失败 (rc=$EXIT_CODE)"
  fi

  local MSG="${STATUS_EMOJI} Tushare 任务组 [${GROUP}] 执行完成
📅 日期: $(date '+%Y-%m-%d %H:%M:%S')
📊 结果: ${STATUS_TEXT}
⏱️ 耗时: ${ELAPSED_STR}"

  # 尝试从日志提取摘要
  if [[ -f "$LOG_FILE" ]]; then
    local SUMMARY
    SUMMARY=$(tail -20 "$LOG_FILE" 2>/dev/null | grep -E '(✅|❌|⏰|⚠️|失败|完成|超时)' | tail -5)
    if [[ -n "$SUMMARY" ]]; then
      MSG="${MSG}
📋 摘要:
${SUMMARY}"
    fi
  fi

  echo
  echo "==== OpenClaw Cron Summary ===="
  echo "$MSG"
  echo "日志: $LOG_FILE"

  return $EXIT_CODE
}
trap cleanup EXIT INT TERM

# ---- 锁文件超时检查 ----
if [[ -f "$LOCK_FILE" ]]; then
  # 获取文件修改时间（秒级时间戳）
  LOCK_MTIME=$(stat -f %m "$LOCK_FILE" 2>/dev/null || stat -c %Y "$LOCK_FILE" 2>/dev/null)
  NOW_TS=$(date +%s)
  ELAPSED_SECS=$((NOW_TS - LOCK_MTIME))
  ELAPSED_MINS=$((ELAPSED_SECS / 60))

  if (( ELAPSED_SECS > LOCK_TIMEOUT_MINUTES * 60 )); then
    echo "⚠️  检测到过期锁文件 (${ELAPSED_MINS} 分钟前创建，超过 ${LOCK_TIMEOUT_MINUTES} 分钟阈值)，自动删除后继续..."
    rm -f "$LOCK_FILE"
  else
    echo "⚠️  任务组正在运行: $GROUP (锁文件 ${ELAPSED_MINS} 分钟前创建，未超阈值)"
    exit 2
  fi
fi

echo "$$ $(date '+%F %T') $GROUP" > "$LOCK_FILE"

# 使用 SupremeFormless venv 内的 python3.14
export PYTHONPATH="/Users/loyuruan/.hermes/workspace:$PYTHONPATH"
export PATH="/opt/homebrew/opt/python@3.14/bin:$PATH"
export PYTHONUNBUFFERED=1
PYTHON_BIN="$ROOT_DIR/venv/bin/python3.14"

declare -a CMDS
case "$GROUP" in
  core_daily_all)
    CMDS=("$PYTHON_BIN $ROOT_DIR/data/pipeline/update_tushare.py")
    ;;
  ths_member)
    CMDS=("$PYTHON_BIN $ROOT_DIR/data/pipeline/update_tushare.py --only ths_member")
    ;;
  --all-weekly)
    CMDS=("$PYTHON_BIN $ROOT_DIR/data/pipeline/update_tushare.py --enable-enhanced --full-refresh-basics" "$PYTHON_BIN $ROOT_DIR/data/pipeline/update_eastmoney.py")
    ;;
  enhanced_weekly_core)
    CMDS=("$PYTHON_BIN $ROOT_DIR/data/pipeline/update_tushare.py --enable-enhanced --full-refresh-basics")
    ;;
  enhanced_weekly_fin)
    CMDS=("$PYTHON_BIN $ROOT_DIR/data/pipeline/update_tushare.py --enable-enhanced --full-refresh-basics" "$PYTHON_BIN $ROOT_DIR/scripts/data/check_tushare_gaps.py")
    ;;
  *)
    echo "❌ 不支持的任务组: $GROUP"
    exit 1
    ;;
esac

echo "📡 开始执行 Tushare 任务组: $GROUP，日志: $LOG_FILE"

echo "📅 日期: $(date '+%Y-%m-%d %A')" | tee -a "$LOG_FILE"

# 非交易日检测（简单工作日判断，Python 脚本内部会用 trade_cal 精确判断）
DOTW=$(date '+%u')  # 1=Mon ... 7=Sun
if (( DOTW > 5 )); then
    echo "⏭️  周末，预期行情数据为空" | tee -a "$LOG_FILE"
fi

for cmd in "${CMDS[@]}"; do
  echo "▶️ 执行: $cmd" | tee -a "$LOG_FILE"
  set +e
  export PYTHONPATH="$ROOT_DIR/..:$PYTHONPATH"
  timeout "$TIMEOUT_SECONDS" bash -lc "$cmd" >> "$LOG_FILE" 2>&1
  RC=$?
  set -e
  if [[ $RC -ne 0 ]]; then
    if [[ $RC -eq 124 ]]; then
      echo "⏰ 超时: $cmd" | tee -a "$LOG_FILE"
    else
      echo "❌ 失败: $cmd (rc=$RC)" | tee -a "$LOG_FILE"
    fi
    exit "$RC"
  fi
  echo "✅ 完成: $cmd" | tee -a "$LOG_FILE"
done

echo "🎉 任务组执行完成: $GROUP"
