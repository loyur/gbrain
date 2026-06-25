#!/bin/bash
# rainevo_sync_stock_themes.sh — 薄包装，转发到 skill 内部的 cron 脚本
# 被 hermes cron 的加固包装（scripts/cron/no_agent/<uuid>.sh）调用
set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
exec bash "$WORKSPACE/skills/rainevo/cron/sync_stock_themes.sh" "$@"
