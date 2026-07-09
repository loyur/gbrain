#!/usr/bin/env python3
"""Fix broken raw provenance links in compiled wiki files.

Usage:
  python3 fix_provenance.py [--compiled-dir DIR] [--raw-root DIR]

Strategies for resolving broken paths:
1. Direct path check
2. Subdir remapping (daily-digest→raw/每日信息汇总, etc.)
3. Stock code extraction + lookup (002064.SZ → raw/个股分析/002064.SZ-*.md)
4. Numeric ID extraction + lookup (trailing -NNNNNN)
5. Basename glob (case insensitive) across all raw/ subdirs
6. Stock code prefix glob as last resort
"""

import os
import re
import glob
import sys
import time

COMPILED_DIR = os.path.expanduser(
    os.environ.get("MW_COMPILED_DIR",
        "~/.hermes/skills/rainevo/memory/macwiki/finance")
)
MEMORY_ROOT = os.path.expanduser(
    os.environ.get("MW_MEMORY_ROOT",
        "~/.hermes/skills/rainevo/memory")
)
RAW_FINANCE_DIR = os.path.join(MEMORY_ROOT, "macraw/finance")

SUBDIR_MAP = {
    "daily-digest": "raw/每日信息汇总",
    "stock-analysis": "raw/个股分析",
    "archive": "raw/archive",
    "retail-sentiment": "raw/散户情绪",
    "stock": "raw/个股分析",
    "other-news": "raw/每日信息汇总",
}

# Pre-built indexes
RAW_FILE_MAP = {}    # basename (lower) -> [rel_paths]
RAW_STOCK_MAP = {}   # stock_code -> [rel_paths]
RAW_ID_MAP = {}      # numeric_id -> [rel_paths]


def build_raw_index(raw_root):
    """Pre-index all raw files for fast lookup."""
    raw_dir = os.path.join(raw_root, "raw")
    if not os.path.isdir(raw_dir):
        print(f"WARNING: raw dir not found: {raw_dir}")
        return 0
    count = 0
    for root, dirs, files in os.walk(raw_dir):
        for f in files:
            if not f.endswith(".md"):
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, raw_root)
            basename = f.lower()
            RAW_FILE_MAP.setdefault(basename, []).append(rel)
            stock_match = re.match(r'^(\d{6}\.(?:SZ|SH))', f, re.IGNORECASE)
            if stock_match:
                code = stock_match.group(1).upper()
                RAW_STOCK_MAP.setdefault(code, []).append(rel)
            id_match = re.search(r'-(\d{5,6})\.md$', f)
            if id_match:
                RAW_ID_MAP.setdefault(id_match.group(1), []).append(rel)
            count += 1
    print(f"Indexed {count} raw files ({len(RAW_STOCK_MAP)} stock codes, {len(RAW_ID_MAP)} IDs)")
    return count


def find_raw_file(path_str):
    """Try multiple strategies to locate a raw file."""
    if not path_str or not isinstance(path_str, str):
        return None
    basename = os.path.basename(path_str)

    # 1) Direct path
    full = os.path.join(MEMORY_ROOT, path_str)
    if os.path.isfile(full):
        return full

    # 2) Subdir remapping
    rel = path_str
    for prefix in ("macraw/finance/", "MacClaw/finance/"):
        if rel.startswith(prefix):
            rel = rel[len(prefix):]
            break
    for old, new in SUBDIR_MAP.items():
        if rel.startswith(old + "/"):
            mapped = os.path.join(MEMORY_ROOT, "macraw/finance", new, rel[len(old)+1:])
            if os.path.isfile(mapped):
                return mapped

    # 3) Stock code lookup
    stock_match = re.search(r'(\d{6}\.(?:SZ|SH))', basename)
    if stock_match:
        code = stock_match.group(1).upper()
        if code in RAW_STOCK_MAP:
            for c in RAW_STOCK_MAP[code]:
                if os.path.basename(c).startswith(code + "-"):
                    return os.path.join(MEMORY_ROOT, c)
            return os.path.join(MEMORY_ROOT, RAW_STOCK_MAP[code][0])

    # 4) Numeric ID lookup
    id_match = re.search(r'-(\d{5,6})\.md$', basename)
    if id_match and id_match.group(1) in RAW_ID_MAP:
        return os.path.join(MEMORY_ROOT, RAW_ID_MAP[id_match.group(1)][0])

    # 5) Basename glob
    if basename.lower() in RAW_FILE_MAP:
        return os.path.join(MEMORY_ROOT, RAW_FILE_MAP[basename.lower()][0])

    # 6) Stock code prefix glob
    code6_match = re.match(r'^(\d{6})', basename)
    if code6_match:
        pattern = os.path.join(RAW_FINANCE_DIR, "raw", "**", f"{code6_match.group(1)}*")
        matches = glob.glob(pattern, recursive=True)
        if matches:
            return matches[0]

    return None


def extract_raw_file_entries(content):
    """Extract all raw_file: values from frontmatter."""
    fm_match = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if not fm_match:
        return []
    return [
        {"indent": m.group(1), "value": m.group(2).strip().strip("'\""), "line": m.group(0)}
        for m in re.finditer(r'^(\s*)raw_file:\s*(.+)$', fm_match.group(1), re.MULTILINE)
        if m.group(2).strip().strip("'\"")
    ]


def main():
    start = time.time()

    # Parse optional args
    global COMPILED_DIR, MEMORY_ROOT, RAW_FINANCE_DIR
    args = sys.argv[1:]
    for i, arg in enumerate(args):
        if arg == "--compiled-dir" and i + 1 < len(args):
            COMPILED_DIR = args[i + 1]
        elif arg == "--raw-root" and i + 1 < len(args):
            MEMORY_ROOT = args[i + 1]
            RAW_FINANCE_DIR = os.path.join(MEMORY_ROOT, "macraw/finance")

    build_raw_index(RAW_FINANCE_DIR)

    compiled_files = [
        os.path.join(root, f)
        for root, _, files in os.walk(COMPILED_DIR)
        for f in files if f.endswith(".md")
    ]
    print(f"Scanning {len(compiled_files)} compiled files...")

    broken, fix_log = [], []
    modified_count = missing_count = fixed_count = ok_count = missing_paths = 0

    for fpath in sorted(compiled_files):
        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        entries = extract_raw_file_entries(content)
        if not entries:
            continue

        modified, any_missing = False, False
        for entry in entries:
            old_val = entry["value"]
            resolved = find_raw_file(old_val)
            if resolved is None:
                broken.append((fpath, old_val))
                any_missing = True
            else:
                fixed_rel = os.path.relpath(resolved, MEMORY_ROOT)
                if fixed_rel != old_val:
                    new_line = f"{entry['indent']}raw_file: {fixed_rel}"
                    content = content.replace(entry["line"], new_line, 1)
                    fix_log.append((os.path.relpath(fpath, COMPILED_DIR), old_val, fixed_rel))
                    fixed_count += 1
                    modified = True
                else:
                    ok_count += 1

        has_missing = bool(re.search(r'^\s*raw_missing:\s*true', content, re.MULTILINE))
        if any_missing and not has_missing:
            content = content.replace("\n---\n", "\nraw_missing: true\n---\n", 1) if not has_missing else content
            missing_count += 1
            modified = True
        elif not any_missing and has_missing:
            content = re.sub(r'^\s*raw_missing:\s*true\n?', '', content, flags=re.MULTILINE)
            modified = True

        if modified:
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(content)
            modified_count += 1

    broken_unique = list(dict.fromkeys(broken))
    elapsed = time.time() - start

    # Re-scan
    broken_after = []
    for fpath in compiled_files:
        with open(fpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        for entry in extract_raw_file_entries(content):
            if not find_raw_file(entry["value"]):
                broken_after.append((fpath, entry["value"]))

    broken_after_unique = list(dict.fromkeys(broken_after))

    # Summary
    print(f"\nBefore: {len(broken_unique)} broken | Fixed: {fixed_count} | OK: {ok_count}")
    print(f"After:  {len(broken_after_unique)} broken | Modified: {modified_count} files")
    print(f"Time: {elapsed:.1f}s")

    return 0 if len(broken_after_unique) <= len(broken_unique) else 1


if __name__ == "__main__":
    sys.exit(main())
