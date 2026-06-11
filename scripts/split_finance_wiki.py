#!/usr/bin/env python3
"""
Split oversize finance wiki compiled files (>200KB).
"""
import os
import re

BASE = "/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled"

def get_sections(filepath):
    sections = {}
    with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
    
    fm_count = 0
    section_starts = {}
    for i, line in enumerate(lines):
        if line.strip() == '---':
            fm_count += 1
            if fm_count == 2:
                sections['frontmatter_end'] = i + 1
        if line.startswith('## '):
            h2 = line.strip().lstrip('# ')
            section_starts[h2] = i
    
    sections['total_lines'] = len(lines)
    sections['headers'] = section_starts
    sections['lines'] = lines
    return sections

def estimate_size_kb(text):
    return len(text.encode('utf-8')) / 1024

def split_stock_file(filepath):
    """Split a stock analysis file by extracting bulk sections into sub-files"""
    rel = os.path.relpath(filepath, BASE)
    print(f"\n=== Processing {rel} ===")
    
    sec = get_sections(filepath)
    lines = sec['lines']
    headers = sec['headers']
    
    file_size_kb = os.path.getsize(filepath) / 1024
    print(f"  Size: {file_size_kb:.0f}KB, {sec['total_lines']} lines")
    
    # Core analysis headers to keep in main file
    core_headers = ['公司概况', '核心业务与竞争力', '财务数据', '估值', 
                    '成长路径与目标', '风险因素', '冲突与待核实', '当前有效结论']
    
    # Find the first bulk section marker (时间线, 来源锚点, 关键信息, 已过期)
    bulk_markers = ['时间线', '来源锚点', '关键信息', '已过期']
    
    # Find the last core section line
    last_core_line = max([headers[h] for h in core_headers if h in headers], default=0)
    
    # Also include Manual Notes if it's between core and bulk
    if 'Manual Notes' in headers and headers['Manual Notes'] > last_core_line:
        # Check if there's something after Manual Notes
        pass
    
    # Find where bulk starts - the first bulk marker AFTER the core sections
    bulk_first = None
    bulk_name = None
    for marker in bulk_markers:
        if marker in headers:
            hl = headers[marker]
            if hl > last_core_line:
                if bulk_first is None or hl < bulk_first:
                    bulk_first = hl
                    bulk_name = marker
    
    if bulk_first is None:
        print(f"  ✗ No bulk section found after core")
        return False
    
    # Also check Manual Notes - include it in main if it's before bulk
    split_line = bulk_first
    
    # Verify split point makes sense
    if split_line < 10 or split_line >= sec['total_lines'] - 2:
        print(f"  ✗ Invalid split point: line {split_line}")
        return False
    
    main_lines = lines[:split_line]
    sub_lines = lines[split_line:]
    
    main_size = estimate_size_kb(''.join(main_lines))
    sub_size = estimate_size_kb(''.join(sub_lines))
    print(f"  Split at '{bulk_name}' (line {split_line}): Main ~{main_size:.0f}KB, Sub ~{sub_size:.0f}KB")
    
    if main_size < 200:
        # Create sub-file
        basename = os.path.basename(filepath).replace('.md', '')
        sub_filename = os.path.join(os.path.dirname(filepath), f"{basename}-细节信息.md")
        print(f"  Creating sub-file: {os.path.basename(sub_filename)}")
        
        sub_header = f"---\ntitle: {basename} - 细节信息\ntype: compiled\ndomain: finance\ncategory: 个股分析\ntags: [compiled, stock]\n---\n\n# {basename} - 细节信息\n\n> 原始来源锚点、关键信息、已过期内容等细节\n\n"
        sub_content = sub_header + ''.join(sub_lines)
        
        main_content = ''.join(main_lines)
        if not main_content.endswith('\n'):
            main_content += '\n'
        
        sub_link_name = os.path.basename(sub_filename)
        main_content += f"\n## 扩展阅读\n\n- [{sub_link_name.replace('.md', '')}]({sub_link_name})\n"
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(main_content)
        with open(sub_filename, 'w', encoding='utf-8') as f:
            f.write(sub_content)
        
        new_main_size = os.path.getsize(filepath) / 1024
        new_sub_size = os.path.getsize(sub_filename) / 1024
        print(f"  ✓ Main: {new_main_size:.0f}KB, Sub: {new_sub_size:.0f}KB")
        return True
    else:
        print(f"  ✗ Main still >200KB ({main_size:.0f}KB), need further splitting")
        return False


def split_zhipu():
    """Special handling for 智谱 file which has duplicated sections at end"""
    path = os.path.join(BASE, "个股分析/港股/02513.HK-智谱.md")
    rel = "个股分析/港股/02513.HK-智谱.md"
    print(f"\n=== Processing {rel} (special) ===")
    
    sec = get_sections(path)
    lines = sec['lines']
    headers = sec['headers']
    print(f"  Size: {os.path.getsize(path)/1024:.0f}KB, {sec['total_lines']} lines")
    
    # First 关键信息 starts at line 251, covers most of the file
    # There are duplicated sections after line 2213
    # Split: keep up to just before 关键信息 (line 251)
    # But that would lose 已过期/仅历史参考 content
    # Better: keep up to end of 当前有效结论 (line ~242) + 摘要 section info
    # Actually let's keep lines 1-250 (which includes everything up to 关键信息)
    split_line = 251
    
    main_lines = lines[:split_line]
    sub_lines = lines[split_line:]
    
    main_size = estimate_size_kb(''.join(main_lines))
    print(f"  Split at line {split_line}: Main ~{main_size:.0f}KB")
    
    basename = os.path.basename(path).replace('.md', '')
    sub_filename = os.path.join(os.path.dirname(path), f"{basename}-细节信息.md")
    
    sub_header = f"---\ntitle: {basename} - 细节信息\ntype: compiled\ndomain: finance\ncategory: 个股分析\ntags: [compiled, stock, 港股]\n---\n\n# {basename} - 细节信息\n\n> 原始关键信息、摘要、归档等细节\n\n"
    sub_content = sub_header + ''.join(sub_lines)
    
    main_content = ''.join(main_lines)
    if not main_content.endswith('\n'):
        main_content += '\n'
    sub_link_name = os.path.basename(sub_filename)
    main_content += f"\n## 扩展阅读\n\n- [{sub_link_name.replace('.md', '')}]({sub_link_name})\n"
    
    with open(path, 'w', encoding='utf-8') as f:
        f.write(main_content)
    with open(sub_filename, 'w', encoding='utf-8') as f:
        f.write(sub_content)
    
    new_main_size = os.path.getsize(path) / 1024
    new_sub_size = os.path.getsize(sub_filename) / 1024
    print(f"  ✓ Main: {new_main_size:.0f}KB, Sub: {new_sub_size:.0f}KB")
    return True


def split_semiconductor():
    """
    Split 半导体行业分析.md (2.2M) - the largest file.
    It's a daily research notes dump. Split by topic clusters.
    """
    path = os.path.join(BASE, "AI算力/半导体行业分析.md")
    rel = "AI算力/半导体行业分析.md"
    print(f"\n=== Processing {rel} (2.2M) ===")
    
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()
    
    lines = content.split('\n')
    print(f"  Total: {len(lines)} lines, {os.path.getsize(path)/1024:.0f}KB")
    
    # The file has frontmatter (lines 1~30-ish), then a "相关标的" section, then "核心观点" with daily entries
    # Find section boundaries
    # Lines 1-~30: frontmatter
    # Lines ~31-65: 相关标的
    # Lines 66+: 核心观点 (dated entries) and later 来源 section
    
    # Let's identify topic clusters from the entries
    # Lines 66-214: 核心观点 + some entries
    # Line 215+: 来源 section with many entries
    
    # Find exact line numbers
    source_section_line = None
    core_view_line = None
    for i, line in enumerate(lines):
        if line.strip().startswith('## 来源'):
            source_section_line = i
        if line.strip().startswith('## 核心观点'):
            core_view_line = i
    
    print(f"  核心观点 at line {core_view_line}, 来源 at line {source_section_line}")
    
    # Keep a clean main file: frontmatter + 相关标的 + 核心观点 overview
    # Move all the detailed entries to sub-files by topic
    
    # Frontmatter + 相关标的 (lines 0 to source_section_line - 1)
    main_lines = lines[:source_section_line] if source_section_line else lines[:100]
    
    # Create sub-files for different topics from the 来源 section
    source_lines = lines[source_section_line:]
    
    # Topic classification for entries in the 来源 section (no clear sub-headers)
    # We'll create sub-files by date clusters or by keyword matching
    
    # Actually, let me take a different approach.
    # The entries are organized by date in reverse chronological order.
    # Let me split by weeks/dates: each 2-3 days goes to a sub-file
    
    sub_dir = os.path.join(BASE, "AI算力")
    basename = "半导体行业分析"
    
    # Group entries by date
    date_pattern = re.compile(r'### (\d{4}-\d{2}-\d{2})')
    
    entries_by_date = {}
    current_date = None
    current_lines = []
    
    for line in source_lines:
        m = date_pattern.match(line.strip())
        if m:
            if current_date and current_lines:
                entries_by_date.setdefault(current_date, []).extend(current_lines)
            current_date = m.group(1)
            current_lines = [line]
        else:
            if current_date:
                current_lines.append(line)
    
    if current_date and current_lines:
        entries_by_date.setdefault(current_date, []).extend(current_lines)
    
    print(f"  Found entries across {len(entries_by_date)} dates ({min(entries_by_date.keys())} to {max(entries_by_date.keys())})")
    
    # Group into sub-files by week
    from datetime import datetime, timedelta
    
    def get_week_key(date_str):
        d = datetime.strptime(date_str, '%Y-%m-%d')
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    
    entries_by_week = {}
    for date_str, date_lines in sorted(entries_by_date.items()):
        wk = get_week_key(date_str)
        entries_by_week.setdefault(wk, []).extend(date_lines)
    
    print(f"  Grouped into {len(entries_by_week)} weekly files")
    
    # Now create sub-files
    total_sub_size = 0
    week_order = sorted(entries_by_week.keys())
    
    # Keep first and last week as reference in the index
    for i, wk in enumerate(week_order):
        wk_lines = entries_by_week[wk]
        wk_content = '\n'.join(wk_lines).strip()
        if not wk_content:
            continue
        
        # Parse week range
        year, week_num = wk.split('-W')
        start_date = datetime.strptime(f'{year}-W{week_num}-1', '%G-W%V-%u')
        end_date = start_date + timedelta(days=6)
        date_range = f"{start_date.strftime('%Y-%m-%d')}~{end_date.strftime('%Y-%m-%d')}"
        
        sub_filename = os.path.join(sub_dir, f"{basename}-周报-{wk}.md")
        
        sub_header = f"---\ntitle: 半导体行业分析 - 周报 {date_range}\ntype: compiled\ndomain: finance\ncategory: AI算力\ntags: [compiled, industry, 半导体, weekly]\ncreated: {start_date.strftime('%Y-%m-%d')}\nupdated: {end_date.strftime('%Y-%m-%d')}\n---\n\n# 半导体行业分析 - 周报 ({date_range})\n\n"
        full_content = sub_header + '\n' + wk_content + '\n'
        
        with open(sub_filename, 'w', encoding='utf-8') as f:
            f.write(full_content)
        
        sub_size_kb = os.path.getsize(sub_filename) / 1024
        total_sub_size += sub_size_kb
        print(f"  Sub [{i+1}/{len(week_order)}]: {os.path.basename(sub_filename)} ({sub_size_kb:.0f}KB)")
    
    # Now create the main file: frontmatter + overview + index to sub-files
    main_header_lines = lines[:source_section_line] if source_section_line else lines[:100]
    
    # Build index
    index_lines = [
        "\n\n# 半导体行业分析 - 索引\n",
        "\n> 本文档为索引页。详细周报内容已按周拆分到子文件。\n",
        "\n## 周报索引\n",
    ]
    
    for wk in week_order:
        year, week_num = wk.split('-W')
        start_date = datetime.strptime(f'{year}-W{week_num}-1', '%G-W%V-%u')
        end_date = start_date + timedelta(days=6)
        date_range = f"{start_date.strftime('%Y-%m-%d')}~{end_date.strftime('%Y-%m-%d')}"
        sub_filename = f"{basename}-周报-{wk}.md"
        index_lines.append(f"- [{date_range}]({sub_filename})\n")
    
    # Also add the stock list as a separate file
    stock_list_lines = []
    in_stock_list = False
    for line in main_header_lines:
        if '## 相关标的' in line:
            in_stock_list = True
        if in_stock_list:
            if line.startswith('## 核心观点'):
                break
            stock_list_lines.append(line)
    
    if stock_list_lines:
        stock_sub = os.path.join(sub_dir, f"{basename}-相关标的.md")
        stock_header = f"---\ntitle: 半导体行业分析 - 相关标的\ntype: compiled\ndomain: finance\ncategory: AI算力\ntags: [compiled, industry, 半导体, stocks]\n---\n\n"
        with open(stock_sub, 'w', encoding='utf-8') as f:
            f.write(stock_header + ''.join(stock_list_lines))
        print(f"  Sub: {os.path.basename(stock_sub)} ({os.path.getsize(stock_sub)/1024:.0f}KB)")
        index_lines.append(f"\n## 辅助文件\n")
        index_lines.append(f"- [{basename}-相关标的.md]({basename}-相关标的.md) - 相关标的列表\n")
    
    # Keep only frontmatter in main file + index
    frontmatter_end = 0
    fm_count = 0
    for i, line in enumerate(main_header_lines):
        if line.strip() == '---':
            fm_count += 1
            if fm_count == 2:
                frontmatter_end = i + 1
                break
    
    # Overwrite main file
    main_content = ''.join(main_header_lines[:frontmatter_end]) + ''.join(index_lines)
    
    with open(path, 'w', encoding='utf-8') as f:
        f.write(main_content)
    
    new_main_size = os.path.getsize(path) / 1024
    print(f"\n  ✓ Main: {new_main_size:.0f}KB")
    print(f"  Total sub: {total_sub_size:.0f}KB across {len(week_order)} weekly files")
    return True


def split_commodity():
    """Split 化工.md (225K) - similar to semiconductor, research notes"""
    path = os.path.join(BASE, "周期行业/化工.md")
    rel = "周期行业/化工.md"
    print(f"\n=== Processing {rel} (225K) ===")
    
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()
    lines = content.split('\n')
    print(f"  Total: {len(lines)} lines, {os.path.getsize(path)/1024:.0f}KB")
    
    # Find section boundaries
    source_section_line = None
    for i, line in enumerate(lines):
        if line.strip().startswith('## 来源'):
            source_section_line = i
            break
    
    if source_section_line is None:
        print("  No ## 来源 section found, skipping")
        return False
    
    print(f"  来源 at line {source_section_line}")
    
    # Keep frontmatter + overview lines, move 来源 content to sub-files
    main_lines = lines[:source_section_line]
    source_lines = lines[source_section_line:]
    
    # Check main file size
    main_size = estimate_size_kb('\n'.join(main_lines))
    print(f"  Main part: {main_size:.0f}KB")
    
    if main_size < 200:
        # Group source content by date
        date_pattern = re.compile(r'### (\d{4}-\d{2}-\d{2})')
        source_content = '\n'.join(source_lines)
        
        sub_dir = os.path.join(BASE, "周期行业")
        basename = "化工"
        sub_filename = os.path.join(sub_dir, f"{basename}-来源.md")
        
        sub_header = f"---\ntitle: 化工 - 来源与详细研究会\ntype: compiled\ndomain: finance\ncategory: 周期行业\ntags: [compiled, industry, 化工]\n---\n\n# 化工 - 来源与详细研究\n\n"
        
        with open(sub_filename, 'w', encoding='utf-8') as f:
            f.write(sub_header + '\n' + source_content)
        
        sub_size_kb = os.path.getsize(sub_filename) / 1024
        
        # Write main file
        main_content = '\n'.join(main_lines) + f"\n\n## 扩展阅读\n\n- [{basename}-来源.md]({basename}-来源.md)\n"
        
        with open(path, 'w', encoding='utf-8') as f:
            f.write(main_content)
        
        new_main_size = os.path.getsize(path) / 1024
        print(f"  ✓ Main: {new_main_size:.0f}KB, Sub: {sub_size_kb:.0f}KB")
        return True
    else:
        return False


def split_index():
    """Split _index.md (337K)"""
    path = os.path.join(BASE, "_index.md")
    print(f"\n=== Processing _index.md (337K) ===")
    
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()
    lines = content.split('\n')
    print(f"  Total: {len(lines)} lines, {os.path.getsize(path)/1024:.0f}KB")
    
    # _index.md has many ## 大 category sections
    # Find all ### sub-categories  
    category_starts = {}
    for i, line in enumerate(lines):
        if line.startswith('### '):
            cat = line.strip().lstrip('# ')
            category_starts[cat] = i
    
    print(f"  Found {len(category_starts)} categories")
    
    # The largest category is 个股分析 (lines 205~3145) - ~2940 lines
    # Let's find the exact line ranges
    cat_ranges = []
    sorted_cats = sorted(category_starts.items(), key=lambda x: x[1])
    for idx, (name, start) in enumerate(sorted_cats):
        if idx + 1 < len(sorted_cats):
            end = sorted_cats[idx + 1][1]
        else:
            end = len(lines)
        cat_ranges.append((name, start, end))
        size_est = sum(len(l) + 1 for l in lines[start:end])
        print(f"  {name}: lines {start}-{end} ({end-start} lines, ~{size_est/1024:.0f}KB)")
    
    # 个股分析 is massive (~280 lines header + ~2900 entries). Split it out.
    # Also 每日信息汇总 (54 entries) is significant
    # Let's check sizes more precisely
    
    big_cats = []
    small_cats = []
    for name, start, end in cat_ranges:
        size_bytes = sum(len(lines[i]) + 1 for i in range(start, end))
        size_kb = size_bytes / 1024
        if size_kb > 30:
            big_cats.append((name, start, end, size_kb))
        else:
            small_cats.append((name, start, end, size_kb))
    
    print(f"\n  Big categories (>30KB):")
    for name, start, end, sz in big_cats:
        print(f"    {name}: {sz:.0f}KB")
    
    # Keep the core index structure but split out the big categories
    sub_dir = BASE
    total_sub_size = 0
    
    for name, start, end, sz in big_cats:
        # Create a sub-file for this category
        safe_name = name.replace('/', '-').replace(' ', '-').replace('|', '-')
        sub_filename = os.path.join(sub_dir, f"index-{safe_name}.md")
        
        cat_lines = lines[start:end]
        if not cat_lines:
            continue
        
        # Header for sub-file
        sub_header = f"---\ntitle: 索引 - {name}\ntype: compiled\ndomain: finance\ncategory: index\ntags: [compiled, index]\n---\n\n# 索引 - {name}\n\n"
        
        with open(sub_filename, 'w', encoding='utf-8') as f:
            f.write(sub_header + '\n'.join(cat_lines) + '\n')
        
        sub_sz = os.path.getsize(sub_filename) / 1024
        total_sub_size += sub_sz
        print(f"  Sub: index-{safe_name}.md ({sub_sz:.0f}KB)")
        
        # Replace the original lines with a link
        for i in range(start, end):
            lines[i] = "" if lines[i].startswith('### ') else ""
        # Add a link entry
        link_line = f"- [{name}](index-{safe_name}.md)\n"
        # Find the best line to insert the link
        # Replace the category header line with header + link
        # Actually, let me just add the link after the ## header line
        pass
    
    # Better approach: just keep smaller cats in the index, link out for big ones
    # Rebuild the whole index
    sub_dir = BASE
    
    # Find the frontmatter end
    fm_end = 0
    fm_count = 0
    for i, line in enumerate(lines):
        if line.strip() == '---':
            fm_count += 1
            if fm_count == 2:
                fm_end = i + 1
                break
    
    # Keep frontmatter
    new_lines = lines[:fm_end]
    new_lines.append("\n# Wiki 索引\n")
    
    # Process each category - keep small ones inline, create sub-files for big ones
    for name, start, end, sz in cat_ranges:
        # Check if the category has a parent ## header before it
        # Need to find the parent ## section
        parent_section = "其他"
        for j in range(start-1, -1, -1):
            if lines[j].startswith('## '):
                parent_section = lines[j].strip().lstrip('# ')
                break
        
        category_content = '\n'.join(lines[start:end]).strip()
        if not category_content:
            continue
        
        if sz <= 30:  # Keep small categories inline
            # Add the category content directly
            # First add the ## header if we haven't already
            parent_found = False
            for j in range(len(new_lines)-1, -1, -1):
                if f"## {parent_section}" in new_lines[j]:
                    parent_found = True
                    break
            if not parent_found and parent_section != "其他":
                new_lines.append(f"\n## {parent_section}\n")
            
            new_lines.append(category_content)
            new_lines.append('\n')
        else:
            # Create sub-file
            safe_name = name.replace('/', '-').replace(' ', '-').replace('|', '-').replace('"', '')
            sub_filename = f"index-{safe_name}.md"
            
            sub_header = f"---\ntitle: 索引 - {name}\ntype: compiled\ndomain: finance\ncategory: index\ntags: [compiled, index]\n---\n\n# 索引 - {name}\n\n"
            full_sub_path = os.path.join(sub_dir, sub_filename)
            
            with open(full_sub_path, 'w', encoding='utf-8') as f:
                f.write(sub_header + category_content + '\n')
            
            sub_sz_kb = os.path.getsize(full_sub_path) / 1024
            total_sub_size += sub_sz_kb
            print(f"  Sub: {sub_filename} ({sub_sz_kb:.0f}KB)")
            
            # Add a simple link in the main index
            parent_found = False
            for j in range(len(new_lines)-1, -1, -1):
                if f"## {parent_section}" in new_lines[j]:
                    parent_found = True
                    break
            if not parent_found and parent_section != "其他":
                new_lines.append(f"\n## {parent_section}\n")
            
            new_lines.append(f"### {name} → [{name}]({sub_filename})\n\n")
    
    # Write main index
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(new_lines))
    
    new_main_size = os.path.getsize(path) / 1024
    print(f"\n  ✓ _index.md: {new_main_size:.0f}KB, Total sub: {total_sub_size:.0f}KB")
    return True


def verify_all():
    """Verify all compiled files are <200KB"""
    import subprocess
    result = subprocess.run(
        ['find', BASE, '-name', '*.md', '-size', '+200k'],
        capture_output=True, text=True
    )
    oversize = result.stdout.strip()
    if oversize:
        print(f"\n⚠️  Files still >200KB:")
        for f in oversize.split('\n'):
            sz = os.path.getsize(f) / 1024
            print(f"  {sz:.0f}KB  {os.path.relpath(f, BASE)}")
        return False
    else:
        print(f"\n✅ All files under 200KB!")
        return True


if __name__ == '__main__':
    # 1. Stock files (already done 8/9)
    # Let's run them again to be safe
    stock_files = [
        "个股分析/601999.SH-出版传媒.md",
        "个股分析/920275.BJ-驱动力.md",
        "个股分析/002841.SZ-视源股份.md",
        "个股分析/601668.SH-中国建筑.md",
        "个股分析/300378.SZ-鼎捷数智.md",
        "个股分析/002050.SZ-三花智控.md",
        "个股分析/600941.SH-中国移动.md",
        "个股分析/002517.SZ-恺英网络.md",
    ]
    
    # But don't re-process if already done (sub file exists)
    for rel in stock_files:
        path = os.path.join(BASE, rel)
        if not os.path.exists(path):
            continue
        basename = os.path.basename(path).replace('.md', '')
        sub_name = os.path.join(os.path.dirname(path), f"{basename}-细节信息.md")
        sub_name2 = os.path.join(os.path.dirname(path), f"{basename}-来源与关键信息.md")
        if os.path.exists(sub_name) or os.path.exists(sub_name2):
            print(f"✓ Already processed: {rel}")
        else:
            split_stock_file(path)
    
    # 2. 智谱 (special)
    split_zhipu()
    
    # 3. 半导体行业分析
    split_semiconductor()
    
    # 4. 化工
    split_commodity()
    
    # 5. _index.md
    split_index()
    
    # 6. Verify
    verify_all()
