#!/bin/bash
# 轻量 Cron 自愈 — 扫描 Hermes cron 与系统 crontab 爬虫错误，调用 Codex 修复、跑 review gate 并 commit
# 每 6 小时运行
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
LOG_DIR="$WORKSPACE/logs"
HEAL_LOG="$LOG_DIR/cron_heal_light_$(date +%Y%m%d_%H%M).log"
STATE_FILE="$WORKSPACE/state/cron_heal_state.json"

exec > >(tee -a "$HEAL_LOG") 2>&1

echo "🔧 Cron 轻量自愈 $(date)"

# 生成 cron 失败摘要
REPORT=$(mktemp)
trap "rm -f $REPORT" EXIT

python3 << 'PYEOF' > "$REPORT"
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

CST = timezone(timedelta(hours=8))
now = datetime.now(CST)
workspace = Path("/Users/loyuruan/.hermes")


def tail_text(path, max_bytes=16384):
    with path.open("rb") as f:
        try:
            f.seek(-max_bytes, 2)
        except OSError:
            f.seek(0)
        return f.read().decode("utf-8", errors="replace")


def latest_due(hour, minute, grace_minutes=90):
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < due + timedelta(minutes=grace_minutes):
        due -= timedelta(days=1)
    return due


lines = ["# Cron 失败报告", f"时间: {now.isoformat()}", ""]
lines.append("| Job | 连续失败 | 最后错误 | 最后失败时间 |")
lines.append("|---|---|---|---|")
failed = []

# 先检查内容爬虫日志：Hermes cron 只负责启动 launcher，真实完成状态看这里。
system_crawlers = [
    ("crawler-log:crawl-01-midnight", "crawl-01-midnight.log", 0, 0),
    ("crawler-log:crawl-02-morning", "crawl-02-morning.log", 8, 0),
    ("crawler-log:crawl-03-noon", "crawl-03-noon.log", 11, 40),
    ("crawler-log:crawl-04-post-market", "crawl-04-post-market.log", 16, 2),
    ("crawler-log:crawl-05-evening", "crawl-05-evening.log", 20, 4),
]
system_log_dir = workspace / "logs" / "system_crontab"
for jid, filename, hour, minute in system_crawlers:
    path = system_log_dir / filename
    due = latest_due(hour, minute)
    if not path.exists():
        err = f"missing log; expected >= {due.strftime('%m-%d %H:%M')}"
        lines.append(f"| {jid} | 1 | {err} | {due.isoformat()[:16]} |")
        failed.append(jid)
        continue

    mtime = datetime.fromtimestamp(path.stat().st_mtime, CST)
    if mtime < due:
        err = f"stale log mtime {mtime.strftime('%m-%d %H:%M')}; expected >= {due.strftime('%m-%d %H:%M')}"
        lines.append(f"| {jid} | 1 | {err[:80]} | {mtime.isoformat()[:16]} |")
        failed.append(jid)
        continue

    tail = tail_text(path)
    start_pos = tail.rfind("🔥 统一爬虫入口")
    run_window = tail[start_pos:] if start_pos >= 0 else tail
    has_success_marker = "✅ 统一爬虫完成" in run_window
    failure_needles = (
        "❌",
        "Traceback",
        "TIMEOUT after",
        "unexpected EOF",
        "exit=1",
        "exit=2",
        "exit=124",
    )
    has_failure_marker = any(needle in run_window for needle in failure_needles)
    if not has_success_marker or has_failure_marker:
        err = "missing success marker in log tail"
        if has_failure_marker:
            err = "failure marker in log tail"
        lines.append(f"| {jid} | 1 | {err} | {mtime.isoformat()[:16]} |")
        failed.append(jid)

try:
    with open(workspace / "state" / "cron_heal_state.json") as f:
        state = json.load(f)
except Exception:
    state = {"jobs": {}}

jobs = state.get("jobs", {})
for jid, js in jobs.items():
    if not isinstance(js, dict):
        continue
    n = js.get("consecutive_failures", 0)
    if n > 0:
        err = (js.get("last_error") or js.get("last_failure_type") or "")[:80]
        ts = (js.get("last_error_at") or "?")[:16]
        lines.append(f"| {jid} | {n} | {err} | {ts} |")
        failed.append(jid)

if not failed:
    lines.append("| (全部正常) | 0 | - | - |")

print("\n".join(lines))
PYEOF

echo "报告: $(wc -l < "$REPORT") 行"

# 不需要修复直接跳过
if ! grep -q "连续失败" "$REPORT" 2>/dev/null || grep -q "全部正常" "$REPORT" 2>/dev/null; then
    echo "✅ 所有 cron 正常，跳过修复"
    exit 0
fi

# 调用 Codex 修复、跑 review gate 并 commit
echo ""
echo "=== Codex 诊断修复 + review gate + commit ==="

PROMPT="你是 Cron 自愈助手。按以下规则处理：

1. 对每个失败 job:
   - network/timeout/connection: 重试一次 (hermes cron run <id>)
   - 连续失败 ≥3: 挂起 (不再重试，等重度自愈)
   - 脚本 bug (Traceback): 读取对应脚本，修 bug

2. 修复后:
   - 验证一次 (hermes cron run <id>)
   - 由 Codex 执行 fresh verification 与 scripts/review_gate.sh --uncommitted；gate 失败则修复后重跑，gate 通过后 commit
   - 如果仍失败，记录原因

3. 不要做的事情:
   - 不重试已挂起的 job
   - 不修改不相关的代码

报告:

$(cat "$REPORT")"

CODEX_BIN="${CODEX_BIN:-/opt/homebrew/bin/codex}"
if [ ! -x "$CODEX_BIN" ]; then
  CODEX_BIN="$(command -v codex || true)"
fi

if [ -n "$CODEX_BIN" ]; then
  PROMPT="你是 Codex CLI，正在由 Hermes 轻量自愈调用。请修复报告中的 cron 失败、跑 review gate 并 commit。

报告如下：
$(cat "$REPORT")

要求：
1. 只处理报告中的 cron 失败根因，保护无关未提交改动。
2. 高后果项（权限、密钥/provider、SQL/迁移、删除/清理、重启、实盘、对外发送）先 BLOCKED，不得直接执行。
3. 做最小修复后执行 fresh verification。
4. 必须执行 scripts/review_gate.sh --uncommitted；必要时设置 CODEX_REVIEW_PATHS/CODEX_REVIEW_AUTO_COMMIT_PATHS 限定本次改动文件。
5. gate 失败则修复后重跑；gate 通过后 commit，commit message 使用 fix(self-heal): repair cron failure 风格。
6. 终态以 DONE / DONE_WITH_CONCERNS / BLOCKED 开头，包含验证、gate 结果、commit hash 或未提交原因。"
  set +e
  "$CODEX_BIN" exec -C "$WORKSPACE" --sandbox danger-full-access --ask-for-approval never "$PROMPT" 2>&1
  codex_exit=$?
  set -e
  echo "codex repair exit: $codex_exit"
  if [ "$codex_exit" -ne 0 ]; then
    echo "❌ 轻量自愈失败: codex_exit=$codex_exit"
    exit 1
  fi
else
  echo "⚠️ codex CLI 不可用，无法修复"
  exit 1
fi

echo
echo "✅ 轻量自愈完成 @ $(date)"
