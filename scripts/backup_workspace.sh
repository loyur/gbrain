#!/bin/bash
set -euo pipefail
DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="/tmp/hermes-backup/$DATE"
mkdir -p "$BACKUP_DIR"

HERMES_HOME="/Users/loyuruan/.hermes"

# 备份 dxwx 和 dayinxisheng 源码
tar -czf "$BACKUP_DIR/dxwx-src.tar.gz" -C "$HERMES_HOME" dxwx
tar -czf "$BACKUP_DIR/dayinxisheng-src.tar.gz" -C "$HERMES_HOME" skills/dayinxisheng

# 备份 memory
tar -czf "$BACKUP_DIR/hermes-memory.tar.gz" -C "$HERMES_HOME" memory

# 备份 config
tar -czf "$BACKUP_DIR/hermes-config.tar.gz" -C "/Users/loyuruan/.hermes" config.yaml cron

echo "Backup complete: $BACKUP_DIR"
ls -lh "$BACKUP_DIR"
