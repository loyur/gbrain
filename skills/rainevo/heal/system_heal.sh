#!/bin/bash
# 重度系统自愈 — 收集过去24h未修复的错误，调用 Codex 修复、跑 review gate 并 commit
# 每天 4:00 运行一次。轻量版已修的问题不再重复处理。
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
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

WORKSPACE = Path("/Users/loyuruan/.hermes")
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

# Codex fix + review gate + commit
CODEX_BIN="${CODEX_BIN:-/opt/homebrew/bin/codex}"
if [ ! -x "$CODEX_BIN" ]; then
  CODEX_BIN="$(command -v codex || true)"
fi

if [ -n "$CODEX_BIN" ]; then
  FIX_PROMPT="你是 Codex CLI，正在由 Hermes 重度自愈调用。请修复 24h 未修复错误、跑 review gate 并 commit。

未修复错误报告如下：
$(cat "$ERROR_REPORT")

要求：
1. 只处理报告中的根因，保护无关未提交改动。
2. 轻量版已重试过的不要重复盲目重试；优先修根因。
3. 外部依赖、网络、API key/provider、权限、SQL/迁移、删除/清理、重启、实盘、对外发送等高后果项先 BLOCKED 并说明所需确认。
4. 做最小修复后执行 fresh verification。
5. 必须执行 scripts/review_gate.sh --uncommitted；必要时设置 CODEX_REVIEW_PATHS/CODEX_REVIEW_AUTO_COMMIT_PATHS 限定本次改动文件。
6. gate 失败则修复后重跑；gate 通过后 commit，commit message 使用 fix(self-heal): repair system failure 风格。
7. 终态以 DONE / DONE_WITH_CONCERNS / BLOCKED 开头，包含验证、gate 结果、commit hash 或未提交原因。"
  set +e
  "$CODEX_BIN" exec -C "$WORKSPACE" --sandbox danger-full-access --ask-for-approval never "$FIX_PROMPT" 2>&1
  codex_exit=$?
  set -e
  echo "codex repair exit: $codex_exit"
  if [ "$codex_exit" -ne 0 ]; then
    echo "❌ 重度自愈失败: codex_exit=$codex_exit"
    exit 1
  fi
else
  echo "⚠️ codex CLI 不可用，无法修复"
  exit 1
fi

echo
echo "✅ 重度自愈完成 @ $(date)"
