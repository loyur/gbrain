#!/bin/bash
# sync_stock_themes.sh — 每周从 tushare 同步概念题材 tags 到个股 wiki frontmatter
#
# 策略（B+A 组合方案 / 2026-06-25 朱雀优化）：
#   - 拆分 refresh / apply 两个独立模式，不再在同一次运行中混合
#   - refresh: 只拉 tushare 概念成员，写 v2 envelope 缓存，不碰 wiki
#   - apply:   只读完整缓存回填 wiki frontmatter，永不访问 tushare
#   - both:    手动混合模式（refresh + apply 串行），不推荐 cron
#
# 模式控制：
#   SYNC_THEMES_MODE=apply   (默认，只回填 wiki)
#   SYNC_THEMES_MODE=refresh (只刷新缓存)
#   SYNC_THEMES_MODE=both    (手动，先 refresh 再 apply)
#
# Python 解释器：
#   SYNC_THEMES_PYTHON         优先
#   /opt/homebrew/bin/python3  默认（已验证可 import tushare）
#
# Cron:
#   - refresh: 周一 01:30 (早于 apply)
#   - apply:   周一 02:30 (现有 slot, rainevo-sync-stock-themes)

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$WORKSPACE/logs"
LOG_FILE="$LOG_DIR/rainevo_sync_themes.log"
LOCK_ROOT="$WORKSPACE/.locks"
LOCK_PATH="$LOCK_ROOT/rainevo_sync_themes.lock"
CACHE_FILE="$WORKSPACE/state/rainevo/tushare_ths_members.json"
STATE_DIR="$WORKSPACE/state/rainevo"

# ── 模式 ─────────────────────────────────────────────────────────────────
SYNC_THEMES_MODE="${SYNC_THEMES_MODE:-apply}"
case "$SYNC_THEMES_MODE" in
    apply|refresh|both) ;;
    *)
        echo "[$(date -Iseconds)] ERROR: 无效 SYNC_THEMES_MODE=$SYNC_THEMES_MODE (allow: apply|refresh|both)" | tee -a "$LOG_FILE"
        exit 2
        ;;
esac

mkdir -p "$LOG_DIR" "$LOCK_ROOT" "$STATE_DIR"

# 日志轮转：保留 7 天或 50MB
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -size +50M -delete 2>/dev/null || true
find "$LOG_DIR" -name "$(basename "$LOG_FILE")" -type f -mtime +7 -delete 2>/dev/null || true

# ── 清理过期 tmp ─────────────────────────────────────────────────────────
# 清理所有 tushare_ths_members.json.tmp.* 超过 1 小时的
find "$STATE_DIR" -name "tushare_ths_members.json.tmp.*" -type f -mmin +60 -delete 2>/dev/null || true
# 也清理旧版固定 .tmp（如果残留超过 1 小时）
find "$STATE_DIR" -name "tushare_ths_members.json.tmp" -type f -mmin +60 -delete 2>/dev/null || true

# ── Python 环境 ──────────────────────────────────────────────────────────
PYTHON="${SYNC_THEMES_PYTHON:-/opt/homebrew/bin/python3}"
export PYTHONPATH="$WORKSPACE${PYTHONPATH:+:$PYTHONPATH}"

# 预检：验证 Python 可运行 & tushare 可导入
if ! "$PYTHON" -c 'import tushare as ts; print(ts.__version__, ts.__file__)' >> "$LOG_FILE" 2>&1; then
    echo "[$(date -Iseconds)] ERROR: tushare import 失败 (PYTHON=$PYTHON)" | tee -a "$LOG_FILE"
    exit 1
fi

# ── 锁增强 ───────────────────────────────────────────────────────────────
MY_PID=$$
MY_STARTED=$(date -Iseconds)
MY_PYTHON=$("$PYTHON" -c 'import sys; print(sys.executable)')

_clean_lock() {
    rmdir "$LOCK_PATH" 2>/dev/null || true
}

# stale lock 检查
if [ -d "$LOCK_PATH" ]; then
    LOCK_PID=$(cat "$LOCK_PATH/pid" 2>/dev/null || echo "")
    LOCK_MTIME=$(stat -f %m "$LOCK_PATH" 2>/dev/null || echo 0)
    LOCK_AGE=$(( $(date +%s) - LOCK_MTIME ))

    if [ -n "$LOCK_PID" ]; then
        if kill -0 "$LOCK_PID" 2>/dev/null; then
            # 锁中 pid 仍在运行
            LOCK_OWNER=$(cat "$LOCK_PATH/started_at" 2>/dev/null || echo "unknown")
            echo "[$(date -Iseconds)] sync_themes: skipped, another run is active (pid=$LOCK_PID, started=$LOCK_OWNER)" | tee -a "$LOG_FILE"
            # 输出 owner 信息到日志以便追踪
            cat "$LOCK_PATH/pid" "$LOCK_PATH/started_at" "$LOCK_PATH/mode" "$LOCK_PATH/python" 2>/dev/null | \
                while IFS= read -r line; do echo "  lock_info: $line"; done | tee -a "$LOG_FILE"
            exit 0
        fi
    fi

    # pid 不存在 + 锁 mtime > 6h → stale lock，清理继续
    if [ "$LOCK_AGE" -gt $((6 * 3600)) ]; then
        echo "[$(date -Iseconds)] sync_themes: stale lock 清理 (age=${LOCK_AGE}s, pid=${LOCK_PID:-none})" | tee -a "$LOG_FILE"
        _clean_lock
    else
        echo "[$(date -Iseconds)] sync_themes: skipped, stale lock too young (age=${LOCK_AGE}s)" | tee -a "$LOG_FILE"
        exit 0
    fi
fi

# 获取锁
if ! mkdir "$LOCK_PATH" 2>/dev/null; then
    echo "[$(date -Iseconds)] sync_themes: skipped, another run is active (race)" | tee -a "$LOG_FILE"
    exit 0
fi

# 写入锁元信息
echo "$MY_PID" > "$LOCK_PATH/pid"
echo "$MY_STARTED" > "$LOCK_PATH/started_at"
echo "$SYNC_THEMES_MODE" > "$LOCK_PATH/mode"
echo "$MY_PYTHON" > "$LOCK_PATH/python"

# 清理锁的 EXIT trap（正常退出和 TERM/INT 都会执行）
CLEANUP_DONE=false
_cleanup() {
    $CLEANUP_DONE && return
    CLEANUP_DONE=true
    _clean_lock
}
trap '_cleanup' EXIT

# ── TERM/INT trap ───────────────────────────────────────────────────────
_trap_signal() {
    local sig=$1
    local elapsed=$(( $(date +%s) - $(stat -f %m "$LOCK_PATH" 2>/dev/null || echo 0) ))
    echo "[$(date -Iseconds)] sync_themes: 收到信号 SIG${sig} (运行 ${elapsed}s)" >&2
    echo "  PID=$$" >&2
    echo "  LOCK_PATH=$LOCK_PATH" >&2
    echo "  锁状态: $( [ -d "$LOCK_PATH" ] && echo 'active' || echo 'gone' )" >&2
    echo "  CACHE_FILE=$CACHE_FILE" >&2
    echo "  当前目录: $(pwd)" >&2
    # 检查 tmp 文件状态
    ls -la "$STATE_DIR"/tushare_ths_members.json.tmp.* 2>/dev/null | while IFS= read -r line; do
        echo "  tmp_file: $line" >&2
    done || true
    _cleanup
    exit 1
}
trap '_trap_signal TERM' TERM
trap '_trap_signal INT' INT

TMP_FILES_CLEANED=false
_clean_tmp() {
    $TMP_FILES_CLEANED && return
    TMP_FILES_CLEANED=true
    # 清理本次 tmp（pid 后缀）
    find "$STATE_DIR" -name "tushare_ths_members.json.tmp.${MY_PID}" -type f -delete 2>/dev/null || true
}
# 在正常 EXIT 路径上也清理 tmp（_cleanup 在 _trap_signal 中调用，这里额外挂到 EXIT）
trap '_clean_tmp; _cleanup' EXIT

# ── 模式处理 ─────────────────────────────────────────────────────────────
START_SEC=$(date +%s)

case "$SYNC_THEMES_MODE" in
    refresh)
        echo "[$(date -Iseconds)] sync_themes: 模式=refresh, 只刷新缓存" | tee -a "$LOG_FILE"
        cd "$WORKSPACE"
        status=0
        if "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --cache-only --refresh-cache --json 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
            status=0
        else
            exit_code=$?
            echo "[$(date -Iseconds)] sync_themes: refresh FAILED (exit=$exit_code)" | tee -a "$LOG_FILE"
            status=1
        fi
        ;;

    apply)
        echo "[$(date -Iseconds)] sync_themes: 模式=apply, 只回填 wiki (--no-refresh)" | tee -a "$LOG_FILE"

        # 检查缓存是否可用（兼容 v1）
        if "$PYTHON" -c "
import json
p = '$CACHE_FILE'
try:
    with open(p) as f:
        d = json.load(f)
except (FileNotFoundError, json.JSONDecodeError):
    exit(1)
if 'schema_version' in d:
    exit(0 if d.get('completed') and d.get('fetched_count', 0) == d.get('concept_total', 0) else 1)
else:
    # v1 格式，也接受
    exit(0 if len(d) > 0 else 1)
" 2>>"$LOG_FILE"; then
            CACHE_OK=0
        else
            CACHE_OK=1
        fi

        if [ "$CACHE_OK" != "0" ]; then
            echo "[$(date -Iseconds)] sync_themes: apply 跳过 — 缓存不存在或不完整 ($CACHE_FILE)" | tee -a "$LOG_FILE"
            echo "  apply 阶段永不访问 tushare；请先运行 refresh 模式" | tee -a "$LOG_FILE"
            # 不 exit 1，避免 cron 告警；但输出清晰
            status=0
        else
            cd "$WORKSPACE"
            status=0
            if "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --apply --no-refresh --json 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
                status=0
            else
                exit_code=$?
                echo "[$(date -Iseconds)] sync_themes: apply FAILED (exit=$exit_code)" | tee -a "$LOG_FILE"
                status=1
            fi
        fi
        ;;

    both)
        echo "[$(date -Iseconds)] sync_themes: 模式=both, refresh + apply 串行 (手动)" | tee -a "$LOG_FILE"
        cd "$WORKSPACE"
        status=0
        echo "--- refresh phase ---" | tee -a "$LOG_FILE"
        if "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --cache-only --refresh-cache --json 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
            echo "--- apply phase ---" | tee -a "$LOG_FILE"
            if "$PYTHON" -m skills.rainevo.wiki_manager sync-themes --apply --no-refresh --json 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
                status=0
            else
                exit_code=$?
                echo "[$(date -Iseconds)] sync_themes: both apply FAILED (exit=$exit_code)" | tee -a "$LOG_FILE"
                status=1
            fi
        else
            exit_code=$?
            echo "[$(date -Iseconds)] sync_themes: both refresh FAILED (exit=$exit_code)" | tee -a "$LOG_FILE"
            status=1
        fi
        ;;
esac

END_SEC=$(date +%s)
ELAPSED=$(( END_SEC - START_SEC ))
echo "[$(date -Iseconds)] sync_themes: done mode=$SYNC_THEMES_MODE status=$status elapsed=${ELAPSED}s" | tee -a "$LOG_FILE"
exit "$status"
