#!/usr/bin/env python3
"""Batch split oversized markdown files for Finance Wiki indexing.

All files > 65KB (tsvector limit) need splitting.
Output parts must be ≤ 800KB each.
"""

import os
import re
import sys
import shutil
from datetime import date
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parent
DEFAULT_BASE_DIR = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/finance/raw/finance_raw"
TARGET_BYTES = 819200  # 800KB - max output file size
TSVECTOR_LIMIT = 65535  # files exceeding this need splitting

SKIP_FILES = {
    "半导体-行业分析-中篇上.md",
    "半导体-行业分析-中篇下.md",
    "半导体-行业分析-上篇.md",
    "半导体-行业分析-下篇.md",
    "AI产业投资分析.md",
}

SKIP_SUFFIXES = {"-part", ".bak"}

def has_part_files(filepath):
    """Check if this file already has -partN.md counterparts."""
    stem = filepath.stem
    parent = filepath.parent
    for f in parent.iterdir():
        if f.name.startswith(stem + "-part") and f.name.endswith(".md"):
            return True
    return False

def extract_title(content):
    """Extract title from frontmatter or first # heading."""
    m = re.match(r'^---\n(.*?)\n---\n', content, re.DOTALL)
    if m:
        fm = m.group(1)
        for line in fm.split('\n'):
            if line.startswith('title:'):
                val = line.split(':', 1)[1].strip().strip('"').strip("'")
                return val
    m = re.search(r'^#\s+(.+)$', content, re.MULTILINE)
    if m:
        return m.group(1).strip()
    return None

def parse_frontmatter(content):
    m = re.match(r'^(---\n.*?\n---\n)', content, re.DOTALL)
    if m:
        fm_text = m.group(1)
        body = content[len(fm_text):]
        return fm_text, body
    return None, content

def build_frontmatter(title, total_parts, part_num, original_name, created_date=None):
    if created_date is None:
        created_date = date.today().isoformat()
    return f"""---
title: "{title} - Part {part_num}"
domain: finance
page_kind: raw
part: {part_num}
total_parts: {total_parts}
original_file: "{original_name}"
created: {created_date}
tags: [zsxq, split]
---
"""

def split_by_headings(content):
    """Split by # or ## headings."""
    heading_pattern = re.compile(r'^(#{1,2}\s+.+)$', re.MULTILINE)
    headings = list(heading_pattern.finditer(content))
    if not headings:
        return None
    sections = []
    for i, h in enumerate(headings):
        start = h.start()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(content)
        sections.append(content[start:end])
    return sections

def split_by_paragraphs(content):
    """Split by double newlines, merging small chunks."""
    parts = re.split(r'(\n\n+)', content)
    chunks = []
    current = ""
    for i, part in enumerate(parts):
        current += part
        if i % 2 == 1:
            chunks.append(current)
            current = ""
    if current:
        chunks.append(current)
    
    merged = []
    buf = ""
    for chunk in chunks:
        blen = len(buf.encode('utf-8'))
        clen = len(chunk.encode('utf-8'))
        if blen + clen < TARGET_BYTES:
            buf += chunk
        else:
            if buf:
                merged.append(buf)
            if clen >= TARGET_BYTES:
                # Single chunk too large, force split by lines
                lines = chunk.split('\n(?\n\n)')
                line_buf = ""
                for line in chunk.split('\n'):
                    ll = len(line_buf.encode('utf-8')) + len(line.encode('utf-8')) + 1
                    if ll < TARGET_BYTES:
                        line_buf += line + '\n'
                    else:
                        if line_buf:
                            merged.append(line_buf)
                        line_buf = line + '\n'
                if line_buf:
                    merged.append(line_buf)
                buf = ""
            else:
                buf = chunk
    if buf:
        merged.append(buf)
    return merged

def smart_split(content):
    """Split content: headings first, then paragraphs for oversized sections."""
    sections = split_by_headings(content)
    
    if sections is None:
        return split_by_paragraphs(content)
    
    # Check if any section is oversized
    oversized = any(len(s.encode('utf-8')) > TARGET_BYTES for s in sections)
    
    if not oversized:
        # Merge adjacent sections
        merged = []
        buf = ""
        for s in sections:
            blen = len(buf.encode('utf-8'))
            slen = len(s.encode('utf-8'))
            if blen + slen < TARGET_BYTES:
                buf += s
            else:
                if buf:
                    merged.append(buf)
                buf = s
        if buf:
            merged.append(buf)
        return merged
    
    # Some sections too large, split them by paragraphs
    result = []
    for s in sections:
        if len(s.encode('utf-8')) <= TARGET_BYTES:
            result.append(s)
        else:
            result.extend(split_by_paragraphs(s))
    
    # Merge adjacent small pieces
    final = []
    buf = ""
    for chunk in result:
        blen = len(buf.encode('utf-8'))
        clen = len(chunk.encode('utf-8'))
        if blen + clen < TARGET_BYTES:
            buf += chunk
        else:
            if buf:
                final.append(buf)
            buf = chunk
    if buf:
        final.append(buf)
    return final

def process_file(filepath, apply=False, created_date=None):
    fname = filepath.name
    
    if fname in SKIP_FILES:
        return "skipped", "Already in skip list", []
    if any(fname.endswith(s) for s in SKIP_SUFFIXES):
        return "skipped", "Already split", []
    if has_part_files(filepath):
        return "skipped", "Already has part files", []
    if fname.endswith('.bak'):
        return "skipped", "Backup file", []
    
    try:
        content = filepath.read_text(encoding='utf-8')
    except Exception as e:
        return "error", f"Read error: {e}", []
    
    content_bytes = len(content.encode('utf-8'))
    
    if content_bytes <= TSVECTOR_LIMIT:
        return "skipped", f"Under tsvector limit ({content_bytes} bytes)", []
    
    title = extract_title(content)
    if not title:
        title = filepath.stem
    
    parts = smart_split(content)
    
    if len(parts) <= 1 and content_bytes > TARGET_BYTES:
        return "error", f"Could not split (still {content_bytes} bytes)", []
    
    total_parts = len(parts)
    part_infos = []
    all_ok = True
    
    for i, part_content in enumerate(parts, 1):
        part_name = f"{filepath.stem}-part{i}.md"
        part_path = filepath.parent / part_name
        
        fm = build_frontmatter(title, total_parts, i, fname, created_date)
        full_content = fm + "\n" + part_content.lstrip('\n')
        
        part_bytes = len(full_content.encode('utf-8'))
        if part_bytes > TARGET_BYTES:
            all_ok = False
            part_infos.append((part_name, part_bytes, "OVER LIMIT"))
        else:
            part_infos.append((part_name, part_bytes, "OK"))
        
        if apply:
            part_path.write_text(full_content, encoding='utf-8')

    if apply:
        # Backup original
        bak_path = filepath.with_suffix('.bak')
        shutil.copy2(filepath, bak_path)
        os.remove(filepath)
    else:
        part_infos.append(("(dry-run) would backup and remove original", 0, "DRY-RUN"))
    
    status = "success" if all_ok else "warning"
    return status, f"Split into {total_parts} parts", part_infos

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Split oversized markdown files for Finance Wiki indexing")
    parser.add_argument("--base-dir", default=None,
                        help=f"Base directory for raw finance files (default: {DEFAULT_BASE_DIR})")
    parser.add_argument("--log-path", default=None,
                        help="Path for split log output")
    parser.add_argument("--apply", action="store_true",
                        help="Actually apply writes and deletions (default: dry-run)")
    parser.add_argument("--run-date", default=date.today().isoformat(),
                        help="Date stamp for created field (default: today)")
    args = parser.parse_args()

    base_dir = Path(args.base_dir) if args.base_dir else DEFAULT_BASE_DIR
    log_path = Path(args.log_path) if args.log_path else (
        WORKSPACE_ROOT / "reports" / "agent_artifacts" / args.run_date
        / "xuanwu-finance-wiki-fix" / "p2_split_log.md"
    )

    log_lines = []
    log_lines.append("# P2 Split Verification Log\n")
    log_lines.append(f"Date: {args.run_date}\n")
    log_lines.append(f"Target: ≤ {TARGET_BYTES} bytes per output file\n")
    log_lines.append(f"Input threshold: > {TSVECTOR_LIMIT} bytes (tsvector limit)\n")
    log_lines.append(f"Mode: {'APPLY' if args.apply else 'DRY-RUN'}\n")
    log_lines.append("")
    
    all_files = []
    for dirpath, dirnames, filenames in os.walk(base_dir):
        for f in filenames:
            if f.endswith('.md') and not f.endswith('.bak'):
                fp = Path(dirpath) / f
                try:
                    sz = fp.stat().st_size
                except:
                    continue
                if sz > TSVECTOR_LIMIT:
                    all_files.append((fp, sz))
    
    all_files.sort(key=lambda x: -x[1])
    
    log_lines.append(f"Total files > {TSVECTOR_LIMIT} bytes: {len(all_files)}\n")
    log_lines.append("")
    
    stats = {"success": 0, "skipped": 0, "error": 0, "warning": 0}
    total_parts = 0
    
    for idx, (fp, sz) in enumerate(all_files):
        rel = fp.relative_to(base_dir)
        status, msg, parts = process_file(fp, apply=args.apply, created_date=args.run_date)
        stats[status] = stats.get(status, 0) + 1
        
        icon = {"success": "✅", "skipped": "⏭️", "error": "❌", "warning": "⚠️"}
        
        log_lines.append(f"### [{idx+1}/{len(all_files)}] {icon.get(status, '?')} `{rel}` ({sz:,} bytes)")
        log_lines.append(f"  - Status: {status} — {msg}")
        
        if parts:
            for pname, pbytes, pstatus in parts:
                total_parts += 1
                log_lines.append(f"  - `{pname}`: {pbytes:,} bytes [{pstatus}]")
        
        log_lines.append("")
        
        if (idx + 1) % 10 == 0 or (idx + 1) == len(all_files):
            print(f"Progress: {idx+1}/{len(all_files)} processed", file=sys.stderr)
    
    log_lines.append("## Summary\n")
    log_lines.append(f"| Category | Count |")
    log_lines.append(f"|---|---|")
    log_lines.append(f"| ✅ Split success | {stats['success']} |")
    log_lines.append(f"| ⚠️ Split with warnings | {stats['warning']} |")
    log_lines.append(f"| ⏭️ Skipped | {stats['skipped']} |")
    log_lines.append(f"| ❌ Errors | {stats['error']} |")
    log_lines.append(f"| **Total parts created** | **{total_parts}** |")
    log_lines.append("")
    
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text('\n'.join(log_lines), encoding='utf-8')
    print(f"Log written to {log_path}", file=sys.stderr)
    print(f"Done: {stats}", file=sys.stderr)

if __name__ == "__main__":
    main()
