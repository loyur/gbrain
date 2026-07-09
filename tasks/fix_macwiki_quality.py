#!/usr/bin/env python3
"""
macwiki AI 目录三项 P0 质量修复任务
任务A: 清理 Manual Notes 重复膨胀
任务B: 修复文件名特殊字符
任务C: 清理 finance/AI算力 stub 概念页
"""

import os
import re
import glob
import shutil

MACWIKI = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki")

# ============================================================
# 任务A：清理 Manual Notes 重复
# ============================================================
def task_a_clean_manual_notes():
    """
    扫描 finance/AI算力/、ai/记忆系统/、ai/Agent运行经验/ 等目录下所有 .md 文件。
    对每个文件，如果 ## Manual Notes 出现 > 1 次，保留首次出现的段，删除后续所有重复。
    特别处理 AI芯片.md（70次重复）和 AI产业.md（13次重复）。
    """
    dirs_to_scan = [
        "finance/AI算力",
        "ai/记忆系统",
        "ai/Agent运行经验",
        "ai/AI技术与模型",
        "ai/AI工程与工具链",
        "ai/Agent与自动化系统",
    ]
    
    summary = []
    total_files_fixed = 0
    total_blocks_removed = 0
    
    for rel_dir in dirs_to_scan:
        full_dir = os.path.join(MACWIKI, rel_dir)
        if not os.path.isdir(full_dir):
            continue
        for fname in sorted(os.listdir(full_dir)):
            if not fname.endswith(".md"):
                continue
            fpath = os.path.join(full_dir, fname)
            
            with open(fpath, "r", encoding="utf-8") as f:
                lines = f.readlines()
            
            # Find all lines matching "## Manual Notes"
            manual_notes_indices = []
            for i, line in enumerate(lines):
                if line.rstrip() == "## Manual Notes":
                    manual_notes_indices.append(i)
            
            if len(manual_notes_indices) <= 1:
                continue  # No duplication
            
            # Keep lines up to and including the first ## Manual Notes section
            # We need to find where the first ## Manual Notes section ends.
            # The pattern is:
            # ## Manual Notes
            # (optional content)
            # (next section or end)
            
            first_idx = manual_notes_indices[0]
            
            # Find where the first ## Manual Notes section ends.
            # A section ends at the next heading (## or #) or EOF.
            # But looking at the files, the pattern is:
            # ## Manual Notes\n\n<!-- AUTO-GENERATED:WIKI-MANAGER END -->\n\n## Manual Notes...  
            # So let's just find where the next ## or # heading starts after the first Manual Notes.
            
            # Strategy: Find the first occurrence of ## Manual Notes.
            # Then find the next heading (## ... or # ...) after it.
            # Everything from the second ## Manual Notes onward gets deleted.
            
            # Actually simpler: split on all ## Manual Notes occurrences, keep everything 
            # before and including the first one, but truncate the first one's content
            # at the next heading boundary (if there's anything useful after it).
            
            # Let me look at the actual pattern:
            # first ## Manual Notes might have content (like "<!-- AUTO-GENERATED:WIKI-MANAGER END -->")
            # Then the next ## Manual Notes repeats
            # We want to keep the first occurrence's content as-is, 
            # and remove all subsequent ## Manual Notes + their content.
            
            new_lines = lines[:first_idx]  # Everything before first ## Manual Notes
            new_lines.append("## Manual Notes\n")  # Keep the first header
            
            # Now add content of the first ## Manual Notes section (until next heading)
            first_section_end = first_idx + 1
            while first_section_end < len(lines):
                line = lines[first_section_end]
                # Stop at the next ## Manual Notes (or any next heading)
                if line.rstrip() == "## Manual Notes":
                    break
                if line.startswith("## ") or line.startswith("# "):
                    break
                new_lines.append(line)
                first_section_end += 1
            
            blocks_removed = len(manual_notes_indices) - 1
            total_blocks_removed += blocks_removed
            
            with open(fpath, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
            
            rel_path = os.path.join(rel_dir, fname)
            summary.append(f"  ✅ {rel_path}: 删除了 {blocks_removed} 个重复的 Manual Notes 块")
            total_files_fixed += 1
    
    return summary, total_files_fixed, total_blocks_removed


# ============================================================
# 任务B：修复文件名特殊字符
# ============================================================
def task_b_fix_filenames():
    """
    - ai/Agent运行经验/下:
      【捷佳伟创】柔性钙钛矿量产设备首单落地... 名.md → 捷佳伟创-柔性钙钛矿量产设备首单落地.md
      捷佳伟创 300724 下一个可能性很高的风口——钙钛矿.md → 捷佳伟创-300724-钙钛矿.md
    - finance/AI算力/下:
      AI PC.md → AI-PC.md
    - 更新 finance/AI算力/index.md 中指向 AI PC 的 wikilink
    """
    summary = []
    
    # --- B1: ai/Agent运行经验/ ---
    agent_dir = os.path.join(MACWIKI, "ai/Agent运行经验")
    
    # 文件1: 【捷佳伟创】...名.md
    old_name1 = os.path.join(agent_dir, "【捷佳伟创】柔性钙钛矿量产设备首单落地，薄膜路线加速打开太空与高端应用场景 名.md")
    new_name1 = os.path.join(agent_dir, "捷佳伟创-柔性钙钛矿量产设备首单落地.md")
    if os.path.exists(old_name1):
        # Update internal wikilinks/references in the file content first
        with open(old_name1, "r", encoding="utf-8") as f:
            content = f.read()
        # Update the title frontmatter
        content = content.replace(
            'title: 【捷佳伟创】柔性钙钛矿量产设备首单落地，薄膜路线加速打开太空与高端应用场景 名',
            'title: 捷佳伟创-柔性钙钛矿量产设备首单落地'
        )
        with open(old_name1, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old_name1, new_name1)
        summary.append(f"  ✅ 重命名: 【捷佳伟创】...名.md → 捷佳伟创-柔性钙钛矿量产设备首单落地.md")
    else:
        summary.append(f"  ⚠️ 文件不存在: 【捷佳伟创】柔性钙钛矿量产设备首单落地... 名.md")
    
    # 文件2: 捷佳伟创 300724 ... 钙钛矿.md
    old_name2 = os.path.join(agent_dir, "捷佳伟创 300724 下一个可能性很高的风口——钙钛矿.md")
    new_name2 = os.path.join(agent_dir, "捷佳伟创-300724-钙钛矿.md")
    if os.path.exists(old_name2):
        with open(old_name2, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace(
            'title: 捷佳伟创 300724 下一个可能性很高的风口——钙钛矿',
            'title: 捷佳伟创-300724-钙钛矿'
        )
        with open(old_name2, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old_name2, new_name2)
        summary.append(f"  ✅ 重命名: 捷佳伟创 300724...钙钛矿.md → 捷佳伟创-300724-钙钛矿.md")
    else:
        summary.append(f"  ⚠️ 文件不存在: 捷佳伟创 300724...钙钛矿.md")
    
    # --- B2: finance/AI算力/下 AI PC.md → AI-PC.md ---
    calc_dir = os.path.join(MACWIKI, "finance/AI算力")
    
    old_name3 = os.path.join(calc_dir, "AI PC.md")
    new_name3 = os.path.join(calc_dir, "AI-PC.md")
    if os.path.exists(old_name3):
        # Update frontmatter title
        with open(old_name3, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace(
            'title: AI PC',
            'title: AI-PC'
        )
        with open(old_name3, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old_name3, new_name3)
        summary.append(f"  ✅ 重命名: AI PC.md → AI-PC.md")
    else:
        summary.append(f"  ⚠️ 文件不存在: AI PC.md (可能已重命名)")
    
    # --- B3: 更新 index.md 中的 wikilink ---
    index_path = os.path.join(calc_dir, "index.md")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            content = f.read()
        
        if "[[AI PC]]" in content:
            content = content.replace("[[AI PC]]", "[[AI-PC]]")
            with open(index_path, "w", encoding="utf-8") as f:
                f.write(content)
            summary.append(f"  ✅ 更新 index.md: [[AI PC]] → [[AI-PC]]")
        else:
            summary.append(f"  ⚠️ index.md 中未找到 [[AI PC]] 引用")
    else:
        summary.append(f"  ⚠️ index.md 不存在")
    
    return summary


# ============================================================
# 任务C：清理 stub 概念页
# ============================================================
def task_c_clean_stubs(sample_only=False):
    """
    扫描 finance/AI算力/ 下所有概念页。
    判定标准: 内容仅包含模板化的一句话简介 + "成分股待补充" 或类似空字段，<30行，无实质内容。
    对符合的文件进行删除。
    """
    calc_dir = os.path.join(MACWIKI, "finance/AI算力")
    stub_keywords = [
        "成分股待补充",
        "概念简介",
        "stock_count:",
        "concept_code:",
        "related_stocks:",
        "status: draft",
        "type: concept",
    ]
    
    # Templates that signal a stub
    stub_content_patterns = [
        # 概念简介 + 成分股待补充
        r"## 概念简介\n\n.*\n\n## 成分股待补充",
        # Very short concept pages
        r"## 概念简介\n\n.*是.*概念板块",
    ]
    
    candidates = []
    all_files = sorted(os.listdir(calc_dir))
    
    for fname in all_files:
        if not fname.endswith(".md"):
            continue
        fpath = os.path.join(calc_dir, fname)
        
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read()
        lines = content.strip().split("\n")
        
        # Skip files that are clearly not concept stubs
        if len(lines) > 30:
            continue
        
        # Check if it has type: concept
        if "type: concept" not in content:
            continue
        
        # Check for stub indicators
        is_stub = False
        
        # Check #1: Has "成分股待补充"
        if "成分股待补充" in content:
            is_stub = True
        
        # Check #2: Has only concept intro + related_stocks + status: draft
        # (no actual discussion content)
        if "status: draft" in content and not any(kw in content for kw in ["## 关键信息", "## 产业趋势", "核心逻辑", "投资要点"]):
            is_stub = True
        
        # Check #3: Less than 10 lines (just frontmatter)
        if len(lines) <= 10:
            is_stub = True
        
        if is_stub:
            candidates.append((fname, len(lines)))
    
    return candidates


# ============================================================
# 验证 markdown 合法性
# ============================================================
def validate_markdown(filepath):
    """Basic markdown validation - check file is readable and has valid structure"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        # Check it's not empty
        if not content.strip():
            return False, "Empty file"
        # Check frontmatter is balanced
        if content.startswith("---"):
            parts = content.split("---", 2)
            if len(parts) < 3:
                return False, "Unbalanced frontmatter"
        return True, "OK"
    except Exception as e:
        return False, str(e)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "c_sample":
        # Task C sample check
        candidates = task_c_clean_stubs(sample_only=True)
        print(f"Found {len(candidates)} stub candidates (sample check):")
        for fname, lines in candidates[:20]:
            print(f"  {lines:3d}行 {fname}")
        print(f"\nTotal candidates: {len(candidates)}")
    
    elif len(sys.argv) > 1 and sys.argv[1] == "c_delete":
        # Task C bulk delete
        candidates = task_c_clean_stubs()
        print(f"将会删除 {len(candidates)} 个 stub 文件:")
        for fname, lines in candidates:
            print(f"  {lines:3d}行 {fname}")
        print(f"\n共 {len(candidates)} 个 stub 文件")
    
    elif len(sys.argv) > 1 and sys.argv[1] == "a":
        # Task A only
        summary, total_files, total_blocks = task_a_clean_manual_notes()
        print(f"任务A: 清理 Manual Notes 重复")
        for s in summary:
            print(s)
        print(f"\n共修复 {total_files} 个文件，删除 {total_blocks} 个重复块")
    
    elif len(sys.argv) > 1 and sys.argv[1] == "b":
        # Task B only
        summary = task_b_fix_filenames()
        print(f"任务B: 修复文件名特殊字符")
        for s in summary:
            print(s)
    
    elif len(sys.argv) > 1 and sys.argv[1] == "validate":
        # Validate all modified files
        base = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki")
        issues = []
        for root, dirs, files in os.walk(base):
            for f in files:
                if f.endswith(".md"):
                    fpath = os.path.join(root, f)
                    ok, msg = validate_markdown(fpath)
                    if not ok:
                        rel = os.path.relpath(fpath, base)
                        issues.append(f"  ❌ {rel}: {msg}")
        if issues:
            print(f"Markdown 验证发现 {len(issues)} 个问题:")
            for i in issues:
                print(i)
        else:
            print("✅ 所有检查的文件 markdown 格式合法")
    
    else:
        # Run all tasks
        print("=" * 60)
        print("任务A: 清理 Manual Notes 重复")
        print("=" * 60)
        a_summary, a_files, a_blocks = task_a_clean_manual_notes()
        for s in a_summary:
            print(s)
        print(f"\n共修复 {a_files} 个文件，删除 {a_blocks} 个重复块\n")
        
        print("=" * 60)
        print("任务B: 修复文件名特殊字符")
        print("=" * 60)
        b_summary = task_b_fix_filenames()
        for s in b_summary:
            print(s)
        print()
        
        print("=" * 60)
        print("任务C: 清理 stub 概念页 (样本检查)")
        print("=" * 60)
        candidates = task_c_clean_stubs(sample_only=True)
        for fname, lines in candidates[:20]:
            print(f"  {lines:3d}行 {fname}")
        if len(candidates) > 20:
            print(f"  ... 还有 {len(candidates)-20} 个")
        print(f"\n共发现 {len(candidates)} 个 stub 候选文件")
