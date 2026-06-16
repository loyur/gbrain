#!/bin/bash
# 包装器：正确设置 PYTHONPATH 后运行 fused_report
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$SCRIPT_DIR"
export PYTHONPATH="$WORKSPACE:${PYTHONPATH:-}"
exec "${PYTHON_BIN:-$SCRIPT_DIR/venv/bin/python}" -c "
import sys
sys.path.insert(0, '$WORKSPACE')
from skills.SupremeFormless.analysis.fused_report.daily_21 import main
sys.exit(main())
" "$@"
