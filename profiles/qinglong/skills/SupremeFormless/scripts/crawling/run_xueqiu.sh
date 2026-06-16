#!/bin/bash
# -*- coding: utf-8 -*-
# 雪球情绪爬虫专用入口
# 由 run_all.sh 的内容爬虫批次后置调用，也可手动独立运行。
#
# 浏览器后端：CloakBrowser（pip install cloakbrowser），直接由 Python 启动，
# 不再需要 Chrome/CDP proxy 外部进程管理。
set -euo pipefail

SUPREME_DIR="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless"
VENV_PYTHON="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/venv/bin/python"
LOG_DIR="/Users/loyuruan/.hermes/workspace/logs/supremeformless/crawler_runs"
LOCK_DIR="$SUPREME_DIR/run/locks/xueqiu_sentiment.lock"
TS=$(date +%Y%m%d_%H%M%S)
LABEL="xueqiu"
LOGFILE="$LOG_DIR/${LABEL}_${TS}.log"

export PYTHONPATH="/Users/loyuruan/.hermes/workspace:${PYTHONPATH:-}"
mkdir -p "$LOG_DIR" "$(dirname "$LOCK_DIR")"

cleanup_lock() {
    rmdir "$LOCK_DIR" 2>/dev/null || true
}

cleanup_run() {
    cleanup_lock
}

available_memory_mb() {
    # Best-effort cross-platform memory probe. On macOS, free+speculative pages
    # are the closest cheap signal for memory immediately available to a new
    # browser renderer; inactive pages may require pressure to reclaim.
    if command -v vm_stat >/dev/null 2>&1; then
        vm_stat | awk '
            /page size of/ {
                gsub(/[^0-9]/, "", $8);
                page_size=$8;
            }
            /Pages free:/ {
                gsub(/\./, "", $3);
                free=$3;
            }
            /Pages speculative:/ {
                gsub(/\./, "", $3);
                speculative=$3;
            }
            END {
                if (page_size > 0) {
                    printf "%d\n", ((free + speculative) * page_size) / 1024 / 1024;
                }
            }'
        return
    fi

    if [[ -r /proc/meminfo ]]; then
        awk '/MemAvailable:/ {printf "%d\n", $2 / 1024}' /proc/meminfo
        return
    fi
}

run_xueqiu_crawler() {
    local script="$SUPREME_DIR/sentiment/xueqiu_sentiment.py"
    local min_free_mb="${XUEQIU_MIN_FREE_MB:-1024}"
    local cooldown_seconds="${XUEQIU_PRE_RUN_COOLDOWN_SECONDS:-60}"
    local random_sleep_max="${XUEQIU_RANDOM_SLEEP_MAX_SECONDS:-45}"

    echo "=== [$LABEL] $(date) ===" | tee "$LOGFILE"
    echo "[INFO] CloakBrowser crawler: min_free_mb=${min_free_mb}, cooldown_seconds=${cooldown_seconds}" | tee -a "$LOGFILE"

    if ! mkdir "$LOCK_DIR" 2>/dev/null; then
        echo "[WARN] Skip xueqiu crawler: lock exists at $LOCK_DIR" | tee -a "$LOGFILE"
        echo "=== [$LABEL] exit=0 skipped=locked ===" | tee -a "$LOGFILE"
        return 0
    fi
    trap cleanup_run EXIT INT TERM

    if [[ "$random_sleep_max" =~ ^[0-9]+$ ]] && (( random_sleep_max > 0 )); then
        local jitter=$(( RANDOM % (random_sleep_max + 1) ))
        if (( jitter > 0 )); then
            echo "[INFO] Random sleep ${jitter}s before crawler to avoid fixed schedule pattern" | tee -a "$LOGFILE"
            sleep "$jitter"
        fi
    fi

    if [[ "$cooldown_seconds" =~ ^[0-9]+$ ]] && (( cooldown_seconds > 0 )); then
        echo "[INFO] Waiting ${cooldown_seconds}s before crawler to let HTTP/PDF workers release memory" | tee -a "$LOGFILE"
        sleep "$cooldown_seconds"
    fi

    local free_mb=""
    free_mb="$(available_memory_mb || true)"
    if [[ -n "$free_mb" ]]; then
        echo "[INFO] Available memory before crawler: ${free_mb} MB" | tee -a "$LOGFILE"
        if [[ "$min_free_mb" =~ ^[0-9]+$ ]] && (( free_mb < min_free_mb )); then
            echo "[WARN] Skip xueqiu crawler: available memory ${free_mb} MB < threshold ${min_free_mb} MB" | tee -a "$LOGFILE"
            "$VENV_PYTHON" "$script" --skip-reason "low_memory:${free_mb}<${min_free_mb}" "$@" 2>&1 | tee -a "$LOGFILE" || true
            echo "=== [$LABEL] exit=0 skipped=low_memory ===" | tee -a "$LOGFILE"
            return 0
        fi
    else
        echo "[WARN] Unable to detect available memory; continue crawler" | tee -a "$LOGFILE"
    fi

    "$VENV_PYTHON" "$script" "$@" 2>&1 | tee -a "$LOGFILE"
    local rc=${PIPESTATUS[0]}
    echo "=== [$LABEL] exit=$rc ===" | tee -a "$LOGFILE"
    return $rc
}

echo "🏂 雪球情绪爬虫入口 $(date)"
echo ""

run_xueqiu_crawler "$@"

echo ""
echo "✅ 雪球情绪爬虫完成 @ $(date)"
