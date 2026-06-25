#!/bin/bash
# rainevo_sync_stock_themes.sh — 薄包装，转发到 skill 内部的 cron 脚本
#
# 被 hermes cron 的加固包装（scripts/cron/no_agent/<uuid>.sh）调用
# 正式 cron 默认 apply 模式：
#   - rainevo-sync-stock-themes (周一 02:30):  默认 apply（也可显式 SYNC_THEMES_MODE=apply）
#   - rainevo-refresh-stock-themes-cache (周一 01:30): SYNC_THEMES_MODE=refresh
#
# 环境变量:
#   SYNC_THEMES_MODE     — apply|refresh|both (默认 apply)
#   SYNC_THEMES_PYTHON   — Python 解释器路径（默认 /opt/homebrew/bin/python3）

set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
exec bash "$WORKSPACE/skills/rainevo/cron/sync_stock_themes.sh" "$@"
