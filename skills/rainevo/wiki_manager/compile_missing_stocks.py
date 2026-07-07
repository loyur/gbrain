#!/usr/bin/env python3
"""Targeted compilation of missing canonical stock pages.

Compiles the 12 stocks that have raw files but no compiled canonical page.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))))

from pathlib import Path
from skills.rainevo.wiki_manager.stock_merge import _process_stock_raw_group as _stock_process_stock_raw_group
from skills.rainevo.wiki_manager.batch import _process_raw_file as _batch_process_raw_file
from skills.rainevo.wiki_manager.compiler import (
    _stock_raw_groups,
    _load_compiled_state,
    _save_compiled_state,
    _source_needs_compile,
    _content_hash,
    _record_compiled_state,
    _wait_inter_file,
    load_context_seed_context,
    WIKI_ROOT,
    DomainConfig,
    maybe_update_hot_index_after_compile,
)
from skills.rainevo.wiki_manager.core import ensure_dir, get_domain_config
import threading

# Config
DOMAIN = "finance"
CATEGORY = "个股分析"
source_root = WIKI_ROOT.parent / "macraw" / DOMAIN / "raw"
target_root = WIKI_ROOT / DOMAIN
ensure_dir(target_root / CATEGORY)

config = get_domain_config(DOMAIN)

# The 12 missing stocks (code -> expected compiled filename)
MISSING_CODES = [
    "002081.SZ",  # 金螳螂
    "002181.SZ",  # 粤传媒
    "002512.SZ",  # ST达华
    "002519.SZ",  # 银河电子
    "300366.SZ",  # ST创意
    "301630.SZ",  # 同宇新材
    "600103.SH",  # 青山纸业
    "600227.SH",  # 赤天化
    "600338.SH",  # 西藏珠峰
    "600624.SH",  # ST复华
    "603096.SH",  # 新经典
    "603123.SH",  # 翠微股份
]

# Collect all raw files
all_raw_files = sorted(
    path for path in source_root.rglob("*.md") if path.is_file()
)

# Group by stock code
stock_index = _stock_raw_groups(all_raw_files)

print(f"Total raw files: {len(all_raw_files)}")
print(f"Total stock groups: {len(stock_index)}")

compile_state = _load_compiled_state(DOMAIN)
state_lock = threading.Lock()
system_context = load_context_seed_context(None)

results = {"compiled": [], "skipped": [], "failed": []}

for code in MISSING_CODES:
    raw_paths = stock_index.get(code)
    if not raw_paths:
        print(f"\n[SKIP] {code}: no raw files found in stock_index")
        results["skipped"].append({"code": code, "reason": "no_raw_files"})
        continue

    # Check if already compiled
    already_compiled_path = target_root / CATEGORY / f"{code}-{raw_paths[0].stem.split('-', 1)[-1]}.md" 
    
    print(f"\n{'='*60}")
    print(f"[PROCESS] {code}: {len(raw_paths)} raw files")
    for rp in raw_paths:
        print(f"  raw: {rp}")
    
    # Check if compiled already exists
    for rp in raw_paths:
        if not _source_needs_compile(rp, target_root, compile_state, domain=DOMAIN):
            print(f"  -> already up-to-date per compile_state")
            results["skipped"].append({"code": code, "reason": "already_compiled"})
            break
    else:
        try:
            result = _stock_process_stock_raw_group(
                raw_paths,
                config=config,
                source_root=source_root,
                target_root=target_root,
                category=CATEGORY,
                compile_state=compile_state,
                state_lock=state_lock,
                dry_run=False,
                inter_file_delay=0.1,
                system_context=system_context,
                content_hash=_content_hash,
                record_compiled_state=_record_compiled_state,
                process_raw_file=_batch_process_raw_file,
                wait_inter_file=_wait_inter_file,
            )
            if isinstance(result, list):
                for r in result:
                    if r and "error" in r:
                        results["failed"].append(r)
                    elif r:
                        results["compiled"].append(r)
            elif result:
                if "error" in result:
                    results["failed"].append(result)
                else:
                    results["compiled"].append(result)
        except Exception as e:
            import traceback
            results["failed"].append({"code": code, "error": str(e), "traceback": traceback.format_exc()})
            print(f"  [ERROR] {code}: {e}")

# Save compile state
if results["compiled"]:
    _save_compiled_state(compile_state, DOMAIN)

# Update hot/index after real compiled files
if results["compiled"]:
    compiled_items = [{"compiled": r} if isinstance(r, str) else {"compiled": str(r.get("compiled", ""))} for r in results["compiled"]]
    hot_result = maybe_update_hot_index_after_compile(
        domain=DOMAIN,
        target_root=target_root,
        canonical_compiled_dir=config.compiled_dir,
        dry_run=False,
        compiled_items=compiled_items,
    )
    if hot_result:
        print(f"[hot-index] {hot_result}", flush=True)

print(f"\n{'='*60}")
print(f"SUMMARY:")
print(f"  Compiled: {len(results['compiled'])}")
print(f"  Skipped:  {len(results['skipped'])}")
print(f"  Failed:   {len(results['failed'])}")

for r in results["compiled"]:
    print(f"  OK:   {r.get('stock_code','?')} -> {r.get('compiled','?')}")
for r in results["skipped"]:
    print(f"  SKIP: {r.get('code','?')}: {r.get('reason','?')}")
for r in results["failed"]:
    print(f"  FAIL: {r.get('stock_code','?') or r.get('code','?')}: {r.get('error','?')}")
