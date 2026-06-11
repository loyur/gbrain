#!/usr/bin/env python3
"""
Finance Compiled naming governance — Batch 2 executor.
Processes reclassify plan items: merge stock wikis and reclassify non-stock pages.
"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

COMPILED = Path("skills/rainevo/memory/MacClaw/finance/compiled")
PLAN_FILE = Path("reports/agent_artifacts/finance-compiled-naming-audit/reclassify-plan-20260530T211232.jsonl")
OUTPUT_DIR = Path("reports/agent_artifacts/finance-compiled-naming-audit")

# Allowed top-level categories
ALLOWED_TOP = {
    "个股分析", "AI算力", "新能源", "消费医药", "高端制造", "周期行业",
    "金融地产", "行业基本面研究", "宏观研究", "宏观分析", "市场热点",
    "每日信息汇总", "小作文", "投资复盘", "方法论", "QMT实盘",
    "交易规则", "系统运维"
}

# Categories where date/event-based sequence pages are allowed
SEQUENCE_CATS = {"每日信息汇总", "小作文", "宏观分析", "市场热点", "投资复盘"}


def extract_stock_code_from_path(src_path):
    """Extract stock code from a nested path like 个股分析/北交所/830XXX.BJ-xxx.md"""
    # Look for pattern like XXXXXX.XX in filename
    m = re.search(r'(\d{6}\.\w{2})', src_path)
    if m:
        return m.group(1)
    return None


def extract_stock_code_from_content(content):
    """Try to extract stock code from file content (first few lines)."""
    lines = content[:500]
    m = re.search(r'(\d{6}\.\w{2})', lines)
    if m:
        return m.group(1)
    return None


def determine_target_concept(src_path, content):
    """For reextract_classify_to_target_wiki, determine the target concept file name."""
    # Extract the concept name from the source path
    parts = src_path.split('/')
    if len(parts) < 2:
        return None

    top_cat = parts[0]

    # If the file is in a sub-directory, use the sub-directory name as concept
    if len(parts) >= 3:
        # e.g., AI算力/AI芯片/xxx.md -> concept is AI芯片
        subdir = parts[1]
        # Check if the subdir is a valid concept
        return subdir

    # If at top level but not a valid wiki name, need to determine from content
    return None


def find_existing_target(target_path):
    """Check if target wiki already exists."""
    full = COMPILED / target_path
    if full.exists():
        return full
    return None


def merge_content(existing_content, new_content, source_path):
    """Merge new content into existing content, avoiding duplicates."""
    # Simple merge: append new content with separator if not already present
    # Check if the source content is already covered
    new_lines = [l.strip() for l in new_content.split('\n') if l.strip()]
    existing_lines = [l.strip() for l in existing_content.split('\n') if l.strip()]

    # Check for significant overlap
    overlap = 0
    for line in new_lines[:20]:
        if line in existing_lines:
            overlap += 1

    if overlap > min(10, len(new_lines[:20])):
        # Already substantially covered
        return existing_content, "covered"

    # Append with section separator
    separator = f"\n\n---\n\n<!-- 合并自: {source_path} -->\n\n"
    return existing_content + separator + new_content, "merged"


def process_item(item, dry_run=False):
    """Process a single plan item. Returns (status, detail)."""
    action = item['action']
    source_paths = item['source_paths']
    target_path = item.get('target_path', '')

    if action == 'manual_review':
        return 'skipped', 'manual_review'

    src_full = COMPILED / source_paths[0]

    if not src_full.exists():
        return 'skipped', 'source_not_found'

    # Read source content
    try:
        content = src_full.read_text(encoding='utf-8')
    except Exception as e:
        return 'error', f'read_error: {e}'

    if action == 'reextract_merge_stock_wiki':
        # Stock wiki merge - the source has a category suffix like 000001.SZ-平安银行-金融地产.md
        # and should be merged into the canonical 000001.SZ-平安银行.md
        src_stem = src_full.stem  # e.g., 000001.SZ-平安银行-金融地产

        # Find canonical target: remove category suffixes
        # Pattern: CODE.EX-Name-Category -> CODE.EX-Name
        # Handle various formats: 000001.SZ-xxx, 00856.HK-xxx, INTC.US-xxx, NVDA.US-xxx
        m = re.match(r'([A-Z0-9]+\.\w{2})[-_](.+)', src_stem)
        if not m:
            return 'error', f'cannot_parse_stock_filename: {src_stem}'

        code = m.group(1)
        remainder = m.group(2)  # e.g., 平安银行-金融地产 or 平安银行

        # The canonical name is the first part before any remaining category suffix
        # For stock names, we keep everything up to the last known category suffix
        # Known categories: 金融地产, 新能源, AI半导体, 消费, 医药, 周期, 军工, etc.
        cat_suffixes = ['金融地产', '新能源', 'AI半导体', '消费', '医药', '周期', '军工', '消费电子']
        name_part = remainder
        for suffix in cat_suffixes:
            if remainder.endswith('-' + suffix) or remainder.endswith('—' + suffix):
                name_part = remainder[:-(len(suffix)+1)]
                break

        if not name_part:
            name_part = remainder

        target_filename = f"{code}-{name_part}.md"
        target_full = COMPILED / "个股分析" / target_filename

        if target_full.exists() and target_full != src_full:
            # Merge into existing canonical page
            existing = target_full.read_text(encoding='utf-8')
            merged, status = merge_content(existing, content, source_paths[0])
            if not dry_run:
                target_full.write_text(merged, encoding='utf-8')
                src_full.unlink()
            return 'merged', f'{target_filename} ({status})'
        else:
            # Create new canonical page (target doesn't exist yet)
            if not dry_run:
                target_full.parent.mkdir(parents=True, exist_ok=True)
                target_full.write_text(content, encoding='utf-8')
                if src_full != target_full:
                    src_full.unlink()
            return 'created', target_filename

    elif action == 'reextract_classify_to_target_wiki':
        # Non-stock reclassification
        parts = source_paths[0].split('/')
        top_cat = parts[0]

        if top_cat not in ALLOWED_TOP:
            return 'error', f'disallowed_top_category: {top_cat}'

        # Determine target concept
        if len(parts) >= 3:
            # Has subdirectory - concept is the subdirectory name
            concept = parts[1]
        elif len(parts) == 2:
            # Already at correct level but might need renaming
            concept = parts[1].replace('.md', '')
        else:
            return 'error', 'cannot_determine_concept'

        # For sequence pages in allowed categories, keep the filename
        if top_cat in SEQUENCE_CATS and len(parts) == 2:
            # Already at correct level
            if not dry_run:
                pass  # No move needed
            return 'already_correct', source_paths[0]

        # Build target path
        target_full = COMPILED / top_cat / f"{concept}.md"

        if target_full.exists() and target_full != src_full:
            # Merge into existing
            existing = target_full.read_text(encoding='utf-8')
            merged, status = merge_content(existing, content, source_paths[0])
            if not dry_run:
                target_full.write_text(merged, encoding='utf-8')
                src_full.unlink()
            return 'merged', f'{top_cat}/{concept}.md ({status})'
        else:
            # Create new
            if not dry_run:
                target_full.parent.mkdir(parents=True, exist_ok=True)
                target_full.write_text(content, encoding='utf-8')
                if src_full != target_full:
                    src_full.unlink()
            return 'created', f'{top_cat}/{concept}.md'

    return 'unknown_action', action


def run_batch(categories=None, phases=None, dry_run=False, limit=None):
    """Run a batch of reclassification."""
    results = []
    stats = {'created': 0, 'merged': 0, 'skipped': 0, 'error': 0, 'already_correct': 0}

    count = 0
    with open(PLAN_FILE) as f:
        for line in f:
            item = json.loads(line)

            # Filter by phase
            if phases and item.get('phase') not in phases:
                continue

            # Filter by category
            if categories:
                src_cat = item['source_paths'][0].split('/')[0]
                if src_cat not in categories:
                    continue

            # Skip manual review
            if item['action'] == 'manual_review':
                stats['skipped'] += 1
                continue

            status, detail = process_item(item, dry_run=dry_run)
            stats[status] = stats.get(status, 0) + 1

            results.append({
                'source': item['source_paths'][0],
                'target': item.get('target_path', ''),
                'action': item['action'],
                'status': status,
                'detail': detail,
                'phase': item.get('phase', '')
            })

            count += 1
            if limit and count >= limit:
                break

            if count % 100 == 0:
                print(f"  Processed {count} items...", file=sys.stderr)

    return results, stats


def write_report(results, stats, batch_name):
    """Write batch report."""
    timestamp = datetime.now().strftime('%Y%m%dT%H%M%S')

    # JSONL report
    jsonl_path = OUTPUT_DIR / f"xuanwu-classify-batch2-{timestamp}.jsonl"
    with open(jsonl_path, 'w') as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    # Markdown summary
    md_path = OUTPUT_DIR / f"xuanwu-classify-batch2-{timestamp}.md"
    with open(md_path, 'w') as f:
        f.write(f"# Finance Compiled Batch 2 — {batch_name}\n\n")
        f.write(f"Generated: {datetime.now().isoformat()}\n\n")
        f.write("## Statistics\n\n")
        f.write(f"| Status | Count |\n|---|---|\n")
        for k, v in sorted(stats.items()):
            f.write(f"| {k} | {v} |\n")
        f.write(f"| **Total** | **{sum(stats.values())}** |\n\n")

        # Show errors
        errors = [r for r in results if r['status'] == 'error']
        if errors:
            f.write("## Errors\n\n")
            for e in errors:
                f.write(f"- `{e['source']}`: {e['detail']}\n")

        # Show created
        created = [r for r in results if r['status'] == 'created']
        if created:
            f.write(f"\n## Created ({len(created)} items)\n\n")
            for c in created[:50]:
                f.write(f"- `{c['source']}` → `{c['detail']}`\n")
            if len(created) > 50:
                f.write(f"- ... and {len(created) - 50} more\n")

        # Show merged
        merged = [r for r in results if r['status'] == 'merged']
        if merged:
            f.write(f"\n## Merged ({len(merged)} items)\n\n")
            for m in merged[:50]:
                f.write(f"- `{m['source']}` → `{m['detail']}`\n")
            if len(merged) > 50:
                f.write(f"- ... and {len(merged) - 50} more\n")

    print(f"\nReport written to:\n  {jsonl_path}\n  {md_path}")
    return jsonl_path, md_path


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Finance Compiled Batch 2 Executor')
    parser.add_argument('--dry-run', action='store_true', help='Preview without changes')
    parser.add_argument('--categories', nargs='*', help='Process only these categories')
    parser.add_argument('--phases', nargs='*', help='Process only these phases')
    parser.add_argument('--limit', type=int, help='Max items to process')
    parser.add_argument('--batch-name', default='batch', help='Name for this batch')
    args = parser.parse_args()

    os.chdir('/Users/loyuruan/.hermes')

    results, stats = run_batch(
        categories=args.categories,
        phases=args.phases,
        dry_run=args.dry_run,
        limit=args.limit
    )

    write_report(results, stats, args.batch_name)

    print(f"\nFinal stats: {json.dumps(stats, indent=2)}")
