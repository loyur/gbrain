#!/bin/bash
# rainevo_refresh_stock_themes_cache.sh — Refresh-only wrapper
# 专用于 rainevo-refresh-stock-themes-cache cron job
# 总是以 refresh 模式运行，不编辑 wiki
set -euo pipefail

export SYNC_THEMES_MODE=refresh
WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
exec bash "$WORKSPACE/skills/rainevo/cron/sync_stock_themes.sh" "$@"
