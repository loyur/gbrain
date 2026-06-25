#!/bin/bash
# sync_stock_themes.sh — 每周从 tushare 同步概念题材 tags 到个股 wiki frontmatter
#
# 策略：默认用缓存幂等回填（秒级，稳定）；
#       缓存超过 7 天才触发 refresh（重拉 303 概念，约 4 分钟）。
#       强制 refresh：SYNC_THEMES_REFRESH=1
# 失败时非零退出，触发 feishu 告警（delivery.mode=errors）。
#
# Cron: 30 2 * * 1 @ Asia/Shanghai  (周一 02:30，错开周日 22:00 编译高峰)

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$WORKSPACE/logs"
LOG_FILE="$LOG_DIR/rainevo_sync_themes.log"
LOCK_ROOT="$WORKSPACE/.locks"
LOCK_PATH="$LOCK_ROOT/rainevo_sync_themes.lock"
CACHE_FILE="$WORKSPACE/state/rainevo/tushare_ths_members.json"
CACHE_MAX_AGE_DAYS=7

mkdir -p "$LOG_DIR" "$LOCK_ROOT"

# 日志轮转：保留 7 天或 50MB
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -size +50M -delete 2>/dev/null || true
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -mtime +7 -delete 2>/dev/null || true

# 单实例锁
if [ -e "$LOCK_PATH" ] && [ ! -d "$LOCK_PATH" ]; then
    rm -f "$LOCK_PATH"
fi
if ! mkdir "$LOCK_PATH" 2>/dev/null; then
    echo "[$(date -Iseconds)] sync_themes: skipped, another run is active" | tee -a "$LOG_FILE"
    exit 0
fi
trap 'rmdir "$LOCK_PATH" 2>/dev/null || true' EXIT

# 用带 tushare 的 python（cron 环境的系统 python3 无 tushare）；
# PYTHONPATH 让 rainevo 包可被 import（-m 模式需要）
PYTHON="${SYNC_THEMES_PYTHON:-$WORKSPACE/skills/SupremeFormless/venv/bin/python3}"
export PYTHONPATH="$WORKSPACE${PYTHONPATH:+:$PYTHONPATH}"

# 判断是否需要 refresh：缓存不存在 / 超过 CACHE_MAX_AGE_DAYS / 强制环境变量
REFRESH_FLAG=""
if [ "${SYNC_THEMES_REFRESH:-0}" = "1" ]; then
    REFRESH_FLAG="--refresh-cache"
    reason="forced (SYNC_THEMES_REFRESH=1)"
elif [ ! -f "$CACHE_FILE" ]; then
    REFRESH_FLAG="--refresh-cache"
    reason="cache missing"
else
    cache_age_days=$(( ($(date +%s) - $(stat -f %m "$CACHE_FILE")) / 86400 ))
    if [ "$cache_age_days" -ge "$CACHE_MAX_AGE_DAYS" ]; then
        REFRESH_FLAG="--refresh-cache"
        reason="cache ${cache_age_days}d old (>= ${CACHE_MAX_AGE_DAYS}d)"
    else
        reason="cache ${cache_age_days}d old (fresh, reuse)"
    fi
fi

echo "[$(date -Iseconds)] sync_themes: starting (apply ${REFRESH_FLAG:-<no-refresh>}, ${reason})" | tee -a "$LOG_FILE"
status=0

cd "$WORKSPACE"
if "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --apply $REFRESH_FLAG --json 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
    status=0
else
    exit_code=$?
    echo "[$(date -Iseconds)] sync_themes: FAILED (exit=$exit_code)" | tee -a "$LOG_FILE"
    status=1
fi

echo "[$(date -Iseconds)] sync_themes: done status=$status" | tee -a "$LOG_FILE"
exit "$status"

