#!/usr/bin/env bash
# migrate_finance_ai_to_ai_domain.sh
#
# 将 finance/compiled/ 下属于 AI 域的 compiled 页面软迁移（cp）到 ai/compiled/。
# 源文件保留不删除。
#
# 用法：bash scripts/migrate_finance_ai_to_ai_domain.sh

set -euo pipefail

# ── 路径 ──────────────────────────────────────────────
WORKSPACE="/Users/loyuruan/.hermes"
RAINEVO="$WORKSPACE/skills/rainevo/memory/MacClaw"

SRC_BASE="$RAINEVO/finance/compiled"
DST_BASE="$RAINEVO/ai/compiled"

TODAY="$(date +%Y-%m-%d)"
LOG_DIR="$WORKSPACE/reports/agent_artifacts/${TODAY}"
LOG_FILE="$LOG_DIR/domain-migration.log"

# ── 迁移清单 ──────────────────────────────────────────
MIGRATIONS=(
  "AI算力/|AI算力/|AI 主题目录（含125个文件）"
  "宏观研究/AI应用.md|宏观研究/AI应用.md|AI 主题"
  "宏观研究/工业AI.md|宏观研究/工业AI.md|AI 主题"
)

# ── 初始化日志 ────────────────────────────────────────
mkdir -p "$LOG_DIR"
: > "$LOG_FILE"

log() {
  local ts
  ts="$(date '+%Y-%m-%d %H:%M:%S')"
  echo "[$ts] $*" | tee -a "$LOG_FILE"
}

# ── 主逻辑 ────────────────────────────────────────────
log "=== 域迁移：finance → ai（软迁移，cp 不删除源） ==="
log "源根目录：$SRC_BASE"
log "目标根目录：$DST_BASE"
log ""

copied=0
skipped=0
errors=0

for entry in "${MIGRATIONS[@]}"; do
  IFS='|' read -r src_rel dst_rel reason <<< "$entry"

  src_path="$SRC_BASE/$src_rel"
  dst_path="$DST_BASE/$dst_rel"

  log "--- 处理：$src_rel → $dst_rel（$reason）---"

  if [ ! -e "$src_path" ]; then
    log "  ⏭ SKIP：源不存在 — $src_path"
    skipped=$((skipped + 1))
    continue
  fi

  # 创建目标父目录
  dst_parent="$(dirname "$dst_path")"
  mkdir -p "$dst_parent"

  if [ -d "$src_path" ]; then
    count=$(find "$src_path" -type f | wc -l | tr -d ' ')
    cp -R "$src_path" "$dst_parent/"
    log "  ✓ COPIED（目录）— $count 个文件"
    copied=$((copied + 1))
  else
    cp "$src_path" "$dst_path"
    bytes=$(wc -c < "$dst_path" | tr -d ' ')
    log "  ✓ COPIED（文件）— $bytes bytes"
    copied=$((copied + 1))
  fi
done

# ── 汇总 ─────────────────────────────────────────────
log ""
log "=== 汇总 ==="
log "  成功复制：$copied"
log "  跳过（源不存在）：$skipped"
log "  错误：$errors"
log "  源文件保留：是（cp 软迁移，未删除任何文件）"
log "=== 完成 ==="

echo ""
echo "日志已写入：$LOG_FILE"
exit 0
