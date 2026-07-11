#!/usr/bin/env bash
# Unified Upgrader Weekly — 每周六 07:00 Asia/Shanghai
# Mode (B): 全自动 apply + 安全网
# 成功静默，出错报告模式
set -uo pipefail

JOB_ID='unified-upgrader-weekly'
JOB_NAME='Unified Upgrader Weekly (B-auto)'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/unified-upgrader-weekly_${stamp}.log"

# ── Step 0: Skill Reference 破损审计（只预警，不阻塞） ──
AUDIT_SCRIPT="$HERMES_HOME/scripts/cron/extra/skill_ref_audit.sh"
if [ -x "$AUDIT_SCRIPT" ]; then
    audit_log="$LOG_DIR/skill-ref-audit_${stamp}.log"
    "$AUDIT_SCRIPT" >"$audit_log" 2>&1
    audit_rc=$?
    # 如果 audit 有破损引用（脚本输出到 stdout），在 run_log 开头追加预警
    if [ -s "$audit_log" ]; then
        # Use temporary file to avoid subshell quoting issues
        grep 'BROKEN REF' "$audit_log" > /tmp/.skill_ref_broken_count_$$.tmp 2>/dev/null || true
        broken_count=$(wc -l < /tmp/.skill_ref_broken_count_$$.tmp 2>/dev/null || echo 0)
        rm -f /tmp/.skill_ref_broken_count_$$.tmp
        if [ "$broken_count" -gt 0 ] 2>/dev/null; then
            echo "【WARN】skill-ref-audit: $broken_count broken references found" >> "$run_log"
            grep 'BROKEN REF' "$audit_log" >> "$run_log" 2>/dev/null || true
        fi
    fi
fi

# ── Step 1: Unified Upgrader ──
cd "$HERMES_HOME"
python3 skills/unified-upgrader/cli.py run --all >>"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # 成功静默
  exit 0
fi

echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
tail -20 "$run_log"
exit "$rc"
