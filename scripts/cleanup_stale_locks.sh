#!/bin/bash
# cleanup_stale_locks.sh — 僵尸锁清理 + Gateway 健康检查
# 用途: 定期清理 hermes 运行态僵尸锁文件，防止网关空转/卡死
# 安装: 通过 cc-connect cron add --exec 注册为定时任务，建议每 2-3 小时运行一次

set -euo pipefail

DRY_RUN=false
case "${1:-}" in
    --dry-run) DRY_RUN=true ;;
    --help|-h) echo "Usage: $0 [--dry-run]" ; exit 0 ;;
esac

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
LOG_DIR="$HERMES_HOME/logs"
mkdir -p "$LOG_DIR" "$HERMES_HOME/tmp"
LOCK_LOG="$LOG_DIR/cleanup_stale_locks.log"
NOW=$(date '+%Y-%m-%d %H:%M:%S')

log() { echo "[$NOW] $*" | tee -a "$LOCK_LOG"; }
dry_rm() {
    if [ "$DRY_RUN" = true ]; then
        log "DRY-RUN: would remove $1"
    else
        rm -f "$1"
    fi
}

# ── 1. 清理 compact_session.lock（compaction 秒级完成，>4h 必为僵尸） ──
COMPACT_LOCK="$HERMES_HOME/tmp/compact_session.lock"
if [ -f "$COMPACT_LOCK" ]; then
    AGE_HOURS=$(perl -e 'print int((time - (stat $ARGV[0])[9]) / 3600)' "$COMPACT_LOCK" 2>/dev/null || echo 0)
    if [ "$AGE_HOURS" -gt 4 ]; then
        dry_rm "$COMPACT_LOCK"
        log "CLEANUP: compact_session.lock (age=${AGE_HOURS}h) — 僵尸锁已清理"
    fi
fi

# ── 2. 清理 agent session .jsonl.lock 僵尸锁 ──
# 规则：对应 session jsonl 文件超过 2 小时未修改，且无进程持有该锁
SESSION_LOCK_MAX_AGE_HOURS=2
for lockfile in "$HERMES_HOME"/agents/*/sessions/*.jsonl.lock; do
    [ -f "$lockfile" ] || continue
    session_file="${lockfile%.lock}"
    if [ ! -f "$session_file" ]; then
        dry_rm "$lockfile"
        log "CLEANUP: $lockfile — session 文件不存在，锁已清理"
        continue
    fi
    AGE_HOURS=$(perl -e 'print int((time - (stat $ARGV[0])[9]) / 3600)' "$session_file" 2>/dev/null || echo 0)
    if [ "$AGE_HOURS" -gt "$SESSION_LOCK_MAX_AGE_HOURS" ]; then
        # 确认没有进程持有该锁（lsof 可能较慢，先做时间判断）
        if ! lsof "$lockfile" >/dev/null 2>&1; then
            dry_rm "$lockfile"
            log "CLEANUP: $lockfile — session ${AGE_HOURS}h 未修改且无进程持有，僵尸锁已清理"
        else
            log "SKIP: $lockfile — session 虽 ${AGE_HOURS}h 未修改但被进程持有，保留"
        fi
    fi
done

# ── 3. 清理 run/locks 下的 model 锁 ──
for lockfile in "$HERMES_HOME"/workspace/run/locks/*.lock; do
    [ -f "$lockfile" ] || continue
    AGE_HOURS=$(perl -e 'print int((time - (stat $ARGV[0])[9]) / 3600)' "$lockfile" 2>/dev/null || echo 0)
    if [ "$AGE_HOURS" -gt 4 ]; then
        lockname=$(basename "$lockfile" .lock)
        # 检查对应的模型进程是否还活着
        if ! pgrep -f "$lockname" >/dev/null 2>&1; then
            dry_rm "$lockfile"
            log "CLEANUP: $lockfile — 对应进程不存在，僵尸锁已清理"
        fi
    fi
done

# ── 4. 清理 state/rainevo .fusion_write.lock ──
FUSION_LOCK="$HERMES_HOME/state/rainevo/.fusion_write.lock"
if [ -f "$FUSION_LOCK" ]; then
    AGE_HOURS=$(perl -e 'print int((time - (stat $ARGV[0])[9]) / 3600)' "$FUSION_LOCK" 2>/dev/null || echo 0)
    if [ "$AGE_HOURS" -gt 4 ]; then
        dry_rm "$FUSION_LOCK"
        log "CLEANUP: fusion_write.lock (age=${AGE_HOURS}h) — 僵尸锁已清理"
    fi
fi

# ── 5. Gateway 健康检查：CPU > 95% 持续 > 60 分钟则告警 ──
GATEWAY_PID=$(pgrep -f "hermes.*gateway" | head -1)
if [ -n "$GATEWAY_PID" ]; then
    CPU_PCT=$(ps -p "$GATEWAY_PID" -o %cpu= 2>/dev/null | tr -d ' ' | sed 's/\..*//')
    ALERT_FILE="$HERMES_HOME/tmp/.gateway_cpu_alert"
    if [ -n "$CPU_PCT" ] && [ "$CPU_PCT" -gt 95 ] 2>/dev/null; then
        # 检查是否已记录过持续告警
        if [ -f "$ALERT_FILE" ]; then
            FIRST_ALERT=$(stat -f %m "$ALERT_FILE" 2>/dev/null || echo 0)
            ALERT_MINUTES=$(( ($(date +%s) - FIRST_ALERT) / 60 ))
            if [ "$ALERT_MINUTES" -gt 60 ]; then
                log "ALERT: Gateway PID=$GATEWAY_PID CPU=${CPU_PCT}% 持续 ${ALERT_MINUTES} 分钟，建议重启"
            fi
        else
            if [ "$DRY_RUN" = true ]; then
                log "DRY-RUN: would touch $ALERT_FILE"
            else
                touch "$ALERT_FILE"
            fi
            log "WARN: Gateway PID=$GATEWAY_PID CPU=${CPU_PCT}% 首次告警，若持续 >60min 将建议重启"
        fi
    else
        dry_rm "$ALERT_FILE"  # CPU 恢复正常，清除告警
    fi
fi
