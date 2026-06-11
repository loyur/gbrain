#!/usr/bin/env python3
"""
Phase 2: Split remaining oversize files and sub-files.
"""
import os
import re
import subprocess

BASE = "/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled"

def KB(path):
    return os.path.getsize(path) / 1024

def read_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()

def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)

def count_dates(lines):
    """Count entries keyed by date"""
    pat = re.compile(r'^(\d{4}-\d{2}-\d{2})')
    entries = {}
    cur_date = None
    cur_buf = []
    for line in lines:
        m = pat.match(line.strip())
        if m:
            if cur_date and cur_buf:
                entries.setdefault(cur_date, []).extend(cur_buf)
            cur_date = m.group(1)
            cur_buf = [line]
        elif cur_date:
            cur_buf.append(line)
    if cur_date and cur_buf:
        entries.setdefault(cur_date, []).extend(cur_buf)
    return entries

# ===== 半导体行业分析 =====
def handle_semiconductor():
    path = os.path.join(BASE, "AI算力/半导体行业分析.md")
    print(f"\n=== AI算力/半导体行业分析.md ({KB(path):.0f}KB) ===")
    content = read_file(path)
    lines = content.split('\n')
    
    # Find sections
    source_line = None
    for i, line in enumerate(lines):
        if line.strip() == '## 来源':
            source_line = i
            break
    
    if source_line is None:
        print("  No ## 来源 section found")
        return False
    
    print(f"  ## 来源 starts at line {source_line}")
    
    # Process the ## 核心观点 and ## 来源 sections together  
    # Actually, the entry format is different between the two sections.
    # ## 核心观点 (lines 66-214) has ### entries
    # ## 来源 (line 215+) has a mix of formats
    
    # Approach: everything from ## 来源 onward is the bulk (7500+ lines)
    # Keep lines 0 to source_line+2 (header line) as the main file
    # Split the rest into weekly chunks
    
    # Parse entries from the bulk section
    source_body = lines[source_line + 1:]  # skip the ## 来源 header line
    
    entries = count_dates(source_body)
    dates = sorted(entries.keys())
    print(f"  Found {len(dates)} dates in ## 来源 section: {dates[0]}~{dates[-1]}")
    
    from datetime import datetime, timedelta
    
    def get_week(date_str):
        d = datetime.strptime(date_str, '%Y-%m-%d')
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    
    by_week = {}
    for d in dates:
        wk = get_week(d)
        by_week.setdefault(wk, []).append(d)
    
    weeks = sorted(by_week.keys())
    print(f"  Grouped into {len(weeks)} weeks")
    
    sub_dir = os.path.join(BASE, "AI算力")
    basename = "半导体行业分析"
    
    total_sub = 0
    for wk in weeks:
        week_dates = by_week[wk]
        year, wn = wk.split('-W')
        start = datetime.strptime(f'{year}-W{wn}-1', '%G-W%V-%u')
        end = start + timedelta(days=6)
        dr = f"{start.strftime('%Y-%m-%d')}~{end.strftime('%Y-%m-%d')}"
        
        wk_lines = []
        for d in week_dates:
            wk_lines.extend(entries[d])
        
        wk_text = '\n'.join(wk_lines).strip()
        if not wk_text:
            continue
        
        sub_path = os.path.join(sub_dir, f"{basename}-周报-{wk}.md")
        write_file(sub_path,
            f"---\ntitle: 半导体行业分析 - 周报 ({dr})\ntype: compiled\ndomain: finance\ncategory: AI算力\ntags: [compiled, industry, 半导体, weekly]\n---\n\n# 半导体行业分析 - 周报 ({dr})\n\n{wk_text}\n")
        total_sub += KB(sub_path)
        print(f"  周报 {os.path.basename(sub_path)}: {KB(sub_path):.0f}KB")
    
    # Build main file
    # Keep frontmatter only
    fm_end = 0
    fm_count = 0
    for i, line in enumerate(lines):
        if line.strip() == '---':
            fm_count += 1
            if fm_count == 2:
                fm_end = i + 1
                break
    
    main = ''.join(lines[:fm_end])
    main += "\n# 半导体行业分析 - 索引\n"
    main += f"\n> 共 {len(dates)} 个交易日的研究笔记 ({dates[0]} ~ {dates[-1]})。按周拆分如下：\n\n"
    main += "## 周报索引\n"
    
    for wk in weeks:
        year, wn = wk.split('-W')
        start = datetime.strptime(f'{year}-W{wn}-1', '%G-W%V-%u')
        end = start + timedelta(days=6)
        dr = f"{start.strftime('%Y-%m-%d')}~{end.strftime('%Y-%m-%d')}"
        nd = len(by_week[wk])
        main += f"- [{dr}]({basename}-周报-{wk}.md) ({nd}条)\n"
    
    # Also extract 相关标的 section if present
    stock_start = None
    stock_end = None
    for i, line in enumerate(lines):
        if line.strip().startswith('## 相关标的'):
            if stock_start is None:
                stock_start = i
        if stock_start is not None and i > stock_start:
            if line.strip().startswith('## ') and '相关标的' not in line:
                stock_end = i
                break
    
    if stock_start:
        stock_content = '\n'.join(lines[stock_start:stock_end]).strip()
        stock_path = os.path.join(sub_dir, f"{basename}-相关标的.md")
        write_file(stock_path,
            f"---\ntitle: 半导体行业分析 - 相关标的\ntype: compiled\ndomain: finance\ncategory: AI算力\ntags: [compiled, industry, 半导体, stocks]\n---\n\n# 半导体行业分析 - 相关标的\n\n{stock_content}\n")
        print(f"  相关标的: {KB(stock_path):.0f}KB")
        main += "\n## 辅助页面\n"
        main += f"- [{basename}-相关标的.md]({basename}-相关标的.md) — 全量相关标的列表\n"
    
    write_file(path, main)
    print(f"  ✓ Main: {KB(path):.0f}KB, Total sub: {total_sub:.0f}KB")
    return True

# ===== Split any remaining oversize file into date-based chunks =====
def split_big_file_chunked(filepath, target_kb=150):
    """Split a file with dated entries into chunks of ~target_kb"""
    content = read_file(filepath)
    lines = content.split('\n')
    
    # Find content start (skip header/initial description)
    # Look for first date entry
    pat = re.compile(r'^(\d{4}-\d{2}-\d{2})')
    
    # Find where content starts - after header lines
    header_end = 0
    for i, line in enumerate(lines):
        m = pat.match(line.strip())
        if m:
            header_end = i
            break
    
    if header_end == 0:
        # No date entries found, split by line count into ~chunks
        total_kb = sum(len(l)+1 for l in lines) / 1024
        num_chunks = max(2, int(total_kb / target_kb) + 1)
        chunk_size = len(lines) // num_chunks
        
        base = filepath.replace('.md', '')
        for i in range(num_chunks):
            start = i * chunk_size
            end = (i + 1) * chunk_size if i < num_chunks - 1 else len(lines)
            part_path = f"{base}-part{i+1}.md"
            write_file(part_path, '\n'.join(lines[start:end]))
            print(f"    Part {i+1}: {os.path.basename(part_path)} ({KB(part_path):.0f}KB)")
        
        # Rewrite original as index
        header = '\n'.join(lines[:header_end]) if header_end > 0 else lines[0]
        index = f"---\ntitle: {os.path.basename(filepath).replace('.md', '')} (索引)\ntype: compiled\ndomain: finance\ncategory: 个股分析\ntags: [compiled, stock, split]\n---\n\n# {os.path.basename(filepath).replace('.md', '')} (索引)\n\n"
        for i in range(num_chunks):
            index += f"- [Part {i+1}]({os.path.basename(base)}-part{i+1}.md)\n"
        write_file(filepath, index)
        print(f"    ✓ Index: {KB(filepath):.0f}KB")
        return True
    
    # Parse entries by date
    entries = {}
    cur_date = None
    cur_buf = []
    
    for line in lines[header_end:]:
        m = pat.match(line.strip())
        if m:
            if cur_date and cur_buf:
                entries.setdefault(cur_date, []).extend(cur_buf)
            cur_date = m.group(1)
            cur_buf = [line]
        elif cur_date:
            cur_buf.append(line)
    if cur_date and cur_buf:
        entries.setdefault(cur_date, []).extend(cur_buf)
    
    dates = sorted(entries.keys())
    if not dates:
        return False
    
    # Group dates into chunks
    chunks = []
    current_chunk = []
    current_kb = 0
    for d in dates:
        entry_kb = sum(len(l)+1 for l in entries[d]) / 1024
        if current_kb + entry_kb > target_kb and current_chunk:
            chunks.append(current_chunk)
            current_chunk = [d]
            current_kb = entry_kb
        else:
            current_chunk.append(d)
            current_kb += entry_kb
    if current_chunk:
        chunks.append(current_chunk)
    
    base = filepath.replace('.md', '')
    fname = os.path.basename(filepath).replace('.md', '')
    
    for idx, chunk_dates in enumerate(chunks):
        d1, d2 = chunk_dates[0], chunk_dates[-1]
        date_range = d1 if d1 == d2 else f"{d1}~{d2}"
        part_path = f"{base}-part{idx+1}.md"
        
        part_content = []
        for d in chunk_dates:
            part_content.extend(entries[d])
        
        write_file(part_path,
            f"---\ntitle: {fname} (Part {idx+1}, {date_range})\ntype: compiled\ndomain: finance\ncategory: 个股分析\ntags: [compiled, stock]\n---\n\n# {fname} (Part {idx+1}, {date_range})\n\n" +
            '\n'.join(part_content) + '\n')
        print(f"    Part {idx+1}: {os.path.basename(part_path)} ({KB(part_path):.0f}KB)")
    
    # Rewrite original as index
    index = f"---\ntitle: {fname} (索引)\ntype: compiled\ndomain: finance\ncategory: 个股分析\ntags: [compiled, stock, split]\n---\n\n# {fname} (索引)\n\n> 按内容分段\n\n"
    for i in range(len(chunks)):
        index += f"- [Part {i+1}]({os.path.basename(base)}-part{i+1}.md)\n"
    write_file(filepath, index)
    print(f"    ✓ Index: {KB(filepath):.0f}KB")
    return True

def handle_oversized():
    """Find all .md files >200KB and split them"""
    print(f"\n=== Splitting all oversized files ===")
    
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'], 
                          capture_output=True, text=True, timeout=30)
    oversize = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    
    if not oversize:
        print("  None found!")
        return True
    
    print(f"  Found {len(oversize)} files >200KB:")
    for f in oversize:
        print(f"    {KB(f):.0f}KB  {os.path.relpath(f, BASE)}")
    
    for fpath in oversize:
        # Skip files already being processed
        if '-part' in os.path.basename(fpath):
            print(f"  Skipping {os.path.basename(fpath)} (already a part file)")
            continue
        
        print(f"\n  Processing: {os.path.relpath(fpath, BASE)} ({KB(fpath):.0f}KB)")
        split_big_file_chunked(fpath)
    
    return True

def verify():
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'],
                          capture_output=True, text=True, timeout=30)
    oversize = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    if not oversize:
        print(f"\n✅ ALL FILES UNDER 200KB!")
        return True
    else:
        print(f"\n⚠️  Still >200KB:")
        for f in oversize:
            print(f"  {KB(f):.0f}KB  {os.path.relpath(f, BASE)}")
        return False

if __name__ == '__main__':
    handle_semiconductor()
    handle_oversized()
    verify()
