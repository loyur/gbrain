#!/usr/bin/env bash
set -euo pipefail

# OpenClaw cron wrapper for SupremeFormless score & rebalance
# This script is invoked by openclaw cron job 'SupremeFormless-score-rebalance'

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
WORKSPACE_ROOT="$(cd "$ROOT_DIR/../.." && pwd)"
cd "$ROOT_DIR"

LOG_DIR="$WORKSPACE_ROOT/logs/supremeformless"
LOCK_DIR="$ROOT_DIR/run/locks"
LOCK_PATH="$LOCK_DIR/run_score_cron_wrapper.lock"
LOCK_TIMEOUT_MINUTES="${SCORE_LOCK_TIMEOUT_MINUTES:-180}"
LOCK_ACQUIRED=0
mkdir -p "$LOG_DIR" "$LOCK_DIR"

# Use date-based log file (same format as old crontab)
TS="$(date +%Y%m%d)"
LOG="$LOG_DIR/score_and_rebalance_${TS}.log"
PYTHON_BIN="${SUPREMEFORMLESS_PYTHON_BIN:-$ROOT_DIR/venv/bin/python}"
if [[ -z "${SUPREMEFORMLESS_PYTHON_BIN:-}" && ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi
PROJECT_PYTHONPATH="$WORKSPACE_ROOT:$ROOT_DIR:$ROOT_DIR/..${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH="$PROJECT_PYTHONPATH"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"
}

cleanup_lock() {
  if [[ "${LOCK_ACQUIRED:-0}" == "1" ]]; then
    rm -f "$LOCK_PATH/pid" 2>/dev/null || true
    rmdir "$LOCK_PATH" 2>/dev/null || true
  fi
}

cleanup_and_exit() {
  local rc="$1"
  cleanup_lock
  exit "$rc"
}

acquire_lock() {
  if mkdir "$LOCK_PATH" 2>/dev/null; then
    LOCK_ACQUIRED=1
    printf '%s %s\n' "$$" "$(date '+%F %T')" > "$LOCK_PATH/pid"
    return 0
  fi

  local lock_mtime now_ts elapsed_secs elapsed_mins
  lock_mtime="$(stat -f %m "$LOCK_PATH" 2>/dev/null || stat -c %Y "$LOCK_PATH" 2>/dev/null || echo 0)"
  now_ts="$(date +%s)"
  elapsed_secs=$((now_ts - lock_mtime))
  elapsed_mins=$((elapsed_secs / 60))

  if (( lock_mtime > 0 && elapsed_secs > LOCK_TIMEOUT_MINUTES * 60 )); then
    log "⚠️ 检测到过期评分锁 (${elapsed_mins} 分钟前创建)，自动清理后继续: $LOCK_PATH"
    rm -rf "$LOCK_PATH"
    if mkdir "$LOCK_PATH" 2>/dev/null; then
      LOCK_ACQUIRED=1
      printf '%s %s\n' "$$" "$(date '+%F %T')" > "$LOCK_PATH/pid"
      return 0
    fi
  fi

  log "⚠️ 评分调池任务已在运行，跳过本次执行: $LOCK_PATH"
  return 2
}

trap cleanup_lock EXIT
trap 'cleanup_and_exit 130' INT
trap 'cleanup_and_exit 143' TERM

if ! acquire_lock; then
  exit 2
fi

log "🐘 开始股票评分调池，日志: $LOG"

# 收盘后先刷新当日实际交易股票的 PnL 因子，再执行综合评分。
# compute_pnl_factor_daily 默认处理昨日；cron 固定 20:30 运行，应显式使用今日。
TRADE_DATE="${SCORE_TRADE_DATE:-$(date +%Y%m%d)}"
export SCORE_TRADE_DATE="$TRADE_DATE"
log "⏱️  compute_pnl_factor_daily 开始，date=${TRADE_DATE}"
if ! "$PYTHON_BIN" scoring/pnl/compute_pnl_factor_daily.py --date "$TRADE_DATE" >> "$LOG" 2>&1; then
  log "⚠️ PnL Factor 日更失败，继续执行综合评分"
fi
log "⏱️  compute_pnl_factor_daily 完成"

# 直接执行 Python 评分入口，使用项目内 Python 解释器
log "⏱️  scoring 开始"
"$PYTHON_BIN" -m scoring >> "$LOG" 2>&1
RC=$?
log "⏱️  scoring 完成，退出码: ${RC}"

if [[ "$RC" -eq 0 ]]; then
  log "✅ 评分调池执行完成"
else
  log "❌ 评分调池执行失败，退出码: ${RC}"
fi

log "⏱️  promote_recommend_to_live 开始"
"$PYTHON_BIN" -m scoring.pool.promote_recommend_to_live >> "$LOG" 2>&1 || log "⚠️ promote 执行异常（非阻断）"
log "⏱️  promote_recommend_to_live 完成"

echo "✅ 执行完成，退出码: ${RC}"
exit ${RC}
