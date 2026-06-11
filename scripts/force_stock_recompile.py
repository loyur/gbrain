#!/usr/bin/env python3
"""Force full recompile of all 个股分析 stock pages.

Strategy:
1. Backup compiled state
2. Touch all raw stock files to make them "newer" than compiled (.bak files)
3. Remove all 个股分析 compiled state entries
4. Make compiled files older by touching them to a past date  
5. Run full compile with --since 2020-01-01 and --raw-dir specified
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]
STATE_PATH = WORKSPACE / "skills/rainevo/memory/.state/compiled_state_finance.json"
COMPILED_DIR = WORKSPACE / "skills/rainevo/memory/MacClaw/finance/compiled/个股分析"
RAW_DIR = WORKSPACE / "skills/rainevo/memory/MacClaw/finance/raw"
RAW_STOCK_DIR = RAW_DIR / "个股分析"
LOG_DIR = WORKSPACE / "logs"
VENV_PY = WORKSPACE / ".venv/bin/python"
TIMESTAMP = datetime.now().strftime("%Y%m%d-%H%M%S")


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def backup_state() -> Path:
    backup = STATE_PATH.with_suffix(f".backup-full-recompile.{TIMESTAMP}.json")
    shutil.copy2(STATE_PATH, backup)
    log(f"Backup: {backup}")
    return backup


def remove_stock_state() -> int:
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    sources = state.get("sources", {})
    keys = [k for k, v in sources.items() 
            if isinstance(v, dict) and 
            (str(v.get("compiled", "") or "").startswith("finance/compiled/个股分析/") or 
             str(v.get("category", "") or "") == "个股分析")]
    for k in keys:
        del sources[k]
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_PATH)
    log(f"Removed {len(keys)} stock state entries, remaining: {len(sources)}")
    return len(keys)


def touch_stock_raws():
    """Touch all raw stock files to current time."""
    count = 0
    for rf in sorted(RAW_STOCK_DIR.glob("**/*.md")):
        try:
            rf.touch(exist_ok=True)
            count += 1
        except OSError as e:
            log(f"  touch error: {rf} - {e}")
    log(f"Touched {count} raw stock files")
    
    # Also touch raw files in subdirectories of raw/stock/
    stock_sub = RAW_DIR / "stock"
    if stock_sub.exists():
        for code_dir in sorted(stock_sub.iterdir()):
            if code_dir.is_dir():
                for rf in sorted(code_dir.glob("*.md")):
                    try:
                        rf.touch(exist_ok=True)
                        count += 1
                    except OSError:
                        pass
    log(f"Touched {count} total raw files (including stock/ subdirs)")


def run_compile():
    """Run the full compile."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"stock_full_recompile_{TIMESTAMP}.log"
    
    cmd = [
        str(VENV_PY), "-m", "skills.rainevo.wiki_manager", "compile",
        "--domain", "finance",
        "--category", "个股分析",
        "--raw-dir", str(RAW_STOCK_DIR),
        "--workers", "4",
        "--batch-size", "3",
        "--max-jobs", "999999",
        "--peak-behavior", "normal",
        "--inter-file-delay", "0",
        "--since", "2020-01-01T00:00:00+08:00",
        "--run-id", f"stock-force-recompile-{TIMESTAMP}",
    ]
    
    log(f"Running: {' '.join(str(c) for c in cmd)}")
    log(f"Logging to: {log_file}")
    
    try:
        with open(log_file, "w") as f:
            proc = subprocess.run(
                cmd, cwd=str(WORKSPACE), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=14400,  # 4 hours
            )
            f.write(proc.stdout)
        
        log(f"Return code: {proc.returncode}")
        
        # Parse JSON result from output
        for line in proc.stdout.split("\n"):
            line = line.strip()
            if line.startswith("{"):
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict) and "finance" in parsed:
                        dom = parsed.get("finance", {})
                        log(f"Compiled: {dom.get('compiled_count', '?')}  Failed: {dom.get('failed_count', '?')}  Skipped: {dom.get('skipped_count', '?')}")
                        break
                except json.JSONDecodeError:
                    pass
        
        return proc.returncode
    except subprocess.TimeoutExpired:
        log("TIMEOUT after 4 hours")
        return 124
    except Exception as e:
        log(f"Error: {e}")
        return 1


def count_stock_compiled() -> int:
    return len([f for f in COMPILED_DIR.glob("*.md") 
                if f.name not in ("README.md", "_template.md", "index.md")])


def main():
    log("=" * 60)
    log("FULL STOCK FORCE RECOMPILE")
    log(f"Time: {datetime.now().isoformat()}")
    log("=" * 60)
    
    # Step 1: Backup
    log("Step 1: Backup compiled state...")
    backup_state()
    
    # Step 2: Remove stock state entries
    log("Step 2: Remove stock state entries...")
    removed = remove_stock_state()
    
    # Step 3: Touch all raw stock files
    log("Step 3: Touch raw stock files...")
    touch_stock_raws()
    
    # Step 4: Run compile
    log(f"Step 4: Run full compile (current compiled: {count_stock_compiled()})...")
    rc = run_compile()
    
    # Step 5: Results
    final_count = count_stock_compiled()
    log("=" * 60)
    log(f"RECOMPILE COMPLETE (rc={rc})")
    log(f"Compiled files: {final_count}")
    log("=" * 60)
    return rc


if __name__ == "__main__":
    sys.exit(main())
