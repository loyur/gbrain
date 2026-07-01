#!/usr/bin/env python3
"""
fix_wikilinks.py — 修复 macwiki 下已编译 .md 文件中的断裂 wikilink

功能：
  扫描 macwiki/ 下所有 .md 文件，查找指向 raw 路径或不存在页面的 wikilink。
  对于 [[domain/raw/xxx]] 或 [[macraw/xxx]] 格式的 wikilink：
    - 如果 macwiki/domain/xxx.md 存在 → 改写为 [[domain/xxx|xxx]]
    - 如果不存在 → 删除 wikilink 标记，保留纯文本（链接文字）
  也处理指向任何不存在的 wiki 页面的 wikilink。

用法：
  python3 fix_wikilinks.py                    # dry-run 模式，只输出计划
  python3 fix_wikilinks.py --apply            # 实际执行修改
  python3 fix_wikilinks.py --whitelist file1.md,file2.md  # 跳过某些文件
  python3 fix_wikilinks.py --macwiki /path    # 自定义 macwiki 路径

输出统计：
  扫描文件数、找到的断裂链接数、修复数、保留纯文本数
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

# ── 默认配置 ──────────────────────────────────────────────────
DEFAULT_MACWIKI = os.path.expanduser(
    "~/.hermes/skills/rainevo/memory/macwiki/"
)

# ── wikilink 模式 ────────────────────────────────────────────
# 匹配 [[target|label]] 或 [[target]]
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]|]*))?\]\]")

# raw 路径模式 — 匹配 ${domain}/raw/... 或 macraw/...
RAW_PATH_RE = re.compile(
    r"^(?:"
    r"(?P<domain>[a-zA-Z0-9_\-]+)/raw/(?P<rest>.+?)"  # domain/raw/xxx
    r"|"
    r"macraw/(?P<macraw_rest>.+?)"                     # macraw/xxx
    r")$"
)


def find_md_files(macwiki_base: str) -> list[str]:
    """递归扫描 macwiki 下所有 .md 文件，排除 raw 目录和 .obsidian"""
    result = []
    macwiki_base = os.path.abspath(macwiki_base)
    for root, dirs, files in os.walk(macwiki_base):
        # 跳过 raw 子目录
        dirs[:] = [d for d in dirs if d not in ("raw", ".obsidian")]
        for f in files:
            if f.endswith(".md"):
                result.append(os.path.join(root, f))
    return result


def wikilink_label(target: str, label: str | None) -> str:
    """从 wikilink 目标提取纯文本标签"""
    if label and label.strip():
        return label.strip()
    # 从末尾取文件名部分
    return os.path.basename(target).replace(".md", "")


def resolve_target(target: str) -> tuple[str, str, str] | None:
    """解析 wikilink 目标路径。
    
    返回 (domain, filename_without_ext, compiled_path) 或 None。
    """
    m = RAW_PATH_RE.match(target)
    if m:
        domain = m.group("domain")
        rest = m.group("rest")
        if domain and rest:
            compiled_path = os.path.join(domain, rest) + ".md"
            return (domain, os.path.basename(rest), compiled_path)
        # macraw/xxx — macraw 被视为一个"domain"级别
        macraw_rest = m.group("macraw_rest")
        if macraw_rest:
            compiled_path = macraw_rest + ".md"
            return ("macraw", os.path.basename(macraw_rest), compiled_path)
    return None


def is_broken_link(
    target: str, macwiki_base: str
) -> tuple[str, str, str] | None:
    """检查 wikilink 是否为断裂链接。
    
    返回 (action_type, new_wikilink_or_text, label) 或 None（正常链接）。
    
    action_type: 'fix' 或 'drop'
    
    规则：
    - 跳过目录 wikilink（尾部带 /，如 [[domain/sub/|label]]）
    - [[domain/raw/xxx]] → 检查 domain/xxx.md 是否存在
    - [[macraw/xxx]] → 检查 macwiki 下 xxx.md 是否存在
    - [[domain/sub/file.md]] → 先去 .md 后缀再检查
    - 其他指向不存在的 wiki 页面的链接（不含 raw）
    """
    # ── 跳过目录链接（Obsidian 文件夹笔记） ──
    if target.endswith("/"):
        return None
    
    # ── 处理 raw/ 类链接 ──
    resolved = resolve_target(target)
    if resolved:
        domain, filename, compiled_path = resolved
        full_path = os.path.join(macwiki_base, compiled_path)
        
        # 从 raw 路径提取标签（去掉 .md 后缀）
        label_from_target = filename
        
        if os.path.exists(full_path):
            # 修复为 [[domain/xxx|xxx]]（不含 .md 后缀）
            new_path = compiled_path.replace(".md", "")
            new_link = f"[[{new_path}|{label_from_target}]]"
            return ("fix", new_link, label_from_target)
        else:
            # 保留纯文本（使用原始标签或 basename）
            return ("drop", label_from_target, label_from_target)
    
    # ── 处理指向不存在 wiki 页面的链接 ──
    # 跳过外部链接（http、mailto 等）
    if target.startswith("http") or target.startswith("mailto"):
        return None
    
    # 去掉可能存在的 .md 后缀后再检查
    clean_target = target
    if clean_target.endswith(".md"):
        clean_target = clean_target[:-3]
    
    # 检查目标文件（加 .md）是否存在
    maybe_path = clean_target + ".md"
    full_path = os.path.join(macwiki_base, maybe_path)
    if not os.path.exists(full_path):
        # 只处理 domain/xxx 或 domain/sub/xxx 格式
        if "/" in clean_target:
            return ("drop", os.path.basename(clean_target), os.path.basename(clean_target))
    
    return None  # 正常链接，不处理


def process_file(
    filepath: str,
    macwiki_base: str,
    whitelist: set[str] | None = None,
    dry_run: bool = True,
) -> dict:
    """处理单个文件，返回统计字典。"""
    stats = {
        "broken": 0,
        "fixed": 0,
        "dropped": 0,
        "skipped": False,
    }
    
    # 白名单检查
    if whitelist:
        rel_path = os.path.relpath(filepath, macwiki_base)
        if rel_path in whitelist or os.path.basename(filepath) in whitelist:
            stats["skipped"] = True
            return stats
    
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    
    lines = content.split("\n")
    new_lines = list(lines)
    modified = False
    modifications = []
    
    for i, line in enumerate(lines):
        matches = list(WIKILINK_RE.finditer(line))
        if not matches:
            continue
        
        new_line = line
        offset = 0
        
        for m in matches:
            full_match = m.group(0)
            target = m.group(1)
            label = m.group(2)
            
            result = is_broken_link(target.strip(), macwiki_base)
            if result is None:
                continue
            
            action_type, replacement, label_text = result
            stats["broken"] += 1
            
            if action_type == "fix":
                stats["fixed"] += 1
                # 在原始 line 中的范围
                start = m.start() + offset
                end = m.end() + offset
                new_line = new_line[:start] + replacement + new_line[end:]
                offset += len(replacement) - len(full_match)
                modifications.append(
                    (i + 1, full_match, replacement, "修复")
                )
            elif action_type == "drop":
                stats["dropped"] += 1
                start = m.start() + offset
                end = m.end() + offset
                new_line = new_line[:start] + label_text + new_line[end:]
                offset += len(label_text) - len(full_match)
                modifications.append(
                    (i + 1, full_match, label_text, "保留纯文本")
                )
        
        if new_line != line:
            new_lines[i] = new_line
            modified = True
    
    if not modified:
        return stats
    
    # ── 输出修改计划 ──
    rel_path = os.path.relpath(filepath, macwiki_base)
    print(f"\n{'─' * 60}")
    print(f"📄 {rel_path}")
    print(f"{'─' * 60}")
    for lineno, old, new, action in modifications:
        print(f"  L{lineno} {action}:")
        print(f"    - {old}")
        print(f"    + {new}")
    
    # ── 实际修改（仅在非 dry-run 时） ──
    if not dry_run:
        # 备份
        bak_path = filepath + ".bak.wikilink"
        shutil.copy2(filepath, bak_path)
        # 写入
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("\n".join(new_lines))
        print(f"  ✅ 已修改（备份: {os.path.basename(bak_path)}）")
    else:
        print(f"  🔷 dry-run，未实际修改")
    
    return stats


def main():
    parser = argparse.ArgumentParser(
        description="修复 macwiki 下已编译 .md 文件中的断裂 wikilink"
    )
    parser.add_argument(
        "--macwiki",
        default=DEFAULT_MACWIKI,
        help=f"macwiki 基础路径（默认: {DEFAULT_MACWIKI}）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="实际执行修改（默认 dry-run）",
    )
    parser.add_argument(
        "--whitelist",
        default="",
        help="白名单文件列表，逗号分隔（相对于 macwiki 的路径或文件名）",
    )
    parser.add_argument(
        "--file",
        dest="single_file",
        default="",
        help="只处理单个文件（相对于 macwiki 的路径）",
    )
    args = parser.parse_args()
    
    macwiki_base = os.path.abspath(os.path.expanduser(args.macwiki))
    if not os.path.isdir(macwiki_base):
        print(f"❌ 错误: macwiki 目录不存在: {macwiki_base}")
        sys.exit(1)
    
    whitelist = set()
    if args.whitelist:
        whitelist = {w.strip() for w in args.whitelist.split(",") if w.strip()}
    
    mode = "dry-run" if not args.apply else "apply"
    print(f"🔧 fix_wikilinks.py — 模式: {mode}")
    print(f"📁 macwiki: {macwiki_base}")
    if whitelist:
        print(f"⏭️  白名单: {', '.join(sorted(whitelist))}")
    print()
    
    # ── 扫描文件 ──
    if args.single_file:
        files = [os.path.join(macwiki_base, args.single_file)]
    else:
        files = find_md_files(macwiki_base)
    
    files.sort()
    print(f"🔍 扫描到 {len(files)} 个 .md 文件")
    
    # ── 处理 ──
    total_broken = 0
    total_fixed = 0
    total_dropped = 0
    total_skipped = 0
    modified_files = 0
    
    for filepath in files:
        stats = process_file(filepath, macwiki_base, whitelist, dry_run=not args.apply)
        total_broken += stats["broken"]
        total_fixed += stats["fixed"]
        total_dropped += stats["dropped"]
        if stats["skipped"]:
            total_skipped += 1
        if stats["broken"] > 0:
            modified_files += 1
    
    # ── 汇总 ──
    print(f"\n{'=' * 60}")
    print(f"📊 汇总统计")
    print(f"{'=' * 60}")
    print(f"  扫描文件数:       {len(files)}")
    print(f"  白名单跳过文件:    {total_skipped}")
    print(f"  含断裂链接的文件:  {modified_files}")
    print(f"  找到的断裂链接:    {total_broken}")
    print(f"  修复为正常链接:    {total_fixed}")
    print(f"  保留纯文本:        {total_dropped}")
    print(f"  操作模式:          {'dry-run（未实际修改）' if not args.apply else '已实际修改'}")
    
    if total_broken == 0:
        print(f"\n✅ 没有发现断裂 wikilink！")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
