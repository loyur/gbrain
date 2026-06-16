#!/bin/bash
# -*- coding: utf-8 -*-
# 14:00 轻量增量爬虫入口：默认跑 HTTP/API 增量源和东方财富 crawl4ai 新闻源，避开转发阶段。
set -euo pipefail
set -m

SUPREME_DIR="/Users/loyuruan/.hermes/skills/SupremeFormless"
VENV_PYTHON="/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python"
LOG_DIR="/Users/loyuruan/.hermes/logs/supremeformless/crawler_runs"
TS="${TS:-${BATCH_TIME:-$(date +%Y%m%d_%H%M%S)}}"
RUNNING_PIDS=()
SUMMARY_LABELS=()
SUMMARY_STATUSES=()
SUMMARY_DURATIONS=()
SUMMARY_LOGS=()
FAILURES=0

export PYTHONPATH="/Users/loyuruan/.hermes:${PYTHONPATH:-}"

# 预处理使用 27B（llama.cpp Qwen3.6 27B MTP，12B 已于 2026-06-16 下线）
export SF_CRAWLER_PREPROCESS_BACKEND=llama
export SF_CRAWLER_PREPROCESS_LLAMA_BASE_URL=http://127.0.0.1:18085/v1
export SF_CRAWLER_PREPROCESS_LLAMA_MODEL=qwen27b
export SF_CRAWLER_PREPROCESS_LLAMA_FALLBACK_TO_MINIMAX=0

mkdir -p "$LOG_DIR"

: "${CRAWLER_TIMEOUT_SEC:=180}"
: "${CRAWLER_BROWSER_TIMEOUT_SEC:=600}"
: "${ENABLE_CRAWL4AI_EASTMONEY:=1}"

resolve_timeout_cmd() {
    if command -v timeout >/dev/null 2>&1; then
        command -v timeout
        return 0
    fi
    if command -v gtimeout >/dev/null 2>&1; then
        command -v gtimeout
        return 0
    fi
    return 1
}

run_with_timeout() {
    local timeout_sec="$1"
    shift
    local timeout_cmd=""
    if timeout_cmd="$(resolve_timeout_cmd 2>/dev/null)"; then
        "$timeout_cmd" "$timeout_sec" "$@"
        return "$?"
    fi

    "$VENV_PYTHON" - "$timeout_sec" "$@" <<'PY'
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

timeout = int(sys.argv[1])
args = sys.argv[2:]
proc = subprocess.Popen(args, start_new_session=True)
try:
    raise SystemExit(proc.wait(timeout=timeout))
except subprocess.TimeoutExpired:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            raise SystemExit(124)
        time.sleep(0.2)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()
    raise SystemExit(124)
PY
}

cleanup_children() {
    local signal_name="${1:-TERM}"
    local exit_code="${2:-143}"
    trap - TERM INT EXIT
    echo ""
    echo "⚠️ run_lightweight.sh received $signal_name, cleaning ${#RUNNING_PIDS[@]} child job(s)..."
    for pid in "${RUNNING_PIDS[@]:-}"; do
        if kill -0 "$pid" 2>/dev/null; then
            kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    sleep 2
    for pid in "${RUNNING_PIDS[@]:-}"; do
        if kill -0 "$pid" 2>/dev/null; then
            kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
        fi
        wait "$pid" 2>/dev/null || true
    done
    exit "$exit_code"
}

on_exit() {
    local rc=$?
    if ((rc != 0 && ${#RUNNING_PIDS[@]} > 0)); then
        cleanup_children "EXIT" "$rc"
    fi
}

trap 'cleanup_children TERM 143' TERM
trap 'cleanup_children INT 130' INT
trap on_exit EXIT

record_summary() {
    local label="$1"
    local status="$2"
    local duration="$3"
    local logfile="$4"
    SUMMARY_LABELS+=("$label")
    SUMMARY_STATUSES+=("$status")
    SUMMARY_DURATIONS+=("$duration")
    SUMMARY_LOGS+=("$logfile")
}

print_summary() {
    echo ""
    echo "📊 轻量爬虫执行摘要"
    printf "%-20s %-10s %-10s %s\n" "crawler" "status" "duration" "log"
    printf "%-20s %-10s %-10s %s\n" "-------" "------" "--------" "---"
    local i
    for ((i = 0; i < ${#SUMMARY_LABELS[@]}; i++)); do
        printf "%-20s %-10s %-10ss %s\n" \
            "${SUMMARY_LABELS[$i]}" \
            "${SUMMARY_STATUSES[$i]}" \
            "${SUMMARY_DURATIONS[$i]}" \
            "${SUMMARY_LOGS[$i]}"
    done
}

run_one() {
    local label="$1"
    local script="$2"
    local logfile="$3"
    echo "=== [$label] $(date) ===" | tee "$logfile"
    set +e
    local timeout_sec="$CRAWLER_TIMEOUT_SEC"
    if [[ "$label" == "fxbaogao" ]]; then
        timeout_sec="$CRAWLER_BROWSER_TIMEOUT_SEC"
    fi
    run_with_timeout "$timeout_sec" "$VENV_PYTHON" "$script" 2>&1 | tee -a "$logfile"
    local rc=${PIPESTATUS[0]}
    set -e
    if ((rc == 124)); then
        echo "=== [$label] TIMEOUT after ${timeout_sec}s ===" | tee -a "$logfile"
    else
        echo "=== [$label] exit=$rc ===" | tee -a "$logfile"
    fi
    return "$rc"
}

run_group_limited() {
    local max_jobs="$1"
    shift
    set +u
    local pids=()
    local labels=()
    local logfiles=()
    local starts=()

    wait_oldest() {
        local pid="${pids[0]}"
        local label="${labels[0]}"
        local logfile="${logfiles[0]}"
        local started_at="${starts[0]}"
        local rc=0
        if wait "$pid"; then
            rc=0
        else
            rc=$?
        fi
        local duration=$(( $(date +%s) - started_at ))
        local status="ok"
        if ((rc != 0)); then
            status="exit=$rc"
            FAILURES=$((FAILURES + 1))
        fi
        record_summary "$label" "$status" "$duration" "$logfile"
        pids=("${pids[@]:1}")
        labels=("${labels[@]:1}")
        logfiles=("${logfiles[@]:1}")
        starts=("${starts[@]:1}")
        RUNNING_PIDS=("${pids[@]}")
    }

    while (($# >= 2)); do
        local label="$1"
        local script="$2"
        local logfile="$LOG_DIR/${label}_${TS}.log"
        shift 2

        run_one "$label" "$script" "$logfile" &
        pids+=("$!")
        labels+=("$label")
        logfiles+=("$logfile")
        starts+=("$(date +%s)")
        RUNNING_PIDS=("${pids[@]}")

        if ((${#pids[@]} >= max_jobs)); then
            wait_oldest
        fi
    done

    while ((${#pids[@]} > 0)); do
        wait_oldest
    done
    set -u
}

echo "⚡ 14:00 轻量爬虫入口 $(date)"
echo ""

run_group_limited 3 \
    "jiuyan"           "$SUPREME_DIR/data/crawlers/jiuyan_crawler.py" \
    "sina_finance"     "$SUPREME_DIR/data/crawlers/sina_finance_news_crawler.py" \
    "eastmoney_report" "$SUPREME_DIR/data/crawlers/eastmoney_report_crawler.py" \
    "fxbaogao"         "$SUPREME_DIR/data/crawlers/fxbaogao_crawler.py"

if [[ "$ENABLE_CRAWL4AI_EASTMONEY" == "1" ]]; then
    logfile="$LOG_DIR/crawl4ai_eastmoney_${TS}.log"
    start_ts="$(date +%s)"
    set +e
    echo "=== [crawl4ai_eastmoney] $(date) ===" | tee "$logfile"
    run_with_timeout "$CRAWLER_BROWSER_TIMEOUT_SEC" "$VENV_PYTHON" \
        "$SUPREME_DIR/data/crawlers/crawl4ai_crawler.py" \
        --sources eastmoney --limit-per-source "${CRAWL4AI_EASTMONEY_LIMIT:-20}" 2>&1 | tee -a "$logfile"
    rc=${PIPESTATUS[0]}
    set -e
    duration=$(( $(date +%s) - start_ts ))
    if ((rc == 124)); then
        echo "=== [crawl4ai_eastmoney] TIMEOUT after ${CRAWLER_BROWSER_TIMEOUT_SEC}s ===" | tee -a "$logfile"
    else
        echo "=== [crawl4ai_eastmoney] exit=$rc ===" | tee -a "$logfile"
    fi
    status="ok"
    if ((rc != 0)); then
        status="exit=$rc"
        FAILURES=$((FAILURES + 1))
    fi
    record_summary "crawl4ai_eastmoney" "$status" "$duration" "$logfile"
fi

print_summary

echo ""
if ((FAILURES > 0)); then
    echo "❌ 轻量爬虫完成但有 ${FAILURES} 个子任务失败 @ $(date)"
    exit 1
fi

echo "✅ 轻量爬虫完成 @ $(date)"
