#!/usr/bin/env python3
"""Add [[wikilinks]] to compiled wiki files for gbrain link building.

Strategy:
1. Scan sector pages for related_stocks in frontmatter
2. Add "## 关联个股" wikilinks section to sector pages
3. Add "## 所属板块" wikilinks section to stock pages
4. Cross-link between sector pages (e.g., AI ↔ 半导体)

Does NOT modify raw/ files - only compiled/ files.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

import yaml

from ._shared import WORKSPACE_ROOT

WORKSPACE = WORKSPACE_ROOT
COMPILED_DIRS = {
    "finance": WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "compiled",
    "ai": WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "ai" / "compiled",
}

# Sector directory names → display name
SECTOR_DIRS = {
    "AI板块": "AI板块",
    "半导体": "半导体板块",
    "半导体板块": "半导体板块",
    "新能源": "新能源板块",
    "新能源板块": "新能源板块",
    "消费": "消费医药",
    "消费医药": "消费医药",
    "生物医药": "生物医药",
    "材料": "材料",
    "行业研究": "行业研究",
}

# Sector cross-reference pairs (bidirectional)
SECTOR_CROSS_REFS = {
    "AI板块": ["半导体板块", "新能源板块"],
    "半导体板块": ["AI板块", "材料"],
    "新能源板块": ["AI板块", "材料"],
    "消费医药": ["生物医药"],
    "生物医药": ["消费医药"],
    "材料": ["半导体板块", "新能源板块"],
}


def parse_frontmatter(text: str) -> Tuple[dict, str]:
    """Parse YAML frontmatter from markdown text."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("---", 3)
    if end < 0:
        return {}, text
    fm_text = text[3:end]
    try:
        fm = yaml.safe_load(fm_text) or {}
    except Exception:
        fm = {}
    body = text[end + 3:].strip()
    return fm, body


def has_section(body: str, section_name: str) -> bool:
    """Check if body already has a section with given heading."""
    pattern = rf"^##\s+{re.escape(section_name)}\s*$"
    return bool(re.search(pattern, body, re.MULTILINE))


def build_stock_link(stock_ref: str) -> str:
    """Build a wikilink for a stock reference like '000063.SZ-中兴通讯'."""
    return f"- [[{stock_ref}]]"


def build_sector_link(sector_name: str) -> str:
    """Build a wikilink for a sector."""
    return f"- [[{sector_name}]]"


def add_section_to_content(content: str, section_heading: str, links: List[str]) -> str:
    """Add a new section with wikilinks to content, before Manual Notes or at end."""
    if not links:
        return content

    section_text = f"\n\n## {section_heading}\n\n" + "\n".join(links) + "\n"

    # Insert before "## Manual Notes" if it exists
    insert_markers = ["## Manual Notes", "## 手动笔记", "<!-- AUTO-GENERATED"]
    insert_pos = len(content)
    for marker in insert_markers:
        pos = content.find(marker)
        if pos >= 0 and pos < insert_pos:
            insert_pos = pos

    return content[:insert_pos].rstrip() + section_text + "\n\n" + content[insert_pos:]


def scan_sector_pages(compiled_dir: Path) -> Dict[str, dict]:
    """Scan for sector pages with related_stocks in frontmatter.

    Scans ALL directories (not just predefined sector dirs) to find
    any file that has related_stocks in its frontmatter.
    """
    sectors = {}
    for md_file in compiled_dir.rglob("*.md"):
        if md_file.name in ("index.md", "log.md"):
            continue
        try:
            text = md_file.read_text(encoding="utf-8")
            fm, body = parse_frontmatter(text)
            related_stocks = fm.get("related_stocks", [])
            if related_stocks:
                # Determine display name from parent dir or frontmatter
                parent_dir = md_file.parent.name
                display_name = SECTOR_DIRS.get(parent_dir, parent_dir)
                sectors[str(md_file)] = {
                    "path": md_file,
                    "display_name": display_name,
                    "file_stem": md_file.stem,
                    "related_stocks": related_stocks,
                    "title": fm.get("title", md_file.stem),
                }
        except Exception:
            continue
    return sectors


def scan_stock_pages(compiled_dir: Path) -> Dict[str, Path]:
    """Scan for stock pages in 个股分析 directory."""
    stocks_dir = compiled_dir / "个股分析"
    if not stocks_dir.exists():
        return {}
    stock_map = {}
    for md_file in stocks_dir.glob("*.md"):
        if md_file.name in ("index.md", "log.md"):
            continue
        # Extract stock code from filename like "000063.SZ-中兴通讯.md"
        stem = md_file.stem
        stock_map[stem] = md_file
    return stock_map


def process_sectors(compiled_dir: Path, dry_run: bool = False) -> Tuple[int, int]:
    """Add wikilinks from sector pages to their related stocks and other sectors."""
    sectors = scan_sector_pages(compiled_dir)
    sector_names = {info["display_name"] for info in sectors.values()}

    added = 0
    skipped = 0

    for file_path_str, info in sectors.items():
        try:
            text = info["path"].read_text(encoding="utf-8")
            fm, body = parse_frontmatter(text)

            # Build stock links
            stock_links = [build_stock_link(s) for s in info["related_stocks"][:50]]  # Limit to 50

            # Build sector cross-reference links
            cross_refs = SECTOR_CROSS_REFS.get(info["display_name"], [])
            sector_links = [build_sector_link(s) for s in cross_refs if s in sector_names]

            all_links = stock_links + sector_links

            if not all_links:
                skipped += 1
                continue

            # Check if already has the section
            if has_section(body, "关联知识") or has_section(body, "关联个股"):
                skipped += 1
                continue

            new_content = add_section_to_content(text, "关联知识", all_links)

            if not dry_run:
                info["path"].write_text(new_content, encoding="utf-8")

            added += 1
            print(f"  {'[DRY] ' if dry_run else ''}Added {len(all_links)} links to {info['path'].name}")
        except Exception as e:
            print(f"  [ERROR] {info['path'].name}: {e}", file=sys.stderr)
            skipped += 1

    return added, skipped


def process_stocks(compiled_dir: Path, dry_run: bool = False) -> Tuple[int, int]:
    """Add wikilinks from stock pages to their parent sectors."""
    sectors = scan_sector_pages(compiled_dir)
    stock_pages = scan_stock_pages(compiled_dir)

    # Build reverse map: stock_stem → list of sector display names
    stock_to_sectors: Dict[str, List[str]] = {}
    for info in sectors.values():
        for stock_ref in info["related_stocks"]:
            stock_to_sectors.setdefault(stock_ref, []).append(info["display_name"])

    added = 0
    skipped = 0

    for stock_stem, sector_names in stock_to_sectors.items():
        if stock_stem not in stock_pages:
            continue

        stock_path = stock_pages[stock_stem]
        try:
            text = stock_path.read_text(encoding="utf-8")
            fm, body = parse_frontmatter(text)

            if has_section(body, "所属板块") or has_section(body, "关联知识"):
                skipped += 1
                continue

            sector_links = [build_sector_link(s) for s in set(sector_names)]

            if not sector_links:
                skipped += 1
                continue

            new_content = add_section_to_content(text, "所属板块", sector_links)

            if not dry_run:
                stock_path.write_text(new_content, encoding="utf-8")

            added += 1
            if added % 100 == 0:
                print(f"  Progress: {added} stock pages updated...")
        except Exception as e:
            print(f"  [ERROR] {stock_path.name}: {e}", file=sys.stderr)
            skipped += 1

    return added, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add internal wikilinks to compiled wiki files")
    parser.add_argument("--domain", choices=["finance", "ai", "all"], default="finance")
    parser.add_argument("--dry-run", action="store_true", help="Preview without modifying files")
    parser.add_argument("--sectors-only", action="store_true", help="Only process sector pages")
    parser.add_argument("--stocks-only", action="store_true", help="Only process stock pages")
    args = parser.parse_args(argv)

    domains = ["finance"] if args.domain == "finance" else (["ai", "finance"] if args.domain == "all" else ["ai"])

    total_added = 0
    total_skipped = 0

    for domain in domains:
        compiled_dir = COMPILED_DIRS[domain]
        if not compiled_dir.exists():
            print(f"[{domain}] Compiled dir not found: {compiled_dir}")
            continue

        print(f"\n=== [{domain}] Processing compiled wiki files ===")

        if not args.stocks_only:
            print(f"\n[{domain}] Phase 1: Sector pages → stock links")
            a, s = process_sectors(compiled_dir, dry_run=args.dry_run)
            print(f"  Added: {a}, Skipped: {s}")
            total_added += a
            total_skipped += s

        if not args.sectors_only:
            print(f"\n[{domain}] Phase 2: Stock pages → sector links")
            a, s = process_stocks(compiled_dir, dry_run=args.dry_run)
            print(f"  Added: {a}, Skipped: {s}")
            total_added += a
            total_skipped += s

    print(f"\n{'='*60}")
    print(f"TOTAL: Added={total_added}, Skipped={total_skipped}")
    print(f"{'='*60}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
