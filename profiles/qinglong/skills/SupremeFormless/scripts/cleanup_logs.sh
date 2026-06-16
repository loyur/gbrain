#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$ROOT_DIR/logs/supremeformless"
RUN_DIR="$ROOT_DIR/run"
MAX_SIZE_MB="${MAX_LOG_SIZE_MB:-100}"

mkdir -p "$LOG_DIR"

echo "🧹 开始清理日志..."

find "$LOG_DIR" -type f -mtime +7 -print -delete || true
find "$RUN_DIR" -type f \( -name '*.out' -o -name '*.err' -o -name '*.tmp' \) -mtime +7 -print -delete || true

current_size_mb=$(du -sm "$LOG_DIR" | awk '{print $1}')
if [[ "$current_size_mb" -gt "$MAX_SIZE_MB" ]]; then
  echo "⚠️ 日志体积 ${current_size_mb}MB 超过限制 ${MAX_SIZE_MB}MB，开始按时间淘汰..."
  while [[ "$current_size_mb" -gt "$MAX_SIZE_MB" ]]; do
    oldest_file=$(find "$LOG_DIR" -type f -print0 | xargs -0 ls -1tr 2>/dev/null | head -n 1 || true)
    [[ -z "$oldest_file" ]] && break
    rm -f "$oldest_file"
    current_size_mb=$(du -sm "$LOG_DIR" | awk '{print $1}')
  done
fi

echo "✅ 清理完成，当前日志体积: ${current_size_mb}MB"
