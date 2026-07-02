#!/usr/bin/env bash
# Phase 1a: Generate daily finance briefing markdown to stdout.
#
# Reads yesterday's daily-info compiled page, calls daily_info_important_report.py,
# checks hot.md, and queries manifest for recent changes.
#
# Usage:
#   bash finance_daily_brief.sh                   # yesterday's briefing
#   bash finance_daily_brief.sh --today           # today's briefing
#
# Output: readable markdown to stdout, or silence (exit 0) if no content.
set -euo pipefail

# ---- resolve paths ----
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

DAILY_INFO_DIR="$WORKSPACE_ROOT/skills/rainevo/memory/macwiki/finance/每日信息汇总"
HOT_FILE="$WORKSPACE_ROOT/skills/rainevo/memory/macwiki/finance/hot.md"
IMPORTANT_REPORT="$WORKSPACE_ROOT/skills/rainevo/scripts/daily_info_important_report.py"
MANIFEST_PY="$SCRIPT_DIR/finance_manifest.py"
MANIFEST_FILE="$WORKSPACE_ROOT/state/rainevo_reading/finance_compiled_manifest.json"
BRIEF_DIR="$WORKSPACE_ROOT/skills/rainevo/memory/macwiki/finance/每日简报"

# ---- determine date ----
if [[ "${1:-}" == "--today" ]]; then
    BRIEF_DATE="$(date +%F)"
else
    BRIEF_DATE="$(date -v-1d +%F)"
fi

# ---- Ensure manifest exists ----
if [ ! -f "$MANIFEST_FILE" ]; then
    python3 "$MANIFEST_PY" 2>/dev/null || true
fi

# ---- Build briefing content into temp file ----
tmpfile=$(mktemp)
trap 'rm -f "$tmpfile"' EXIT

brief_header() {
    echo "【Rainevo Finance Briefing】$BRIEF_DATE"
    echo ""
}

brief_header > "$tmpfile"

# 1. Daily-info summary from important report
daily_page="$DAILY_INFO_DIR/$BRIEF_DATE.md"
if [ -f "$daily_page" ]; then
    echo "## 1. 昨日/今日市场主线" >> "$tmpfile"
    if [ -f "$IMPORTANT_REPORT" ]; then
        report_json=$(python3 "$IMPORTANT_REPORT" --date "$BRIEF_DATE" --dry-run 2>/dev/null || true)
        if [ -n "$report_json" ]; then
            echo "$report_json" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    s = d.get('formatted_summary', d.get('important_news_summary', ''))
    if s:
        print(s)
except:
    pass
" >> "$tmpfile" 2>/dev/null || true
        fi
    fi
    # Fallback: H2 titles
    if [ ! -s "$tmpfile" ] || [ "$(wc -l < "$tmpfile")" -le 2 ]; then
        grep -E '^## ' "$daily_page" | head -10 >> "$tmpfile" 2>/dev/null || true
    fi
    echo "" >> "$tmpfile"
fi

# 2. Hot.md recent items — skip table content (stats table); show any real hot links
# (hot.md currently only contains directory stats, not actual hot items; section suppressed)

# 3. Recent changes from manifest (last 24h)
if [ -f "$MANIFEST_FILE" ]; then
    echo "## 3. 新增或更新个股 Wiki" >> "$tmpfile"
    now_ts=$(date +%s)
    one_day_ago=$((now_ts - 86400))
    python3 -c "
import json, sys
try:
    with open('$MANIFEST_FILE') as f:
        data = json.load(f)
    cutoff = $one_day_ago
    pages = []
    for e in data.get('entries', []):
        mtime = e.get('mtime', 0)
        if mtime >= cutoff:
            pages.append((e.get('stock_name','') or e.get('title',''), e.get('path',''), e.get('category','')))
    if pages:
        for name, path, cat in sorted(pages, key=lambda x: x[0]):
            print(f'- {name} ({cat}) -> {path}')
    else:
        print('  无新增/更新')
except Exception:
    print('  无新增/更新')
" >> "$tmpfile" 2>/dev/null || echo "  无新增/更新" >> "$tmpfile"
    echo "" >> "$tmpfile"
fi

# 4. High confidence signals from manifest
if [ -f "$MANIFEST_FILE" ]; then
    echo "## 4. 高确定性信号" >> "$tmpfile"
    python3 -c "
import json, sys
try:
    with open('$MANIFEST_FILE') as f:
        data = json.load(f)
    found = False
    for e in data.get('entries', []):
        conf = e.get('confidence', '').lower()
        if conf == 'high':
            print(f'- {e.get(\"title\",\"?\")} | confidence=high | {e.get(\"path\",\"\")}')
            found = True
    if not found:
        print('  暂无')
except Exception:
    print('  暂无')
" >> "$tmpfile" 2>/dev/null || echo "  暂无" >> "$tmpfile"
    echo "" >> "$tmpfile"
fi

# 5. Risk / contradictions (placeholder)
echo "## 5. 高风险/矛盾/传闻未证实" >> "$tmpfile"
echo "  （需手动查阅）" >> "$tmpfile"
echo "" >> "$tmpfile"

# 6. Recommended reading (top 5 recent pages from manifest)
if [ -f "$MANIFEST_FILE" ]; then
    echo "## 6. 今日建议主动阅读的页面" >> "$tmpfile"
    python3 -c "
import json, sys
try:
    with open('$MANIFEST_FILE') as f:
        data = json.load(f)
    entries = sorted(data.get('entries', []), key=lambda x: x.get('mtime', 0), reverse=True)
    for e in entries[:5]:
        dt = e.get('updated','') or e.get('date','') or '?'
        print(f'- {e.get(\"path\",\"?\")} ({e.get(\"title\",\"?\")}) [updated: {dt}]')
except Exception:
    pass
" >> "$tmpfile" 2>/dev/null || true
    echo "" >> "$tmpfile"
fi

# ---- Output: save to file, silence stdout ----
# Success → exit 0 with empty stdout (no feishu delivery)
# Error → output error to stdout (will be pushed as error notification)
content_lines=$(grep -c -E '[^[:space:]]' "$tmpfile" 2>/dev/null || echo 0)
if [ "$content_lines" -le 2 ]; then
    exit 0
fi

mkdir -p "$BRIEF_DIR" 2>/dev/null || {
    echo "【ERROR】finance_daily_brief: 无法创建简报目录 $BRIEF_DIR"
    exit 0
}
cp "$tmpfile" "$BRIEF_DIR/$BRIEF_DATE.md" 2>/dev/null || {
    echo "【ERROR】finance_daily_brief: 无法保存简报至 $BRIEF_DIR/$BRIEF_DATE.md"
    exit 0
}
exit 0
