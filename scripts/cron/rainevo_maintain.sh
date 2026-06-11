#!/bin/bash
set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
exec bash "$WORKSPACE/skills/rainevo/cron/maintain.sh" "$@"
