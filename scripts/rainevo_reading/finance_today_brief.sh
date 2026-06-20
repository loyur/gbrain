#!/usr/bin/env bash
# Phase 1b: Generate today's finance briefing (for after-hours / evening push).
#
# Same as finance_daily_brief.sh but reads today's page.
# Usage: bash finance_today_brief.sh
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$SCRIPT_DIR/finance_daily_brief.sh" --today
