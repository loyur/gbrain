#!/bin/bash
# queue_stock_recompile_remaining.sh
# Queue the remaining stock recompile batches after the first batch finishes.

set -e
cd /Users/loyuruan/.hermes

TIMESTAMP=$(date +%Y%m%d-%H%M%S)
LOG_DIR="logs"
mkdir -p "$LOG_DIR"

echo "[$(date '+%H:%M:%S')] Queueing remaining stock recompile batches..."

# Step 1: Touch all raw stock files to trigger recompile (force compiler to see them as newer)
echo "[$(date '+%H:%M:%S')] Touching raw stock files..."
find skills/rainevo/memory/MacClaw/finance/raw/个股分析/ -name "*.md" -exec touch {} \; 2>/dev/null
echo "[$(date '+%H:%M:%S')] Touched raw files in raw/个股分析/"

# Also touch stock/ subdir files
if [ -d "skills/rainevo/memory/MacClaw/finance/raw/stock" ]; then
    find skills/rainevo/memory/MacClaw/finance/raw/stock/ -name "*.md" -exec touch {} \; 2>/dev/null
    echo "[$(date '+%H:%M:%S')] Touched raw files in raw/stock/"
fi

# Step 2: Remove compiled state for 个股分析 again (in case first batch partially restored it)
echo "[$(date '+%H:%M:%S')] Removing stock state entries from compiled_state..."
/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python3 -c "
import json
from pathlib import Path
state_path = Path('skills/rainevo/memory/.state/compiled_state_finance.json')
state = json.loads(state_path.read_text(encoding='utf-8'))
sources = state.get('sources', {})
keys = [k for k, v in sources.items() if isinstance(v, dict) and 
        (str(v.get('compiled', '') or '').startswith('finance/compiled/个股分析/') or 
         str(v.get('category', '') or '') == '个股分析')]
for k in keys:
    del sources[k]
from datetime import datetime, timezone
state['updated_at'] = datetime.now(timezone.utc).isoformat()
tmp = state_path.with_suffix('.tmp')
tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
import os
os.replace(tmp, state_path)
print(f'Removed {len(keys)} stock state entries, remaining: {len(sources)}')
"

# Step 3: Run the big compile batch
echo "[$(date '+%H:%M:%S')] Starting full stock recompile batch 2..."
/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python -m skills.rainevo.wiki_manager compile \
  --domain finance --category 个股分析 \
  --raw-dir "skills/rainevo/memory/MacClaw/finance/raw/个股分析" \
  --workers 4 --batch-size 3 \
  --max-jobs 999999 \
  --peak-behavior normal \
  --inter-file-delay 0 \
  --since "2020-01-01T00:00:00+08:00" \
  --run-id "stock-force-recompile-2-$TIMESTAMP" \
  >> "$LOG_DIR/stock_full_recompile_batch2.log" 2>&1

echo "[$(date '+%H:%M:%S')] Batch 2 completed with exit code $?"
