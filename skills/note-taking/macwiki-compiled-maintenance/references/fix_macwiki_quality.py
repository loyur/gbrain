#!/usr/bin/env python3
"""
macwiki AI 目录三项 P0 质量修复任务
任务A: 清理 Manual Notes 重复膨胀
任务B: 修复文件名特殊字符
任务C: 清理 finance/AI算力 stub 概念页

使用方式:
  python3 fix_macwiki_quality.py          # 运行全部任务
  python3 fix_macwiki_quality.py a        # 仅任务A
  python3 fix_macwiki_quality.py b        # 仅任务B
  python3 fix_macwiki_quality.py c_sample # 任务C样本检查
  python3 fix_macwiki_quality.py c_delete # 任务C批量删除
  python3 fix_macwiki_quality.py validate # 验证markdown合法性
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
    """
    dirs_to_scan = [
        "finance/AI算力", "ai/记忆系统", "ai/Agent运行经验",
        "ai/AI技术与模型", "ai/AI工程与工具链", "ai/Agent与自动化系统",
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

            manual_notes_indices = [
                i for i, line in enumerate(lines) if line.rstrip() == "## Manual Notes"
            ]
            if len(manual_notes_indices) <= 1:
                continue

            first_idx = manual_notes_indices[0]
            new_lines = lines[:first_idx]
            new_lines.append("## Manual Notes\n")

            # 保留首次段落内容（直到下一个同标题或文件末尾）
            end = first_idx + 1
            while end < len(lines):
                if lines[end].rstrip() == "## Manual Notes":
                    break
                if lines[end].startswith("## ") or lines[end].startswith("# "):
                    break
                new_lines.append(lines[end])
                end += 1

            blocks_removed = len(manual_notes_indices) - 1
            total_blocks_removed += blocks_removed

            with open(fpath, "w", encoding="utf-8") as f:
                f.writelines(new_lines)

            summary.append(f"  {rel_dir}/{fname}: 删除了 {blocks_removed} 个重复")
            total_files_fixed += 1

    return summary, total_files_fixed, total_blocks_removed


# ============================================================
# 任务B：修复文件名特殊字符
# ============================================================
def task_b_fix_filenames():
    """修复文件名中的特殊字符并更新跨文件引用"""
    summary = []

    agent_dir = os.path.join(MACWIKI, "ai/Agent运行经验")
    calc_dir = os.path.join(MACWIKI, "finance/AI算力")

    # 文件1: 【捷佳伟创】柔性钙钛矿量产设备首单落地... 名.md
    old1 = os.path.join(agent_dir,
        "【捷佳伟创】柔性钙钛矿量产设备首单落地，薄膜路线加速打开太空与高端应用场景 名.md")
    new1 = os.path.join(agent_dir, "捷佳伟创-柔性钙钛矿量产设备首单落地.md")
    if os.path.exists(old1):
        with open(old1, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace(
            'title: 【捷佳伟创】柔性钙钛矿量产设备首单落地，薄膜路线加速打开太空与高端应用场景 名',
            'title: 捷佳伟创-柔性钙钛矿量产设备首单落地')
        with open(old1, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old1, new1)
        summary.append(f"  ai/Agent运行经验: 【捷佳伟创】...→ 捷佳伟创-柔性钙钛矿量产设备首单落地.md")

    # 文件2: 捷佳伟创 300724 下一个可能性很高的风口——钙钛矿.md
    old2 = os.path.join(agent_dir,
        "捷佳伟创 300724 下一个可能性很高的风口——钙钛矿.md")
    new2 = os.path.join(agent_dir, "捷佳伟创-300724-钙钛矿.md")
    if os.path.exists(old2):
        with open(old2, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace(
            'title: 捷佳伟创 300724 下一个可能性很高的风口——钙钛矿',
            'title: 捷佳伟创-300724-钙钛矿')
        with open(old2, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old2, new2)
        summary.append(f"  ai/Agent运行经验: 捷佳伟创 300724...→ 捷佳伟创-300724-钙钛矿.md")

    # 文件3: AI PC.md → AI-PC.md
    old3 = os.path.join(calc_dir, "AI PC.md")
    new3 = os.path.join(calc_dir, "AI-PC.md")
    if os.path.exists(old3):
        with open(old3, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace('title: AI PC', 'title: AI-PC')
        with open(old3, "w", encoding="utf-8") as f:
            f.write(content)
        os.rename(old3, new3)
        summary.append(f"  finance/AI算力: AI PC.md → AI-PC.md")
        # 更新 index.md 中的 wikilink
        idx_path = os.path.join(calc_dir, "index.md")
        if os.path.exists(idx_path):
            with open(idx_path, "r", encoding="utf-8") as f:
                idx = f.read()
            if "[[AI PC]]" in idx:
                idx = idx.replace("[[AI PC]]", "[[AI-PC]]")
                with open(idx_path, "w", encoding="utf-8") as f:
                    f.write(idx)
                summary.append(f"  index.md: [[AI PC]] → [[AI-PC]]")

    return summary


# ============================================================
# 任务C：清理 stub 概念页
# ============================================================
def task_c_clean_stubs():
    """扫描 finance/AI算力/ 下的 stub 概念页"""
    calc_dir = os.path.join(MACWIKI, "finance/AI算力")
    candidates = []
    for fname in sorted(os.listdir(calc_dir)):
        if not fname.endswith(".md"):
            continue
        fpath = os.path.join(calc_dir, fname)
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read()
        lines = content.strip().split("\n")
        if len(lines) > 30:
            continue
        if "type: concept" not in content:
            continue
        is_stub = False
        if "成分股待补充" in content:
            is_stub = True
        if "status: draft" in content and not any(
            kw in content for kw in ["## 关键信息", "## 产业趋势", "核心逻辑", "投资要点"]
        ):
            is_stub = True
        if len(lines) <= 10:
            is_stub = True
        if is_stub:
            candidates.append((fname, len(lines)))
    return candidates


def validate_markdown(filepath):
    """基础 markdown 合法性检查"""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        if not content.strip():
            return False, "Empty file"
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
        cands = task_c_clean_stubs()
        print(f"发现 {len(cands)} 个 stub 候选（样本检查前20）:")
        for fname, lines in cands[:20]:
            print(f"  {lines:3d}行 {fname}")
        print(f"\n共 {len(cands)} 候选")

    elif len(sys.argv) > 1 and sys.argv[1] == "c_delete":
        calc_dir = os.path.join(MACWIKI, "finance/AI算力")
        cands = task_c_clean_stubs()
        for fname, _ in cands:
            os.remove(os.path.join(calc_dir, fname))
        print(f"已删除 {len(cands)} 个 stub 文件")

    elif len(sys.argv) > 1 and sys.argv[1] == "validate":
        issues = []
        for root, dirs, files in os.walk(MACWIKI):
            for f in files:
                if f.endswith(".md"):
                    fpath = os.path.join(root, f)
                    ok, msg = validate_markdown(fpath)
                    if not ok:
                        rel = os.path.relpath(fpath, MACWIKI)
                        issues.append(f"  {rel}: {msg}")
        if issues:
            print(f"发现 {len(issues)} 个 markdown 问题:")
            for i in issues[:20]:
                print(i)
            if len(issues) > 20:
                print(f"  ... 还有 {len(issues)-20} 个")
        else:
            print("所有检查的文件 markdown 合法")

    elif len(sys.argv) > 1 and sys.argv[1] == "a":
        s, f, b = task_a_clean_manual_notes()
        for l in s: print(l)
        print(f"\n修复 {f} 文件，删除 {b} 重复块")

    elif len(sys.argv) > 1 and sys.argv[1] == "b":
        for l in task_b_fix_filenames(): print(l)

    else:
        print("== 任务A: 清理 Manual Notes ==")
        s, f, b = task_a_clean_manual_notes()
        for l in s: print(l)
        print(f"\n修复 {f} 文件，删除 {b} 重复块\n")

        print("== 任务B: 文件名修复 ==")
        for l in task_b_fix_filenames(): print(l)
        print()

        print("== 任务C: Stub 检查 ==")
        cands = task_c_clean_stubs()
        for fname, lines in cands[:20]:
            print(f"  {lines:3d}行 {fname}")
        if len(cands) > 20: print(f"  ... {len(cands)-20} 更多")
        print(f"共 {len(cands)} 候选")
