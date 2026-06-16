#!/bin/bash
# Launch run_all.sh for Hermes cron without keeping the agent exec tool open.
set -euo pipefail

JOB_ID="${1:-crawler}"
WORKSPACE="/Users/loyuruan/.hermes"
SCRIPT="$WORKSPACE/skills/SupremeFormless/scripts/crawling/run_all.sh"
LOG_DIR="$WORKSPACE/logs/system_crontab"
PID_DIR="$WORKSPACE/run/crawler_cron"
LOG_FILE="$LOG_DIR/${JOB_ID}.log"
PID_FILE="$PID_DIR/${JOB_ID}.pid"
LOCK_DIR="$PID_DIR/${JOB_ID}.lock"
EVENTS_FILE="$LOG_DIR/crawler_schedule_events.jsonl"

mkdir -p "$LOG_DIR" "$PID_DIR"

# ── Stale pid cleanup ──────────────────────────────────────────────
# If a pid file exists, check whether the process is still alive.
# Guard against PID recycling: verify the process name contains "run_all"
# or "crawl" to avoid false positives from macOS reusing old PIDs for
# system processes like knowledge-agent, sysmond, etc.
if [[ -r "$PID_FILE" ]]; then
    existing_pid="$(grep -m 1 '^pid=' "$PID_FILE" 2>/dev/null | cut -d= -f2- || true)"
    if [[ "$existing_pid" =~ ^[0-9]+$ ]] && kill -0 "$existing_pid" 2>/dev/null; then
        proc_name="$(ps -p "$existing_pid" -o comm= 2>/dev/null || true)"
        if echo "$proc_name" | grep -qiE "run_all|crawl|python|bash.*run_all"; then
            echo "HERMES_CRON_SKIP ${JOB_ID}: previous run pid=${existing_pid} ($proc_name) is still alive"
            exit 0
        else
            echo "HERMES_CRON_STALE_PID ${JOB_ID}: pid=${existing_pid} is now '$proc_name' (recycled), cleaning"
            rm -f "$PID_FILE"
        fi
    else
        # Process is not alive — safe to clean stale pid file
        echo "HERMES_CRON_STALE_PID ${JOB_ID}: cleaning stale pid file (old pid=${existing_pid:-unknown})"
        rm -f "$PID_FILE"
    fi
fi

# ── Generate run_id for tracking ───────────────────────────────────
RUN_ID="$(date '+%Y%m%d_%H%M%S')_launcher$$_$(printf '%04x' $RANDOM)"

# ── RUN_START 打点写入 crawler_schedule_events.jsonl ──────────────
now_epoch="$(date +%s)"
now_iso="$(date '+%Y-%m-%dT%H:%M:%S%z')"
{
    printf '{"event":"RUN_START","job_id":"%s","run_id":"%s","launcher_pid":%s,"timestamp":"%s","epoch":%s}\n' \
        "$JOB_ID" "$RUN_ID" "$$" "$now_iso" "$now_epoch"
} >> "$EVENTS_FILE" 2>/dev/null || true

# ── Morning backfill disable ───────────────────────────────────────
# 早间轮 (crawl-02-morning) 剥离金斧头 backfill 预处理，避免早上高峰期耗时
case "$JOB_ID" in
    *morning*)
        export CRAWLER_DISABLE_BACKFILL_FOR_MORNING=1
        ;;
esac

tmp_rotate=""
lock_acquired=0
cleanup() {
    if [[ -n "$tmp_rotate" && -f "$tmp_rotate" ]]; then
        rm -f "$tmp_rotate"
    fi
    if [[ "$lock_acquired" -eq 1 && -d "$LOCK_DIR" && "$(cat "$LOCK_DIR/pid" 2>/dev/null || true)" == "$$" ]]; then
        rm -f "$LOCK_DIR/pid"
        rmdir "$LOCK_DIR" 2>/dev/null || true
    fi
}
trap cleanup EXIT

sanitize_log_file() {
    local path="$1"
    local tmp_sanitize=""
    [[ -f "$path" ]] || return 0
    if LC_ALL=C tr -d '\000' < "$path" | cmp -s - "$path"; then
        return 0
    fi
    tmp_sanitize="$(mktemp "${path}.sanitize.XXXXXX")"
    if LC_ALL=C tr -d '\000' < "$path" > "$tmp_sanitize" 2>/dev/null && [[ -s "$tmp_sanitize" ]]; then
        mv "$tmp_sanitize" "$path"
        echo "HERMES_CRON_SANITIZED_LOG ${JOB_ID}: removed NUL bytes from $path"
    else
        rm -f "$tmp_sanitize" 2>/dev/null || true
        echo "HERMES_CRON_WARNING ${JOB_ID}: skip log sanitization for $path"
    fi
}

configure_source_layering() {
    [[ "${CRAWLER_AUTORESEARCH_SOURCE_LAYERING:-0}" == "1" ]] || return 0
    case "$JOB_ID" in
        *morning*)
            export CRAWLER_SOURCES="${CRAWLER_SOURCES:-eastmoney_news sina_finance}"
            export RUN_XUEQIU_STAGE="${RUN_XUEQIU_STAGE:-0}"
            ;;
        *post-market*)
            export CRAWLER_SOURCES="${CRAWLER_SOURCES:-zsxq jiuyan eastmoney_report eastmoney_news jinfutou_zsxq}"
            ;;
        *xueqiu*)
            export CRAWLER_SOURCES="${CRAWLER_SOURCES:-none}"
            export RUN_XUEQIU_STAGE="${RUN_XUEQIU_STAGE:-1}"
            ;;
    esac
}

configure_source_layering

if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    lock_pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
    if [[ "$lock_pid" =~ ^[0-9]+$ ]] && kill -0 "$lock_pid" 2>/dev/null; then
        echo "HERMES_CRON_FAILED ${JOB_ID}: another launcher is active"
        exit 1
    fi
    rm -f "$LOCK_DIR/pid" 2>/dev/null || true
    rmdir "$LOCK_DIR" 2>/dev/null || true
    if ! mkdir "$LOCK_DIR" 2>/dev/null; then
        echo "HERMES_CRON_FAILED ${JOB_ID}: another launcher is active"
        exit 1
    fi
fi
printf "%s\n" "$$" > "$LOCK_DIR/pid"
lock_acquired=1

active_pid=""
if [[ -r "$PID_FILE" ]]; then
    pid_line="$(grep -m 1 '^pid=' "$PID_FILE" || true)"
    active_pid="${pid_line#pid=}"
    if [[ "$active_pid" != "$pid_line" && "$active_pid" =~ ^[0-9]+$ ]] && kill -0 "$active_pid" 2>/dev/null; then
        skip_rotation=1
    else
        skip_rotation=0
    fi
else
    skip_rotation=0
fi

# Log rotation: keep last 2000 lines to prevent unbounded growth
if [[ "$skip_rotation" -eq 0 && -f "$LOG_FILE" ]]; then
    sanitize_log_file "$LOG_FILE"
    tmp_rotate="$(mktemp "${LOG_FILE}.XXXXXX")"
    orig_size="$(wc -c < "$LOG_FILE" | tr -d '[:space:]')"
    if tail -n 2000 "$LOG_FILE" > "$tmp_rotate" 2>/dev/null && [[ -r "$tmp_rotate" ]]; then
        tmp_size="$(wc -c < "$tmp_rotate" | tr -d '[:space:]')"
        if [[ "$orig_size" -gt 0 && "$tmp_size" -eq 0 ]]; then
            echo "HERMES_CRON_WARNING ${JOB_ID}: skip log rotation because rotated log is empty"
        else
            mv "$tmp_rotate" "$LOG_FILE"
            tmp_rotate=""
        fi
    else
        echo "HERMES_CRON_WARNING ${JOB_ID}: skip log rotation because tail failed"
    fi
fi

if [[ ! -x "$SCRIPT" ]]; then
    echo "HERMES_CRON_WARN ${JOB_ID}: script is not executable: $SCRIPT — auto-repairing"
    chmod +x "$SCRIPT" || true
    # 尝试飞书告警（从环境变量或 .env 读 FEISHU_WEBHOOK）
    FEISHU_URL="${FEISHU_WEBHOOK:-}"
    if [ -z "$FEISHU_URL" ] && [ -f /Users/loyuruan/.hermes/.env ]; then
        FEISHU_URL=$(grep "^FEISHU_WEBHOOK=" /Users/loyuruan/.hermes/.env | head -1 | cut -d= -f2-)
    fi
    if [ -n "$FEISHU_URL" ]; then
        ALERT_MSG="爬虫权限自愈: JOB_ID=${JOB_ID}, SCRIPT=$(basename $SCRIPT), 已自动 chmod +x"
        curl -s -X POST "$FEISHU_URL" \
          -H "Content-Type: application/json" \
          -d "{\"msg_type\":\"text\",\"content\":{\"text\":\"$ALERT_MSG\"}}" \
          >/dev/null 2>&1 || true
    fi
    echo "HERMES_CRON_HEALED ${JOB_ID}: restored +x on $SCRIPT"
fi

# ── Write initial pid file with extended format ────────────────────
# The background subshell will append state=finished/rc/finished_at on completion.
launcher_start_iso="$(date '+%Y-%m-%dT%H:%M:%S%z')"

(
    cd "$WORKSPACE"
    set +e
    "$SCRIPT" >> "$LOG_FILE" 2>&1 < /dev/null
    crawler_rc=$?
    set -e

    # ── Update pid file with completion info ───────────────────────
    finished_iso="$(date '+%Y-%m-%dT%H:%M:%S%z')"
    finished_epoch="$(date +%s)"
    if [[ -f "$PID_FILE" ]]; then
        # Append completion fields
        {
            printf "state=finished\n"
            printf "rc=%s\n" "$crawler_rc"
            printf "finished_at=%s\n" "$finished_iso"
            printf "finished_epoch=%s\n" "$finished_epoch"
        } >> "$PID_FILE"
    fi

    # ── RUN_END 打点写入 crawler_schedule_events.jsonl ─────────────
    {
        printf '{"event":"RUN_END","job_id":"%s","run_id":"%s","launcher_pid":%s,"rc":%s,"duration_sec":%s,"timestamp":"%s","epoch":%s}\n' \
            "$JOB_ID" "$RUN_ID" "$$" "$crawler_rc" "$(( finished_epoch - now_epoch ))" "$finished_iso" "$finished_epoch"
    } >> "$EVENTS_FILE" 2>/dev/null || true

    printf "HERMES_CRAWLER_EXIT %s rc=%s at=%s\n" "$JOB_ID" "$crawler_rc" "$finished_iso" >> "$LOG_FILE"
    exit "$crawler_rc"
) &

crawler_pid="$!"
{
    printf "pid=%s\n" "$crawler_pid"
    printf "job_id=%s\n" "$JOB_ID"
    printf "run_id=%s\n" "$RUN_ID"
    printf "launcher_pid=%s\n" "$$"
    printf "state=running\n"
    printf "started_at=%s\n" "$launcher_start_iso"
    printf "log=%s\n" "$LOG_FILE"
} > "$PID_FILE"

echo "HERMES_CRON_STARTED ${JOB_ID} pid=${crawler_pid} run_id=${RUN_ID} log=${LOG_FILE}"
