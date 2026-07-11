#!/bin/bash
# -*- coding: utf-8 -*-
# 内容爬虫统一入口
# 所有 crawl cron 均通过此脚本执行，由 xiangyu agent 调度
set -euo pipefail
set -m

LOCKFILE="/tmp/hermes_crawler_all.lock"
LOCKDIR=""
LOCK_STALE_SECONDS="${CRAWLER_LOCK_STALE_SECONDS:-2700}"
LOCK_WAIT_AFTER_STALE_SECONDS="${CRAWLER_LOCK_WAIT_AFTER_STALE_SECONDS:-10}"
LOCK_ACQUIRED_WITH_FLOCK=0

if [[ ! "$LOCK_STALE_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "invalid CRAWLER_LOCK_STALE_SECONDS=$LOCK_STALE_SECONDS, fallback to 2700"
    LOCK_STALE_SECONDS=2700
fi

if [[ ! "$LOCK_WAIT_AFTER_STALE_SECONDS" =~ ^[0-9]+$ ]]; then
    echo "invalid CRAWLER_LOCK_WAIT_AFTER_STALE_SECONDS=$LOCK_WAIT_AFTER_STALE_SECONDS, fallback to 10"
    LOCK_WAIT_AFTER_STALE_SECONDS=10
fi

stat_mtime_epoch() {
    stat -f %m "$1" 2>/dev/null || stat -c %Y "$1" 2>/dev/null
}

lock_age_seconds() {
    local lock_path="$1"
    local now mtime
    now="$(date +%s)"
    mtime="$(stat_mtime_epoch "$lock_path" 2>/dev/null || echo "$now")"
    echo $((now - mtime))
}

read_lock_pid_file() {
    local lock_path="$1"
    local pid=""
    [[ -f "$lock_path" ]] || return 1
    pid="$(awk -F= '$1 == "pid" {print $2; exit}' "$lock_path" 2>/dev/null || true)"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    printf "%s\n" "$pid"
}

lock_pid_is_alive() {
    local pid=""
    pid="$(read_lockdir_pid "$1" 2>/dev/null)" || return 1
    kill -0 "$pid" 2>/dev/null
}

read_lockdir_pid() {
    local lockdir="$1"
    local pid_file="$lockdir/pid"
    local pid=""
    [[ -f "$pid_file" ]] || return 1
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    printf "%s\n" "$pid"
}

pid_is_alive() {
    local pid="$1"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    kill -0 "$pid" 2>/dev/null
}

pid_command() {
    local pid="$1"
    ps -p "$pid" -o command= 2>/dev/null || true
}

pid_looks_like_crawler_owner() {
    local pid="$1"
    local command_line=""
    command_line="$(pid_command "$pid")"
    [[ "$command_line" == *"run_all.sh"* || "$command_line" == *"SupremeFormless/scripts/crawling"* ]]
}

lock_holder_pids() {
    local pid=""
    {
        if pid="$(read_lock_pid_file "$LOCKFILE" 2>/dev/null)"; then
            printf "%s\n" "$pid"
        fi
        if command -v lsof >/dev/null 2>&1; then
            lsof -t "$LOCKFILE" 2>/dev/null || true
        fi
    } | awk '!seen[$0]++'
}

write_flock_metadata() {
    {
        printf "pid=%s\n" "$$"
        printf "started_epoch=%s\n" "$(date +%s)"
        printf "started_at=%s\n" "$(date '+%Y-%m-%dT%H:%M:%S%z')"
        printf "script=%s\n" "$0"
    } > "$LOCKFILE"
}

clear_flock_metadata() {
    {
        printf "released_by=%s\n" "$$"
        printf "released_at=%s\n" "$(date '+%Y-%m-%dT%H:%M:%S%z')"
    } > "$LOCKFILE" 2>/dev/null || true
}

terminate_stale_lock_holders() {
    local pids=("$@")
    local pid
    for pid in "${pids[@]:-}"; do
        if [[ "$pid" == "$$" ]]; then
            continue
        fi
        if pid_is_alive "$pid"; then
            if ! pid_looks_like_crawler_owner "$pid"; then
                echo "stale crawler lock holder pid=$pid does not look like run_all.sh; skip termination"
                continue
            fi
            echo "stale crawler lock holder detected: pid=$pid, sending TERM"
            kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    sleep 2
    for pid in "${pids[@]:-}"; do
        if [[ "$pid" == "$$" ]]; then
            continue
        fi
        if pid_is_alive "$pid"; then
            if ! pid_looks_like_crawler_owner "$pid"; then
                continue
            fi
            echo "stale crawler lock holder still alive: pid=$pid, sending KILL"
            kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
        fi
    done
}

acquire_flock() {
    local age
    local holder_pids=()
    local pid

    [[ -e "$LOCKFILE" ]] || : > "$LOCKFILE"
    exec 9<>"$LOCKFILE"
    if flock -n 9; then
        LOCK_ACQUIRED_WITH_FLOCK=1
        write_flock_metadata
        return 0
    fi

    age="$(lock_age_seconds "$LOCKFILE")"
    if ((age <= LOCK_STALE_SECONDS)); then
        echo "crawler already running, skip (lock_age=${age}s, stale_after=${LOCK_STALE_SECONDS}s)"
        return 1
    fi

    while IFS= read -r pid; do
        [[ -n "$pid" ]] && holder_pids+=("$pid")
    done < <(lock_holder_pids)
    echo "stale crawler flock detected: $LOCKFILE age=${age}s exceeds ${LOCK_STALE_SECONDS}s"
    if ((${#holder_pids[@]} > 0)); then
        terminate_stale_lock_holders "${holder_pids[@]}"
    else
        echo "stale crawler lock has no discoverable holder; retrying flock for ${LOCK_WAIT_AFTER_STALE_SECONDS}s"
    fi

    if flock -w "$LOCK_WAIT_AFTER_STALE_SECONDS" 9; then
        LOCK_ACQUIRED_WITH_FLOCK=1
        write_flock_metadata
        return 0
    fi

    echo "crawler already running, skip (stale lock could not be released)"
    return 1
}

lock_is_stale() {
    local lockdir="$1"
    local age
    age="$(lock_age_seconds "$lockdir")"
    ((age > LOCK_STALE_SECONDS))
}

remove_stale_lock() {
    local lockdir="$1"
    if [[ "$lockdir" == "${LOCKFILE}.d" && -d "$lockdir" ]]; then
        rm -rf -- "$lockdir"
    fi
}

if command -v flock >/dev/null 2>&1; then
    acquire_flock || exit 0
else
    LOCKDIR="${LOCKFILE}.d"
    if ! mkdir "$LOCKDIR" 2>/dev/null; then
        if lock_is_stale "$LOCKDIR"; then
            stale_pid=""
            if stale_pid="$(read_lockdir_pid "$LOCKDIR" 2>/dev/null)" && pid_is_alive "$stale_pid"; then
                echo "stale crawler lockdir detected: $LOCKDIR older than ${LOCK_STALE_SECONDS}s, cleaning pid=$stale_pid"
                terminate_stale_lock_holders "$stale_pid"
            else
                echo "stale crawler lockdir detected: $LOCKDIR older than ${LOCK_STALE_SECONDS}s and pid is not alive, removing"
            fi
            remove_stale_lock "$LOCKDIR"
        fi
        if ! mkdir "$LOCKDIR" 2>/dev/null; then
            echo "crawler already running, skip"
            exit 0
        fi
    fi
    printf "%s\n" "$$" > "$LOCKDIR/pid"
    date '+%Y-%m-%dT%H:%M:%S%z' > "$LOCKDIR/created_at"
fi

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

# ── 加载 .env 补齐 API keys ──────────────────────────────────────────
# cron wrapper 用 /bin/zsh -lc（非交互 login shell），不读 .zshrc，所以 $GLM_API_KEY
# 等可能为空。这里从 workspace .env 文件补齐，确保 preprocess remote backend 能拿到 key。
# 仅在变量未设时注入，不覆盖已有环境（cron wrapper 显式 export 的优先）。
if [[ -z "${GLM_API_KEY:-}" && -f /Users/loyuruan/.hermes/.env ]]; then
    while IFS='=' read -r _ek _ev; do
        case "$_ek" in
            GLM_API_KEY|GLM_BASE_URL|DEEPSEEK_API_KEY|DEEPSEEK_BASE_URL|XUNFEI_API_KEY)
                [[ -z "${!_ek:-}" ]] && export "$_ek=$_ev"
                ;;
        esac
    done < /Users/loyuruan/.hermes/.env
fi

# 预处理 backend：remote（GLM-5-turbo via open.bigmodel.cn）。
# llama（本地 Ollama qwen27b）已于 2026-06-29 退役为默认：每次调用返回空非 JSON 响应，
# 等到 ~45s timeout 才判失败并写空字段。这里 export 与 llm_preprocess.py 代码默认值保持一致，
# 避免手动跑 run_all.sh（未设 SF_CRAWLER_PREPROCESS_ENABLED=0）时回退到不可用的 llama。
# remote 的 base_url/api_key/model 默认值由 llm_preprocess.py 从 GLM_BASE_URL/GLM_API_KEY 读取。
export SF_CRAWLER_PREPROCESS_BACKEND=remote

# Post-crawl content cleanup（3B 模型清洗，由 post-crawl-cleanup-3b-*.sh cron 触发）
export SF_CLEANUP_3B_MODEL=qwen2.5-3b-clean
export SF_CLEANUP_3B_BASE_URL=http://127.0.0.1:11434/v1
export SF_CLEANUP_3B_TIMEOUT=60

# 金斧头入库后自动补预处理开关（默认关闭）
# JINFUTOU_AUTO_BACKFILL_PREPROCESS=1  入库成功后自动触发 backfill-preprocess
# JINFUTOU_AUTO_BACKFILL_LIMIT=500      每次补跑最大条数
# JINFUTOU_AUTO_BACKFILL_BLOCK_ON_FAIL=0 补跑失败是否阻断主任务退出码
# 离峰补预处理已由 crawl-07-jinfutou-backfill 独立承担，常规 crawl 窗口
# 默认只完成抓取入库，避免预处理拖满 900s 子任务超时。
if [[ "${CRAWLER_DISABLE_BACKFILL_FOR_MORNING:-0}" == "1" ]]; then
    JINFUTOU_AUTO_BACKFILL_PREPROCESS=0
    echo "⏭️  CRAWLER_DISABLE_BACKFILL_FOR_MORNING=1, 金斧头 backfill-preprocess 已剥离"
else
    : "${JINFUTOU_AUTO_BACKFILL_PREPROCESS:=0}"
fi
: "${JINFUTOU_AUTO_BACKFILL_LIMIT:=500}"
: "${JINFUTOU_AUTO_BACKFILL_BLOCK_ON_FAIL:=0}"
export JINFUTOU_AUTO_BACKFILL_PREPROCESS
export JINFUTOU_AUTO_BACKFILL_LIMIT
export JINFUTOU_AUTO_BACKFILL_BLOCK_ON_FAIL

mkdir -p "$LOG_DIR"

# ── 爬虫源频率控制 ──
: "${CRAWLER_SOURCES:=zsxq jiuyan sina_finance eastmoney_report eastmoney_news fxbaogao jinfutou_zsxq}"
: "${RUN_XUEQIU_STAGE:=1}"
: "${CRAWLER_TIMEOUT_JINFUTOU_ZSXQ_SEC:=900}"
: "${ZSXQ_ATTACHMENT_AUDIO_MODE:=skip}"
: "${CRAWLER_TIMEOUT_SEC:=180}"
: "${CRAWLER_TIMEOUT_ZSXQ_SEC:=420}"
: "${CRAWLER_TIMEOUT_JIUYAN_SEC:=600}"
: "${CRAWLER_TIMEOUT_EASTMONEY_REPORT_SEC:=300}"
: "${CRAWLER_TIMEOUT_FXBAOGAO_SEC:=900}"
: "${CRAWLER_BROWSER_TIMEOUT_SEC:=300}"
: "${CRAWLER_SHELL_TIMEOUT_SEC:=600}"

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

# Source-to-script mapping (bash 3.2 compatible, no associative array)
source_to_script() {
    case "$1" in
        zsxq)             echo "$SUPREME_DIR/data/crawlers/zsxq_cli_crawler.py" ;;
        jiuyan)           echo "$SUPREME_DIR/data/crawlers/jiuyan_crawler.py" ;;
        sina_finance)     echo "$SUPREME_DIR/data/crawlers/sina_finance_news_crawler.py" ;;
        eastmoney_report) echo "$SUPREME_DIR/data/crawlers/eastmoney_report_crawler.py" ;;
        eastmoney_news)   echo "$SUPREME_DIR/data/crawlers/eastmoney_news_crawler.py" ;;
        fxbaogao)         echo "$SUPREME_DIR/data/crawlers/fxbaogao_crawler.py" ;;
        jinfutou_zsxq)    echo "$SUPREME_DIR/data/crawlers/zsxq_jinfutou_browser_crawler.py" ;;
        *)                return 1 ;;
    esac
}

source_timeout() {
    case "$1" in
        zsxq)             echo "$CRAWLER_TIMEOUT_ZSXQ_SEC" ;;
        jiuyan)           echo "$CRAWLER_TIMEOUT_JIUYAN_SEC" ;;
        eastmoney_report) echo "$CRAWLER_TIMEOUT_EASTMONEY_REPORT_SEC" ;;
        eastmoney_news)   echo "$CRAWLER_BROWSER_TIMEOUT_SEC" ;;
        fxbaogao)         echo "$CRAWLER_TIMEOUT_FXBAOGAO_SEC" ;;
        jinfutou_zsxq)    echo "$CRAWLER_TIMEOUT_JINFUTOU_ZSXQ_SEC" ;;
        *)                echo "$CRAWLER_TIMEOUT_SEC" ;;
    esac
}

classify_log_status() {
    local logfile="$1"
    if [[ -f "$logfile" ]] && grep -Eq "API_403_熔断|SSR list page .*FAILED|fallback failed|未登录或登录态过期|BadStatusLine|HTTP 429|操作过于频繁|TIMEOUT after|DATABASE_URL not set|Feishu send failed|tenant_access_token|failed to send summary via hermes" "$logfile"; then
        echo "degraded"
        return 0
    fi
    echo "ok"
}

release_lock() {
    if [[ "${LOCK_ACQUIRED_WITH_FLOCK:-0}" == "1" ]]; then
        clear_flock_metadata
    fi
    if [[ -n "${LOCKDIR:-}" && -d "$LOCKDIR" ]]; then
        rm -f "$LOCKDIR/pid" "$LOCKDIR/created_at" 2>/dev/null || true
        rmdir "$LOCKDIR" 2>/dev/null || true
    fi
}

cleanup_children() {
    local signal_name="${1:-TERM}"
    local exit_code="${2:-143}"
    trap - TERM INT HUP QUIT EXIT
    echo ""
    echo "⚠️ run_all.sh received $signal_name, cleaning ${#RUNNING_PIDS[@]} child job(s)..."

    # ── 紧急摘要：在 kill 子进程之前输出 ──
    local completed=""
    local failed=""
    local i
    for ((i = 0; i < ${#SUMMARY_LABELS[@]}; i++)); do
        local s="${SUMMARY_STATUSES[$i]}"
        if [[ "$s" == "ok" || "$s" == "skipped" || "$s" == "degraded" ]]; then
            completed="${completed}${SUMMARY_LABELS[$i]},"
        else
            failed="${failed}${SUMMARY_LABELS[$i]},"
        fi
    done
    # 还在 RUNNING_PIDS 中的标记为 failed（因信号中断）
    completed="${completed%,}"
    failed="${failed%,}"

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
    release_lock
    exit "$exit_code"
}

on_exit() {
    local rc=$?
    if ((rc != 0 && ${#RUNNING_PIDS[@]} > 0)); then
        cleanup_children "EXIT" "$rc"
    fi
    release_lock
}

trap 'cleanup_children TERM 143' TERM
trap 'cleanup_children INT 130' INT
trap 'cleanup_children HUP 129' HUP
trap 'cleanup_children QUIT 131' QUIT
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
    echo "📊 爬虫执行摘要"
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
    local timeout_sec
    timeout_sec="$(source_timeout "$label")"
    run_with_timeout "$timeout_sec" "$VENV_PYTHON" "$script" 2>&1 | tee -a "$logfile"
    local rc=${PIPESTATUS[0]}
    set -e
    # timeout exit code 124 = command timed out, 125 = timeout itself failed, 126-127 = command problem
    if ((rc == 124)); then
        echo "=== [$label] TIMEOUT after ${timeout_sec}s ===" | tee -a "$logfile"
    else
        echo "=== [$label] exit=$rc ===" | tee -a "$logfile"
    fi
    return "$rc"
}

run_shell_one_recorded() {
    local label="$1"
    local script="$2"
    local logfile="$LOG_DIR/${label}_${TS}.log"
    local started_at
    local rc=0
    started_at="$(date +%s)"

    echo "=== [$label] $(date) ===" | tee "$logfile"
    set +e
    run_with_timeout "$CRAWLER_SHELL_TIMEOUT_SEC" /bin/bash "$script" 2>&1 | tee -a "$logfile"
    rc=${PIPESTATUS[0]}
    set -e
    if ((rc == 124)); then
        echo "=== [$label] TIMEOUT after ${CRAWLER_SHELL_TIMEOUT_SEC}s ===" | tee -a "$logfile"
    else
        echo "=== [$label] exit=$rc ===" | tee -a "$logfile"
    fi

    local duration=$(( $(date +%s) - started_at ))
    local status="ok"
    if ((rc != 0)); then
        status="$(classify_log_status "$logfile")"
        if [[ "$status" != "degraded" ]]; then
            status="exit=$rc"
            FAILURES=$((FAILURES + 1))
        fi
    else
        status="$(classify_log_status "$logfile")"
    fi
    record_summary "$label" "$status" "$duration" "$logfile"
}

should_run_xueqiu_stage() {
    local batch_time="$TS"
    local day_of_week
    local hhmm
    local batch_fields

    if batch_fields="$(parse_xueqiu_batch_time "$batch_time")"; then
        read -r day_of_week hhmm <<<"$batch_fields"
    else
        day_of_week="$(date +%u)"
        hhmm="$(date +%H%M)"
    fi

    # Preserve the old standalone cadence after merging Xueqiu into run_all:
    # workdays around the noon and evening content crawler slots.
    if ((day_of_week > 5)); then
        return 1
    fi
    if ((10#$hhmm >= 1130 && 10#$hhmm <= 1159)); then
        return 0
    fi
    if ((10#$hhmm >= 2000 && 10#$hhmm <= 2029)); then
        return 0
    fi
    return 1
}

parse_xueqiu_batch_time() {
    local batch_time="$1"
    "$VENV_PYTHON" - "$batch_time" <<'PY'
from __future__ import annotations

import re
import sys
from datetime import datetime

value = sys.argv[1].strip()
formats = (
    "%Y%m%d_%H%M%S",
    "%Y%m%d_%H%M",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
)

for fmt in formats:
    try:
        dt = datetime.strptime(value, fmt)
        print(f"{dt.isoweekday()} {dt:%H%M}")
        raise SystemExit(0)
    except ValueError:
        pass

match = re.search(r"(?P<date>\d{8})[_-]?(?P<hour>\d{2})(?P<minute>\d{2})", value)
if match:
    try:
        dt = datetime.strptime(match.group("date"), "%Y%m%d")
        print(f"{dt.isoweekday()} {match.group('hour')}{match.group('minute')}")
        raise SystemExit(0)
    except ValueError:
        pass

raise SystemExit(1)
PY
}

update_xueqiu_skip_status() {
    local skip_reason="$1"
    local note="$2"

    if "$VENV_PYTHON" - "$skip_reason" "$note" <<'PY'
from __future__ import annotations

import sys

from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status

update_crawler_status(
    "xueqiu_sentiment",
    "skipped",
    items_crawled=0,
    note=f"{sys.argv[1]}: {sys.argv[2]}",
)
PY
    then
        return 0
    fi
    return 1
}

run_xueqiu_stage() {
    local label="xueqiu"
    local logfile="$LOG_DIR/${label}_${TS}.log"
    local started_at
    started_at="$(date +%s)"

    if should_run_xueqiu_stage; then
        run_shell_one_recorded "$label" "$SUPREME_DIR/scripts/crawling/run_xueqiu.sh"
        return
    fi

    local skip_note="batch_time=$TS"
    echo "=== [$label] $(date) skipped=slot_not_due $skip_note ===" | tee "$logfile"
    if ! update_xueqiu_skip_status "slot_not_due" "$skip_note" 2>&1 | tee -a "$logfile"; then
        echo "=== [$label] crawler-status update failed for slot_not_due ===" | tee -a "$logfile"
    fi
    record_summary "$label" "skipped" "$(( $(date +%s) - started_at ))" "$logfile"
}

run_weibo_stage() {
    # 微博个股散户情绪扫描（opencli weibo search，依赖 browser bridge 登录态）
    # 与雪球同步触发，opencli 串行调用避免浏览器会话冲突
    local label="weibo_sentiment"
    local logfile="$LOG_DIR/${label}_${TS}.log"
    echo "=== [$label] $(date) ===" | tee "$logfile"

    if ! command -v opencli &>/dev/null; then
        echo "⏭️  opencli 未安装，跳过微博情绪扫描" | tee -a "$logfile"
        record_summary "$label" "skipped" 0 "$logfile"
        return
    fi

    run_with_timeout 300 "$VENV_PYTHON" -m sentiment.weibo_sentiment 2>&1 | tee -a "$logfile"
    local rc=${PIPESTATUS[0]}
    if (( rc == 0 )); then
        record_summary "$label" "ok" 0 "$logfile"
    else
        record_summary "$label" "failed" 0 "$logfile"
    fi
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
            status="$(classify_log_status "$logfile")"
            if [[ "$status" != "degraded" ]]; then
                status="exit=$rc"
                FAILURES=$((FAILURES + 1))
            fi
        else
            status="$(classify_log_status "$logfile")"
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


echo "🔥 统一爬虫入口 $(date)"
echo ""

# 知识星球爬虫默认使用 MCP API Key（内置），无需额外认证
# 如需使用 HTTP API，请设置环境变量 ZSXQ_ACCESS_TOKEN 并加 --use-http 参数

# HTTP/API 爬虫并行但限流，避免跑满串行耗时过长，也避免同时触发反爬。
# Build group args from CRAWLER_SOURCES. The explicit "none" sentinel is used
# by xueqiu-only windows so an empty env var does not fall back to all sources.
GROUP_ARGS=()
if [[ "$CRAWLER_SOURCES" == "none" ]]; then
    echo "⏭️  CRAWLER_SOURCES=none, skipping HTTP/API group"
else
    for src in $CRAWLER_SOURCES; do
        script="$(source_to_script "$src")" || { echo "⚠️  Unknown crawler source: $src, skipping"; continue; }
        GROUP_ARGS+=("$src" "$script")
    done
fi

if ((${#GROUP_ARGS[@]} > 0)); then
    run_group_limited 3 "${GROUP_ARGS[@]}"
elif [[ "$CRAWLER_SOURCES" != "none" ]]; then
    echo "⚠️  No valid CRAWLER_SOURCES specified, skipping HTTP/API group"
fi

# CDP/browser crawler stage. Keep it after HTTP/PDF workers so Chrome does not
# contend with the high-throughput content crawlers.
if [[ "$RUN_XUEQIU_STAGE" == "1" ]]; then
    run_xueqiu_stage
    run_weibo_stage
else
    echo "⏭️  RUN_XUEQIU_STAGE=$RUN_XUEQIU_STAGE, skipping xueqiu stage"
fi

print_summary

# ── Post-crawl: quick cached-PDF enrichment pass (best-effort, non-blocking) ──
# The 16:30 cron runs the full batch; this lightweight pass ensures that
# rows downloaded during the current crawl get enriched without waiting for 16:30.
# run_jych_attachment_ingest.py also runs cached enrichment for its pipeline.
enricher_logfile="$LOG_DIR/report_fulltext_enricher_${TS}.log"
echo ""
echo "🔧 report_fulltext_enricher --mode cached $(date)" | tee "$enricher_logfile"
set +e
run_with_timeout 120 "$VENV_PYTHON" "/Users/loyuruan/.hermes/scripts/report_fulltext_enricher.py" \
    --eastmoney-limit 20 --min-content-chars 100 --mode cached \
    2>&1 | tee -a "$enricher_logfile"
enricher_rc=${PIPESTATUS[0]}
set -e
if ((enricher_rc != 0)); then
    echo "⚠️ report_fulltext_enricher (cached) exit=$enricher_rc (non-blocking, 16:30 cron will retry)" | tee -a "$enricher_logfile"
fi

# ── Post-crawl: batch preprocess (DISABLED 2026-06-25) ──
# 主公决定取消入库前 LLM 预处理，改由 Wiki 编译任务直接处理。
# 分类路由改为依赖关键词规则 + stock_codes 兜底（classify_finance_category fallback）。
# 恢复预处理设环境变量 SF_RESUME_PREPROCESS=1，并取消下方 guard 注释。
# 原逻辑：仅当 SF_CRAWLER_PREPROCESS_ENABLED=0 时跑 preprocess_batch.py（xunfei，100条/10分钟）
if [[ "${SF_RESUME_PREPROCESS:-0}" == "1" && "${SF_CRAWLER_PREPROCESS_ENABLED:-1}" == "0" ]]; then
    preprocess_logfile="$LOG_DIR/preprocess_batch_${TS}.log"
    echo ""
    echo "🧠 preprocess_batch $(date)" | tee "$preprocess_logfile"
    set +e
    run_with_timeout 600 "$VENV_PYTHON" "$SUPREME_DIR/scripts/crawling/preprocess_batch.py" \
        --max-items 100 --lookback-hours 2 \
        2>&1 | tee -a "$preprocess_logfile"
    preprocess_rc=${PIPESTATUS[0]}
    set -e
    if ((preprocess_rc != 0)); then
        echo "⚠️ preprocess_batch exit=$preprocess_rc (non-blocking)" | tee -a "$preprocess_logfile"
    fi
fi

# ── 核心爬虫已完成，立即输出完成标记 ──
# heal-watcher 和 launcher 依赖此标记判断爬虫是否成功完成。
# 必须在 Feishu 推送等后续投递操作之前打印，投递失败不应影响已完成标记。
# 注意：3B content cleanup 排在完成标记之后（见下方），避免延迟 watcher 判断。
echo ""
if ((FAILURES > 0)); then
    echo "❌ 统一爬虫完成但有 ${FAILURES} 个子任务失败 @ $(date)"
else
    echo "✅ 统一爬虫完成 @ $(date)"
fi
printf "HERMES_CRAWLER_EXIT crawler rc=%s at=%s\n" "$((FAILURES > 0 ? 1 : 0))" "$(date '+%Y-%m-%dT%H:%M:%S%z')"

# ── Post-crawl: 3B content cleanup（爬虫完成标记输出后，立刻清洗本轮新增 content）──
# 用 ollama qwen2.5-3b-clean 清洗本轮入库的 content（去模板套话/去重/格式化Markdown），
# 结果写回 extended_fields.llm_cleanup_3b（不动 content 列，非破坏可回滚）。
# 排在 HERMES_CRAWLER_EXIT 之后：不阻塞 watcher 判断；爬虫有子任务失败时仍跑（数据已入库）。
# 设 SF_SKIP_CLEANUP_3B=1 可跳过。
if [[ "${SF_SKIP_CLEANUP_3B:-0}" != "1" ]]; then
    cleanup_logfile="$LOG_DIR/content_cleanup_3b_${TS}.log"
    echo ""
    echo "🧹 content_cleanup_3b $(date)" | tee "$cleanup_logfile"
    set +e
    run_with_timeout 1800 "$VENV_PYTHON" "$SUPREME_DIR/scripts/crawling/content_cleanup_3b.py" \
        --lookback-hours 3 --max-items 500 \
        2>&1 | tee -a "$cleanup_logfile"
    cleanup_rc=${PIPESTATUS[0]}
    set -e
    if ((cleanup_rc != 0)); then
        echo "⚠️ content_cleanup_3b exit=$cleanup_rc (non-blocking)" | tee -a "$cleanup_logfile"
    fi
fi


if ((FAILURES > 0)); then
    exit 1
fi
