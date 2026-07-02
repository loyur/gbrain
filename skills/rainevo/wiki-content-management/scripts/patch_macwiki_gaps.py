#!/usr/bin/env python3
"""Batch replace pure-template [!gap] placeholders in macwiki finance files."""
from __future__ import annotations
import re, sys
from pathlib import Path

WIKI_DIR = Path.home() / ".hermes/skills/rainevo/memory/macwiki/finance"
DRY_RUN = "--dry-run" in sys.argv

TEMPLATE_GAP_RE = re.compile(
    r'^> \[!gap\] 素材不足，缺少.*$',
    re.MULTILINE,
)
REPLACEMENT = "> [!data_missing] 当前素材中未收录该章节数据，待补充。"

def main() -> int:
    total_replaced = 0
    total_files = 0
    for md_path in sorted(WIKI_DIR.rglob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        new_text, count = TEMPLATE_GAP_RE.subn(REPLACEMENT, text)
        if count:
            total_files += 1
            total_replaced += count
            if DRY_RUN:
                print(f"[DRY-RUN] {md_path.relative_to(WIKI_DIR)}: {count} replacement(s)")
            else:
                md_path.write_text(new_text, encoding="utf-8")
                print(f"[OK] {md_path.relative_to(WIKI_DIR)}: {count} replacement(s)")

    print(f"\nTotal: {total_files} files, {total_replaced} replacements{' (DRY-RUN)' if DRY_RUN else ''}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
