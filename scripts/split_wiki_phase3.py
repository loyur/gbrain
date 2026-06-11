#!/usr/bin/env python3
"""
Phase 3: Simple line-count split for remaining oversized files.
Target: split all .md files >200KB into ~150KB chunks.
"""
import os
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

def split_file_simple(filepath, target_kb=150):
    """Split a file by line count into ~target_kb chunks"""
    content = read_file(filepath)
    lines = content.split('\n')
    
    total_kb = sum(len(l) + 1 for l in lines) / 1024
    num_chunks = max(2, int(total_kb / target_kb) + 1)
    
    if total_kb <= 200:
        print(f"  Already small enough ({total_kb:.0f}KB)")
        return True
    
    # Find where the content starts (first non-blank after frontmatter)
    content_start = 0
    fm_end = 0
    # Find frontmatter
    fm_count = 0
    in_frontmatter = False
    for i, line in enumerate(lines):
        if line.strip() == '---':
            if not in_frontmatter:
                in_frontmatter = True
                fm_count += 1
            elif in_frontmatter:
                fm_end = i + 1
                in_frontmatter = False
                break
    
    # content_start = fm_end
    body = lines[fm_end:]
    body_lines = len(body)
    chunk_size = max(1, body_lines // num_chunks)
    
    basename = os.path.basename(filepath).replace('.md', '')
    # Get relative path for creating part files
    rel_dir = os.path.dirname(filepath)
    
    header = '\n'.join(lines[:fm_end])
    
    print(f"  Splitting into {num_chunks} chunks (~{target_kb}KB each, {chunk_size} lines/chunk)")
    
    for i in range(num_chunks):
        start = i * chunk_size
        end = (i + 1) * chunk_size if i < num_chunks - 1 else body_lines
        
        chunk_lines = [header]
        chunk_lines.append(f"\n# {basename} - Part {i+1}\n")
        chunk_lines.extend(body[start:end])
        
        part_path = os.path.join(rel_dir, f"{basename}-part{i+1}.md")
        write_file(part_path, '\n'.join(chunk_lines))
        print(f"    Part {i+1}: {KB(part_path):.0f}KB ({end-start} lines)")
    
    # Rewrite original file as index
    index = f"---\ntitle: {basename} (索引)\ntype: compiled\ndomain: finance\ncategory: index\ntags: [compiled, split]\n---\n\n# {basename} (索引)\n\n> 按内容分段如下：\n\n"
    for i in range(num_chunks):
        index += f"- [Part {i+1}]({basename}-part{i+1}.md)\n"
    write_file(filepath, index)
    print(f"    ✓ Index: {KB(filepath):.0f}KB")
    return True

def main():
    # Find all oversized files
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'],
                          capture_output=True, text=True, timeout=30)
    oversize = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    
    if not oversize:
        print("✅ No files >200KB found!")
        return
    
    print(f"Found {len(oversize)} files >200KB:")
    for f in oversize:
        print(f"  {KB(f):.0f}KB  {os.path.relpath(f, BASE)}")
    
    for f in oversize:
        print(f"\nProcessing: {os.path.relpath(f, BASE)}")
        # Adjust target size based on file size
        sz = KB(f)
        if sz > 500:
            target = 150
        elif sz > 300:
            target = 140
        else:
            target = 130
        split_file_simple(f, target_kb=target)
    
    # Final verification
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'],
                          capture_output=True, text=True, timeout=30)
    remaining = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    
    if remaining:
        print(f"\n⚠️  Still {len(remaining)} files >200KB:")
        for f in remaining:
            print(f"  {KB(f):.0f}KB  {os.path.relpath(f, BASE)}")
    else:
        print(f"\n✅ ALL FILES UNDER 200KB!")

if __name__ == '__main__':
    main()
