#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HERMES_HOME=$(cd "${SCRIPT_DIR}/../.." && pwd)

exec "${HERMES_HOME}/scripts/cron/no_agent/auto_evolution_dispatcher.sh" "$@"
