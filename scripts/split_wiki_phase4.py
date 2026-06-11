#!/usr/bin/env python3
"""
Phase 4: Byte-accurate splitting. Split all .md files >200KB into ~140KB chunks.
Uses actual os.path.getsize() for verification.
"""
import os
import subprocess

BASE = "/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled"
TARGET_BYTES = 140 * 1024  # ~140KB target

def read_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()

def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)

def split_file_size(path):
    """Split file into chunks of ~TARGET_BYTES using line-based byte estimation"""
    name = os.path.relpath(path, BASE)
    size = os.path.getsize(path)
    print(f"\n  {name} ({size/1024:.0f}KB)")
    
    content = read_file(path)
    lines = content.split('\n')
    
    # Find frontmatter boundary
    fm_end = 0
    fm_count = 0
    in_fm = False
    for i, line in enumerate(lines):
        if line.strip() == '---':
            if not in_fm:
                in_fm = True
            else:
                fm_end = i + 1
                in_fm = False
                break
    
    header = '\n'.join(lines[:fm_end]) + '\n'
    body = lines[fm_end:]
    
    header_bytes = len(header.encode('utf-8'))
    target = TARGET_BYTES - header_bytes
    
    # Build chunks by accumulating bytes
    chunks = []
    current = []
    current_bytes = len('# Chunk\n'.encode('utf-8'))  # minimal header
    
    for line in body:
        line_bytes = len((line + '\n').encode('utf-8'))
        if current_bytes + line_bytes > target and current:
            chunks.append(current)
            current = [line]
            current_bytes = len('# Chunk\n'.encode('utf-8')) + line_bytes
        else:
            current.append(line)
            current_bytes += line_bytes
    
    if current:
        chunks.append(current)
    
    print(f"    Splitting into {len(chunks)} chunks")
    
    basename = os.path.basename(path).replace('.md', '')
    rel_dir = os.path.dirname(path)
    
    for i, chunk_lines in enumerate(chunks):
        part_header = f"{header}# {basename} - Part {i+1}\n"
        part_content = part_header + '\n'.join(chunk_lines)
        part_path = os.path.join(rel_dir, f"{basename}-part{i+1}.md")
        write_file(part_path, part_content)
        sz = os.path.getsize(part_path)
        print(f"      Part {i+1}: {sz/1024:.0f}KB {'✓' if sz < 200*1024 else '⚠️ >200KB'}")
    
    # Rewrite original as index
    index = f"---\ntitle: {basename} (索引)\ntype: compiled\ndomain: finance\ncategory: index\ntags: [compiled, split]\n---\n\n# {basename} (索引)\n\n> 按内容分段如下：\n\n"
    for i in range(len(chunks)):
        index += f"- [Part {i+1}]({basename}-part{i+1}.md)\n"
    write_file(path, index)
    print(f"    ✓ Index: {os.path.getsize(path)/1024:.0f}KB")
    return True

def main():
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'],
                          capture_output=True, text=True, timeout=30)
    oversize = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    
    if not oversize:
        print("✅ No files >200KB found!")
        return 0
    
    print(f"Found {len(oversize)} files >200KB:")
    for f in oversize:
        sz = os.path.getsize(f) / 1024
        print(f"  {sz:.0f}KB  {os.path.relpath(f, BASE)}")
    
    for f in oversize:
        split_file_size(f)
    
    # Full verification
    result = subprocess.run(['find', BASE, '-name', '*.md', '-size', '+200k'],
                          capture_output=True, text=True, timeout=30)
    final = [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
    
    if final:
        print(f"\n⚠️  {len(final)} files still >200KB:")
        for f in final:
            print(f"  {os.path.getsize(f)/1024:.0f}KB  {os.path.relpath(f, BASE)}")
        return 1
    else:
        print(f"\n✅ ALL FILES UNDER 200KB!")
        return 0

if __name__ == '__main__':
    exit(main())
