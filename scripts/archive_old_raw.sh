#!/usr/bin/env bash
# archive_old_raw.sh — 将 >30 天的 raw 文件归档到外置盘
# 用法: scripts/archive_old_raw.sh [--dry-run]
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
RAW_ROOT="skills/rainevo/memory/MacClaw"
EXTERNAL="/Users/loyuruan/.hermes/external_archive/wiki-raw"
DAYS=30
DRY_RUN=false

[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=true

# 检查外置归档入口
if [[ ! -d "$EXTERNAL" ]]; then
  echo "ERROR: 外置归档入口不可用: $EXTERNAL" >&2
  exit 1
fi

mkdir -p "$EXTERNAL"

cd "$WORKSPACE"

# 找超过 N 天的 raw 文件
TMPFILE=$(mktemp /tmp/old_raw_files.XXXXXX.txt)
trap 'rm -f "$TMPFILE"' EXIT

find "$RAW_ROOT" -path '*/raw/*' -type f -mtime +$DAYS > "$TMPFILE"
TOTAL=$(wc -l < "$TMPFILE" | tr -d ' ')

echo "=== Raw 归档 $(date '+%Y-%m-%d %H:%M') ==="
echo "超过 $DAYS 天的 raw 文件: $TOTAL"

if [[ "$TOTAL" -eq 0 ]]; then
  echo "无需归档，退出。"
  exit 0
fi

# 统计大小
TOTAL_SIZE=$(cat "$TMPFILE" | xargs du -ch 2>/dev/null | tail -1 | cut -f1)
echo "总大小: $TOTAL_SIZE"

if $DRY_RUN; then
  echo "--- DRY RUN 模式 ---"
  head -20 "$TMPFILE" | while read -r f; do
    rel="${f#$RAW_ROOT/}"
    echo "  $f -> $EXTERNAL/$rel"
  done
  echo "... 共 $TOTAL 个文件"
  exit 0
fi

# rsync 到外置盘（保留目录结构）
echo "正在 rsync 到外置盘..."
rsync -av --files-from="$TMPFILE" "$WORKSPACE/" "$EXTERNAL/"

# 验证外置盘文件数
ARCHIVED=$(find "$EXTERNAL" -type f -newer "$EXTERNAL" -o -type f | wc -l | tr -d ' ')
echo "外置盘文件数: $ARCHIVED"

# 删除本地旧文件
echo "正在删除本地旧文件..."
xargs rm -f < "$TMPFILE"

# 验证本地已无 >30 天的 raw
REMAINING=$(find "$RAW_ROOT" -path '*/raw/*' -type f -mtime +$DAYS | wc -l | tr -d ' ')
echo "归档完成。剩余 >${DAYS}天 raw 文件: $REMAINING"
du -sh "$EXTERNAL"
