#!/usr/bin/env bash
# wiki-backup-weekly: 每周六 01:00 把 macwiki + macraw 备份到外置硬盘
# 触发：cron job wiki-backup-weekly-sat-0100（no-agent）
# 外置硬盘未挂载时跳过（不报错，避免 cron 噪音）
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
MEMORY_ROOT="$WORKSPACE/skills/rainevo/memory"
EXTERNAL_DRIVE="/Volumes/OpenClawModelTuningData"
BACKUP_ROOT="$EXTERNAL_DRIVE/hermes-archive/wiki-weekly-backups"
TS="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="$BACKUP_ROOT/$TS"

# 外置硬盘未挂载 → 静默退出（cron errors-only 投递会吞掉这条）
if [ ! -d "$EXTERNAL_DRIVE" ]; then
  echo "[wiki-backup] external drive not mounted, skipping: $EXTERNAL_DRIVE"
  exit 0
fi

mkdir -p "$BACKUP_DIR"
echo "[wiki-backup] backing up to $BACKUP_DIR"

# macwiki（编译后 wiki，含 .git）
if [ -d "$MEMORY_ROOT/macwiki" ]; then
  echo "[wiki-backup] copying macwiki ..."
  tar -czf "$BACKUP_DIR/macwiki.tar.gz" -C "$MEMORY_ROOT" macwiki 2>&1
  echo "[wiki-backup] macwiki: $(tar -tzf "$BACKUP_DIR/macwiki.tar.gz" | wc -l | tr -d ' ') entries"
else
  echo "[wiki-backup] WARN: macwiki not found at $MEMORY_ROOT/macwiki"
fi

# macraw（原始文档）
if [ -d "$MEMORY_ROOT/macraw" ]; then
  echo "[wiki-backup] copying macraw ..."
  tar -czf "$BACKUP_DIR/macraw.tar.gz" -C "$MEMORY_ROOT" macraw 2>&1
  echo "[wiki-backup] macraw: $(tar -tzf "$BACKUP_DIR/macraw.tar.gz" | wc -l | tr -d ' ') entries"
else
  echo "[wiki-backup] WARN: macraw not found at $MEMORY_ROOT/macraw"
fi

# 保留最近 8 周的备份（约 2 个月），更早的删除
echo "[wiki-backup] pruning backups older than 8 weeks ..."
PRUNED=0
while IFS= read -r old_dir; do
  rm -rf "$old_dir" && PRUNED=$((PRUNED + 1))
done < <(ls -1dt "$BACKUP_ROOT"/*/ 2>/dev/null | tail -n +9)
echo "[wiki-backup] pruned $PRUNED old backup(s)"

# 写元数据
cat > "$BACKUP_DIR/manifest.txt" << EOF
wiki-weekly-backup $TS
macwiki entries: $(tar -tzf "$BACKUP_DIR/macwiki.tar.gz" 2>/dev/null | wc -l | tr -d ' ')
macraw entries: $(tar -tzf "$BACKUP_DIR/macraw.tar.gz" 2>/dev/null | wc -l | tr -d ' ')
host: $(hostname)
EOF

echo "[wiki-backup] done: $BACKUP_DIR"
ls -lh "$BACKUP_DIR/"
