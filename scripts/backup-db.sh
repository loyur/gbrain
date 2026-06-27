#!/usr/bin/env bash
set -euo pipefail

# ── Config ──────────────────────────────────────────────
HERMES_HOME="$HOME/.hermes"
BACKUP_DIR="$HERMES_HOME/backups"
LOG_FILE="$HERMES_HOME/logs/backup-db.log"
RETENTION_DAYS=7
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
PGDUMP="/opt/homebrew/opt/postgresql@17/bin/pg_dump"
PG_HOST="127.0.0.1"
PG_PORT="5432"

# databases to backup — format "db:pguser"（本地 trust 认证，各库按 owner 用户 dump）
#   dayinxisheng   owner=loyu
#   supremeformless owner=loyuruan  ← news 源库（news_data 表）
DBS=("dayinxisheng:loyu" "supremeformless:loyuruan")

# ── Ensure dirs exist ──────────────────────────────────
mkdir -p "$BACKUP_DIR" "$(dirname "$LOG_FILE")"

# ── Log helper ─────────────────────────────────────────
log() {
  local msg="[$(date '+%Y-%m-%d %H:%M:%S')] $*"
  echo "$msg" >> "$LOG_FILE"
  echo "$msg"
}

# ── Backup each database ──────────────────────────────
FAILED=0
for ENTRY in "${DBS[@]}"; do
  DB="${ENTRY%%:*}"
  PG_USER="${ENTRY##*:}"
  BACKUP_FILE="$BACKUP_DIR/${DB}-${TIMESTAMP}.sql.gz"
  log "START backup: $DB (user=$PG_USER) → $BACKUP_FILE"

  if $PGDUMP -h "$PG_HOST" -p "$PG_PORT" -U "$PG_USER" -Fp "$DB" | gzip > "$BACKUP_FILE"; then
    SIZE=$(du -h "$BACKUP_FILE" | cut -f1)
    log "OK  $DB backup done ($SIZE)"
  else
    log "FAIL  $DB backup failed!"
    FAILED=1
    rm -f "$BACKUP_FILE"
  fi
done

# ── Purge old backups ──────────────────────────────────
for ENTRY in "${DBS[@]}"; do
  DB="${ENTRY%%:*}"
  DELETED=$(find "$BACKUP_DIR" -name "${DB}-*.sql.gz" -mtime +${RETENTION_DAYS} -delete -print | wc -l | tr -d ' ')
  log "PURGE $DB: removed=$DELETED old backups (> ${RETENTION_DAYS} days)"
done

if [ "$FAILED" -eq 0 ]; then
  log "DONE - all databases backed up successfully"
  exit 0
else
  log "DONE - some backups FAILED"
  exit 1
fi
