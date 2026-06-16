#!/bin/bash
# 重度系统自愈 — 收集过去24h未修复的错误，opencode 诊断修复并 review
# 每天 4:00 运行一次。轻量版已修的问题不再重复处理。
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes/workspace"
LOG_DIR="$WORKSPACE/logs"
HEAL_LOG="$LOG_DIR/system_heal_$(date +%Y%m%d_%H%M).log"
STATE_DIR="$WORKSPACE/state"
STATE_FILE="$STATE_DIR/cron_heal_state.json"

exec > >(tee -a "$HEAL_LOG") 2>&1

echo "🩺 系统重度自愈 $(date)"

ERROR_REPORT=$(mktemp)
trap "rm -f $ERROR_REPORT" EXIT

python3 << 'PYEOF' > "$ERROR_REPORT"
import json, os, subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
now = datetime.now(CST)
since = now - timedelta(hours=24)

WORKSPACE = Path("/Users/loyuruan/.hermes/workspace")
STATE_FILE = WORKSPACE / "state" / "cron_heal_state.json"
LOG_DIR = WORKSPACE / "logs"

lines = []
lines.append("# 未修复错误报告")
lines.append(f"时间: {now.isoformat()}")
lines.append(f"范围: 过去24h ({since.isoformat()})")
lines.append("")

# 1. Cron state — unresolved jobs
lines.append("## 1. Cron 未修复")
try:
    with open(STATE_FILE) as f:
        state = json.load(f)
    jobs = state.get("jobs", {})
    unresolved = []
    for jid, js in jobs.items():
        if not isinstance(js, dict):
            continue
        failures = js.get("consecutive_failures", 0)
        suspended = js.get("suspended", False)
        last_seen = js.get("last_seen_at", "")
        # In last 24h?
        if last_seen and last_seen < since.isoformat():
            continue
        if failures > 0 and not suspended:
            unresolved.append((jid, failures, js.get("last_error", ""), js.get("last_error_at", "")))

    if unresolved:
        for jid, n, err, ts in sorted(unresolved, key=lambda x: -x[1])[:10]:
            lines.append(f"- {jid}: failures={n} at {ts[:19]} err={err[:150]}")
    else:
        lines.append("(全部正常或无24h内新错误)")
except Exception as e:
    lines.append(f"(状态不可用: {e})")
lines.append("")

# 2. Suspended jobs (still suspended in last 24h)
lines.append("## 2. Cron 已挂起（轻量版暂停修复的）")
try:
    suspended = []
    for jid, js in jobs.items():
        if not isinstance(js, dict):
            continue
        if js.get("suspended", False):
            suspended_at = js.get("suspended_at", "?")
            if suspended_at > since.isoformat():
                suspended.append((jid, suspended_at, js.get("last_error", "")[:120]))
    if suspended:
        for jid, ts, err in suspended[:5]:
            lines.append(f"- {jid}: suspended at {ts[:19]} err={err}")
    else:
        lines.append("(无)")
except Exception:
    lines.append("(状态不可用)")
lines.append("")

# 3. New Traceback/ERROR from logs in last 24h (only log files modified in last 24h)
lines.append("## 3. 最近24h新增错误（去重）")
error_set = set()
for log_dir in [LOG_DIR, LOG_DIR / "crawler_runs"]:
    if not log_dir.exists():
        continue
    for f in log_dir.iterdir():
        if not f.is_file() or f.suffix not in (".log", ".md", ".txt"):
            continue
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, CST)
        except OSError:
            continue
        if mtime < since:
            continue
        try:
            content = f.read_text(errors="replace")[:200000]
        except Exception:
            continue
        for line in content.splitlines():
            if any(kw in line for kw in ("ERROR", "Traceback", "FAIL", "FATAL")):
                # Keep only the meaningful part (last 150 chars, strip timestamps)
                short = line.strip()[-150:]
                error_set.add(short)
        if len(error_set) > 30:
            break

if error_set:
    for e in sorted(error_set)[:20]:
        lines.append(f"- {e}")
    if len(error_set) > 20:
        lines.append(f"... 共 {len(error_set)} 条，显示前20")
else:
    lines.append("(无)")
lines.append("")

# 4. Git uncommitted (non-log)
lines.append("## 4. 未提交变更")
try:
    result = subprocess.run(
        ["git", "status", "--short"],
        cwd=WORKSPACE, capture_output=True, text=True, timeout=10
    )
    changes = [l for l in result.stdout.splitlines()
               if l.strip() and "logs/" not in l and "execution_receipt" not in l]
    if changes:
        for l in changes[:10]:
            lines.append(f"  {l}")
    else:
        lines.append("(无)")
except Exception:
    lines.append("(git 不可用)")
lines.append("")

# 5. Disk
lines.append("## 5. 磁盘")
try:
    result = subprocess.run(["df", "-h", "/"], capture_output=True, text=True, timeout=5)
    lines.append(f"  {result.stdout.splitlines()[-1]}")
except Exception:
    pass

print("\n".join(lines))
PYEOF

report_lines=$(wc -l < "$ERROR_REPORT")
echo "报告: $report_lines 行"

# Cap at 200 lines
if [ "$report_lines" -gt 200 ]; then
    head -200 "$ERROR_REPORT" > "${ERROR_REPORT}.trim"
    mv "${ERROR_REPORT}.trim" "$ERROR_REPORT"
fi

# Opencode fix + review
echo ""
echo "=== 2. OPENCODE 诊断修复 ==="

FIX_PROMPT="你是系统自愈工程师。以下是过去24h未被轻量自愈修复的错误。

修复优先级:
1. Cron job 持续 failed（consecutive_failures > 0）> 检查代码/配置/数据源
2. 重复出现的 Traceback > 定位根因修 bug
3. 爬虫持续报错 > 检查目标站点可达性
4. 挂起的 job > 评估是否可以解除挂起

规则:
- 轻量版已重试过的不要再重试（避免死循环）
- 如果是外部依赖问题（网络/API key），标注 SKIP_EXTERNAL
- 修改代码后验证一次
- 不要提交 commit；修复后由脚本调用 opencode review gate
- 无需修复回复 NO_FIXES_NEEDED

诊断报告:

"

if command -v opencode &>/dev/null; then
    OPENCODE_CMD=(opencode run --dangerously-skip-permissions)
    if [ -n "${OPENCODE_HEAL_MODEL:-}" ]; then
        OPENCODE_CMD+=(--model "$OPENCODE_HEAL_MODEL")
    fi
    set +e
    "${OPENCODE_CMD[@]}" "$FIX_PROMPT$(cat "$ERROR_REPORT")" 2>&1
    opencode_exit=$?
    set -e
    echo "opencode exit: $opencode_exit"

    echo ""
    echo "=== 3. OPENCODE REVIEW ==="
    review_exit=0
    if [ -x "$WORKSPACE/scripts/opencode_review_gate.sh" ]; then
        set +e
        "$WORKSPACE/scripts/opencode_review_gate.sh" 2>&1
        review_exit=$?
        set -e
        echo "opencode review exit: $review_exit"
    else
        echo "⚠️ opencode review gate 不存在或不可执行: $WORKSPACE/scripts/opencode_review_gate.sh"
        review_exit=1
    fi

    if [ "$opencode_exit" -ne 0 ] || [ "$review_exit" -ne 0 ]; then
        echo "❌ 重度自愈失败: opencode_exit=$opencode_exit review_exit=$review_exit"
        exit 1
    fi
else
    echo "⚠️ opencode CLI 不可用"
    exit 1
fi

echo ""
echo "✅ 重度自愈完成 @ $(date)"
