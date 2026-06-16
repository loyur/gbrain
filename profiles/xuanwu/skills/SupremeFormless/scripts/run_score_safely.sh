#!/usr/bin/env bash
set -euo pipefail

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

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
WORKSPACE_ROOT="$(cd "$ROOT_DIR/../.." && pwd)"
export PYTHONPATH="$WORKSPACE_ROOT:$ROOT_DIR:$ROOT_DIR/..${PYTHONPATH:+:$PYTHONPATH}"
LOCK_DIR="$ROOT_DIR/run/locks"
LOG_DIR="$ROOT_DIR/logs/supremeformless"
LOCK_FILE="$LOCK_DIR/run_score_safely.lock"
TS="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/run_score_safely_${TS}.log"
TIMEOUT_SECONDS="${SCORE_TIMEOUT_SECONDS:-3600}"
FULL_CYCLE_SCRIPT="$ROOT_DIR/scripts/run_full_score_cycle.sh"

mkdir -p "$LOCK_DIR" "$LOG_DIR"

cleanup() {
  rm -f "$LOCK_FILE"
}
trap cleanup EXIT INT TERM

if [[ -f "$LOCK_FILE" ]]; then
  echo "⚠️ 检测到运行锁: $LOCK_FILE"
  echo "ℹ️ 若确认异常终止，请先执行 check_stale_locks.sh"
  exit 2
fi

echo "$$ $(date '+%F %T')" > "$LOCK_FILE"

echo "🐘 开始安全执行夜间全量评分调池，日志: $LOG_FILE"
set +e
if [[ ! -x "$FULL_CYCLE_SCRIPT" ]]; then
  echo "❌ full score cycle script not found or not executable: $FULL_CYCLE_SCRIPT"
  exit 127
fi
timeout "$TIMEOUT_SECONDS" "$FULL_CYCLE_SCRIPT" >> "$LOG_FILE" 2>&1
RC=$?
set -e

if [[ $RC -eq 0 ]]; then
  echo "✅ 夜间全量评分调池执行成功"
elif [[ $RC -eq 124 ]]; then
  echo "⏰ 执行超时（${TIMEOUT_SECONDS}s）"
else
  echo "❌ 执行失败，退出码: $RC"
fi

exit "$RC"
