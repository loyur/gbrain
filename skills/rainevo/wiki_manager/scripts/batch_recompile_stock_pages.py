#!/usr/bin/env python3
"""
Batch recompile all existing stock compiled wiki pages.
Applies updated tag filtering and provenance cleanup from stock_merge.py.
"""

import json
import os
import sys
import time
from pathlib import Path

# Add rainevo and workspace skills to path
RAINEVO_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAINEVO_DIR))
PARENT_DIR = RAINEVO_DIR.parent  # skills -> workspace
sys.path.insert(0, str(PARENT_DIR))

# Also add the rainevo module dir
sys.path.insert(0, str(RAINEVO_DIR / '..'))  # skills

import datetime

from skills.rainevo.wiki_manager._shared import (
    load_markdown,
    dump_markdown,
    WORKSPACE_ROOT,
    get_domain_config,
    today_str,
    now_iso,
)
from skills.rainevo.wiki_manager.stock_merge import (
    _STOCK_NOISE_TAGS,
    _STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP,
    STOCK_CANONICAL_PAGE_KIND,
)


def _serialize_datetime(obj):
    """Recursively convert datetime objects to ISO strings in a dict/list."""
    if isinstance(obj, datetime.datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _serialize_datetime(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_serialize_datetime(v) for v in obj]
    return obj


def recompile_stock_page(path: Path) -> dict:
    """Recompile a single stock compiled page by applying tag filtering and provenance cleanup."""
    try:
        fm, body = load_markdown(path)
        if not fm:
            return {"path": str(path), "status": "skipped", "reason": "empty_or_no_frontmatter"}

        page_kind = fm.get("page_kind")
        if page_kind != STOCK_CANONICAL_PAGE_KIND:
            return {"path": str(path), "status": "skipped", "reason": f"not_canonical_stock: {page_kind}"}

        changes = {}

        # 1. Filter tags
        raw_tags = fm.get("tags", [])
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags] if raw_tags.strip() else []
        if isinstance(raw_tags, list):
            code = fm.get("stock_code", "")
            name = fm.get("stock_name", "")
            filtered_tags = [
                t for t in raw_tags
                if isinstance(t, str) and t.strip()
                and t.strip() not in _STOCK_NOISE_TAGS
                and t.strip() != code
                and t.strip() != name
            ]
            if len(filtered_tags) != len(raw_tags):
                removed = set(str(t).strip() for t in raw_tags) - set(str(t).strip() for t in filtered_tags)
                changes["tags_removed"] = list(removed)
                fm["tags"] = filtered_tags

        # 2. Serialize any datetime objects in the frontmatter
        fm = _serialize_datetime(fm)
        provenance = fm.get("provenance", {})
        if isinstance(provenance, dict):
            stripped_fields = [k for k in _STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP if k in provenance]
            if stripped_fields:
                for k in stripped_fields:
                    provenance.pop(k, None)
                changes["provenance_fields_stripped"] = stripped_fields
                fm["provenance"] = provenance

        # 3. Update timestamp
        fm["updated"] = today_str()
        if isinstance(provenance, dict):
            provenance["recompiled_at"] = now_iso()
            fm["provenance"] = provenance

        if not changes:
            return {"path": str(path), "status": "no_change"}

        # Write back
        content = dump_markdown(fm, body)
        path.write_text(content, encoding="utf-8")

        return {
            "path": str(path),
            "status": "updated",
            "changes": changes,
        }

    except Exception as exc:
        return {"path": str(path), "status": "error", "error": f"{type(exc).__name__}: {exc}"}


def main():
    config = get_domain_config("finance")
    stock_dir = config.compiled_dir / "个股分析"

    if not stock_dir.exists():
        print(f"ERROR: Stock compiled directory not found: {stock_dir}")
        sys.exit(1)

    md_files = sorted(stock_dir.glob("*.md"))
    print(f"Found {len(md_files)} .md files in {stock_dir}")
    print()

    total = len(md_files)
    updated = 0
    no_change = 0
    skipped = 0
    errors = 0
    error_files = []
    summary_changes = {
        "tags_filtered": 0,
        "provenance_stripped": 0,
    }

    for i, path in enumerate(md_files, 1):
        rel = path.relative_to(config.compiled_dir)
        result = recompile_stock_page(path)

        if result["status"] == "updated":
            updated += 1
            if "tags_removed" in result.get("changes", {}):
                summary_changes["tags_filtered"] += 1
            if "provenance_fields_stripped" in result.get("changes", {}):
                summary_changes["provenance_stripped"] += 1
            print(f"  [{i}/{total}] ✓ UPDATED: {rel}  {json.dumps(result.get('changes', {}), ensure_ascii=False)}")
        elif result["status"] == "no_change":
            no_change += 1
        elif result["status"] == "skipped":
            skipped += 1
            if i <= 5 or (total - i) < 5:
                print(f"  [{i}/{total}] - SKIPPED: {rel}  ({result.get('reason', '')})")
        elif result["status"] == "error":
            errors += 1
            error_files.append(result)
            print(f"  [{i}/{total}] ✗ ERROR: {rel}  {result.get('error', '')}", file=sys.stderr)

        if i % 100 == 0:
            print(f"  --- progress: {i}/{total} ---")
            sys.stdout.flush()

    # Summary
    print()
    print("=" * 60)
    print("  Batch Recompile Summary")
    print("=" * 60)
    print(f"  Total files scanned:  {total}")
    print(f"  Updated:              {updated}")
    print(f"  No changes needed:    {no_change}")
    print(f"  Skipped:              {skipped}")
    print(f"  Errors:               {errors}")
    print()
    print("  Change breakdown:")
    print(f"    Tags filtered:      {summary_changes['tags_filtered']}")
    print(f"    Provenance stripped: {summary_changes['provenance_stripped']}")

    if error_files:
        print()
        print("  Error list:")
        for ef in error_files:
            print(f"    - {ef['path']}: {ef.get('error', '')}")

    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
