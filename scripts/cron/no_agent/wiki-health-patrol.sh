#!/usr/bin/env bash
# wiki-health-patrol — no_agent 巡检 wrapper
# 每日清晨只读巡检 macraw/macwiki 规则合规，产出报告，不自动改文件。
# 处置策略（主公 2026-06-29 选定）：只告警报告，不自动改。
#   - high 异常 (根目录野目录 / yaml↔index 漂移 / macraw 全新野目录) → 推飞书
#   - warning / info 异常 → 静默落盘（避免 wiki 上万历史存量刷屏）
#   - 巡检自身致命故障 (exit 2) → 推飞书（真 cron 故障）
set -uo pipefail

JOB_ID='wiki-health-patrol'
JOB_NAME='Wiki 健康度巡检 (macraw/macwiki 规则合规)'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
REPORT_DIR="$HERMES_HOME/logs/wiki_health"
PY="$HERMES_HOME/venvs/no-agent-runtime/bin/python"
# 兜底：no-agent venv 不存在时退回系统 python（巡检只依赖标准库 + yaml）
[ -x "$PY" ] || PY="$(command -v python3)"
mkdir -p "$LOG_DIR" "$REPORT_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-${JOB_ID}.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# 巡检器把完整 JSON 报告写到 stdout；落盘由巡检器自己负责到 $REPORT_DIR
cat > "$cmd_file" <<HERMES_CRON_COMMAND
/bin/zsh -lc 'set -uo pipefail; cd "$HERMES_HOME" && "$PY" -m skills.rainevo.wiki_manager.wiki_health_patrol --json --report-dir "$REPORT_DIR"'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
patrol_rc=$?
elapsed=$((SECONDS - start))

# 巡检 exit code 语义：0=全合规 / 1=有 high 或 warning 异常（数据状态） / 2=巡检自身致命故障
# 分级转译为 cron exit：
#   - patrol exit 2 (致命故障)             → 透传非0 → 推飞书（真故障）
#   - patrol exit 1 且 summary.high > 0     → exit 1  → 推飞书（结构性异常）
#   - patrol exit 1 仅 warning/info        → exit 0  → 静默落盘
#   - patrol exit 0                         → exit 0  → 静默
case "$patrol_rc" in
  0)
    # 全合规：stdout 留空，scheduler 按"无输出"静默
    exit 0
    ;;
  2)
    # 致命故障：透传，输出诊断块让 scheduler 推飞书
    echo "job_id=$JOB_ID"
    echo "job_name=$JOB_NAME"
    echo "mode=no_agent"
    echo "log=$run_log"
    echo "started_at=$(date -Iseconds)"
    echo "finished_at=$(date -Iseconds)"
    echo "duration_seconds=$elapsed"
    echo "status=fatal_patrol_error"
    echo "exit_code=$patrol_rc"
    if [ -s "$run_log" ]; then
      echo "--- output_tail ---"
      tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
    else
      echo "output=(empty)"
    fi
    exit "$patrol_rc"
    ;;
  1)
    # 数据状态异常：解析 summary.high 决定是否推飞书
    # 用巡检器同 venv 的 python 一行解析，避免引额外依赖
    # 解析巡检 JSON 的 summary.high（fail-safe：解析失败视为 0，走静默分支）
    high_count="$("$PY" - "$run_log" <<'PY' || echo "PARSE_ERROR"
import json, sys
try:
    with open(sys.argv[1], encoding='utf-8') as f:
        text = f.read()
    start = text.find('{')
    if start < 0:
        raise RuntimeError('no_json_start')
    payload = json.JSONDecoder().raw_decode(text[start:])[0]
    print(payload.get('summary', {}).get('high', 0))
except Exception:
    print('PARSE_ERROR')
PY
)"
    # 静默成功（warning/info only）：报告已落盘到 $REPORT_DIR
    [ "$high_count" = "PARSE_ERROR" ] && high_count=0
    if [ "${high_count:-0}" -gt 0 ] 2>/dev/null; then
      # 有 high 异常 → 推飞书
      echo "job_id=$JOB_ID"
      echo "job_name=$JOB_NAME"
      echo "mode=no_agent"
      echo "log=$run_log"
      echo "report_dir=$REPORT_DIR"
      echo "started_at=$(date -Iseconds)"
      echo "finished_at=$(date -Iseconds)"
      echo "duration_seconds=$elapsed"
      echo "status=high_anomalies_detected"
      echo "high_rule_count=$high_count"
      echo "--- summary ---"
      "$PY" - "$run_log" <<'PY' 2>/dev/null || true
import json, sys
try:
    with open(sys.argv[1], encoding='utf-8') as f:
        text = f.read()
    start = text.find('{')
    payload = json.JSONDecoder().raw_decode(text[start:])[0]
    s = payload.get('summary', {})
    print(f"high={s.get('high',0)} warning={s.get('warning',0)} info={s.get('info',0)} issues_total_estimate={s.get('issues_total_estimate',0)}")
    for r in payload.get('rules', []):
        if (not r.get('passed')) and r.get('severity') == 'high':
            print(f"  🔴 {r['rule']}: {len(r.get('issues',[]))} issues")
except Exception as e:
    print(f"(summary parse failed: {e})")
PY
      exit 1
    else
      # 仅 warning/info：静默，报告已落盘
      exit 0
    fi
    ;;
  *)
    # 其他意外 exit code：当作故障推飞书
    echo "job_id=$JOB_ID"
    echo "job_name=$JOB_NAME"
    echo "mode=no_agent"
    echo "log=$run_log"
    echo "status=unexpected_exit_code"
    echo "exit_code=$patrol_rc"
    if [ -s "$run_log" ]; then
      echo "--- output_tail ---"
      tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
    fi
    exit "$patrol_rc"
    ;;
esac
