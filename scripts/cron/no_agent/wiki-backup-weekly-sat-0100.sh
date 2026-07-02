#!/usr/bin/env bash
# wiki-backup-weekly: 每周六 01:00 把 macwiki + macraw 备份到外置硬盘
# 触发：cron job wiki-backup-weekly-sat-0100（no-agent）
# 成功静默，出错报告模式
set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
MEMORY_ROOT="$WORKSPACE/skills/rainevo/memory"
EXTERNAL_DRIVE="/Volumes/OpenClawModelTuningData"
BACKUP_ROOT="$EXTERNAL_DRIVE/hermes-archive/wiki-weekly-backups"
TS="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="$BACKUP_ROOT/$TS"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/wiki-backup-weekly_${stamp}.log"

# 外置硬盘未挂载 → 静默退出（无 stdout，cron 自动吞掉）
if [ ! -d "$EXTERNAL_DRIVE" ]; then
  exit 0
fi

mkdir -p "$BACKUP_DIR" 2>&1

ERRORS=""

#-------- macwiki --------
if [ -d "$MEMORY_ROOT/macwiki" ]; then
  if ! tar -czf "$BACKUP_DIR/macwiki.tar.gz" -C "$MEMORY_ROOT" macwiki 2>/dev/null; then
    ERRORS="${ERRORS}[ERROR] macwiki tar failed\n"
  fi
else
  ERRORS="${ERRORS}[WARN] macwiki not found at $MEMORY_ROOT/macwiki\n"
fi

#-------- macraw --------
if [ -d "$MEMORY_ROOT/macraw" ]; then
  if ! tar -czf "$BACKUP_DIR/macraw.tar.gz" -C "$MEMORY_ROOT" macraw 2>/dev/null; then
    ERRORS="${ERRORS}[ERROR] macraw tar failed\n"
  fi
else
  ERRORS="${ERRORS}[WARN] macraw not found at $MEMORY_ROOT/macraw\n"
fi

#-------- prune 备份（保留最近 8 周，删除更早的）--------
PRUNED=0
while IFS= read -r old_dir; do
  rm -rf "$old_dir" 2>/dev/null && PRUNED=$((PRUNED + 1))
done < <(ls -1dt "$BACKUP_ROOT"/*/ 2>/dev/null | tail -n +9)

#-------- 写元数据 manifest（静默） --------
cat > "$BACKUP_DIR/manifest.txt" << EOF
wiki-weekly-backup $TS
macwiki entries: $(tar -tzf "$BACKUP_DIR/macwiki.tar.gz" 2>/dev/null | wc -l | tr -d ' ')
macraw entries: $(tar -tzf "$BACKUP_DIR/macraw.tar.gz" 2>/dev/null | wc -l | tr -d ' ')
host: $(hostname)
EOF

#-------- 有错误则输出摘要到 stdout（cron 投递），否则静默 --------
if [ -n "$ERRORS" ]; then
  echo "[wiki-backup] backup completed with issues: $ERRORS"
fi
exit 0
