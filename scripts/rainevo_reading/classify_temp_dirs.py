#!/usr/bin/env python3
"""
classify_temp_dirs.py — 对 macraw/finance/ 下暂存目录添加 category 标记

用法:
  python classify_temp_dirs.py <目录路径> [--dry-run] [--sample N] [--force-category CAT]
  python classify_temp_dirs.py <目录路径> --force-category news-flash   # 全量打标签

策略:
  - 文件已有非空 category (非 "" 或 '""') → 跳过不修改
  - 文件 category 为空或无 frontmatter → 按规则判断

分类规则:
  - cls-                       → news-flash
  - eastmoney-link- + 宏观关键词 → 宏观研究
  - eastmoney-link- + 其他     → 研报
  - daily-news                 → 每日信息汇总
  - 韭研公社 + 市场热点关键词   → 市场热点
  - 韭研公社 + 其他            → news-flash
  - zsxq + 市场热点关键词       → 市场热点
  - zsxq + 宏观关键词          → 宏观研究
  - zsxq + 其他                → news-flash
  - 个股代码（*.SZ-*等）       → uncertain（需人工判断）
  - 其余                       → news-flash
"""

import os
import re
import sys
import random
import argparse
from pathlib import Path

# 宏观关键词
MACRO_KEYWORDS = [
    '宏观', '通胀', 'GDP', 'CPI', 'PPI', 'PMI',
    '货币政策', '央行', '降准', '降息', '加息', '美联储',
    '经济数据', '经济增速', '经济下行', '经济复苏',
    '财政政策', '国债', '地方债', '社融', 'M2',
    '利率', '准备金率', '逆回购', 'MLF', 'LPR',
]

# 市场热点关键词
HOTSPOT_KEYWORDS = [
    '热点', '涨停', '连板', '复盘', '盘前', '盘面',
    '题材', '龙头', '情绪', '板块',
    '市场机会', '下周预测', '走势', '每日财经',
    '概念股', '公告大全', '全球市场',
]

# 个股代码模式
STOCK_CODE_PATTERN = re.compile(r'\d{6}\.(SZ|SH|BJ)[-\s]')


def has_frontmatter(content: str) -> bool:
    return content.startswith('---\n')


def get_frontmatter_end(content: str) -> int:
    if not content.startswith('---\n'):
        return -1
    second_delim = content.find('\n---\n', 4)
    if second_delim == -1:
        return -1
    return second_delim + 5


def get_frontmatter_lines(content: str) -> list:
    end = get_frontmatter_end(content)
    if end == -1:
        return []
    fm = content[4:end-5]
    return fm.split('\n')


def get_existing_category(content: str) -> str | None:
    """返回已有的 category 值，没有则返回 None"""
    if not has_frontmatter(content):
        return None
    fm_lines = get_frontmatter_lines(content)
    for line in fm_lines:
        m = re.match(r'^category\s*:\s*(.+)$', line.strip())
        if m:
            val = m.group(1).strip()
            if val in ('', '""', "''"):
                return None  # 视为空
            return val
    return None


def set_category_in_content(content: str, category: str) -> str:
    if not has_frontmatter(content):
        return f'---\ncategory: {category}\n---\n\n{content}'

    end = get_frontmatter_end(content)
    if end == -1:
        return f'---\ncategory: {category}\n---\n\n{content}'

    fm_text = content[4:end-5]
    lines = fm_text.split('\n')

    new_lines = []
    has_category = False
    for line in lines:
        if re.match(r'^category\s*:', line):
            new_lines.append(f'category: {category}')
            has_category = True
        else:
            new_lines.append(line)

    if not has_category:
        new_lines.append(f'category: {category}')

    new_fm = '\n'.join(new_lines)
    return content[:4] + new_fm + content[end-5:]


def classify_file(filepath: str) -> tuple[str, str]:
    """返回 (category, reason)"""
    filename = os.path.basename(filepath)
    name = Path(filename).stem

    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception as e:
        return ('uncertain', f'read_error: {e}')

    content_lower = content.lower()

    # --- 规则 1: cls- → news-flash ---
    if 'cls-' in name:
        return ('news-flash', 'cls')

    # --- 规则 2: daily-news → 每日信息汇总 ---
    if 'daily-news' in name:
        return ('每日信息汇总', 'daily-news')

    # --- 规则 3: eastmoney-link- ---
    if 'eastmoney-link-' in name:
        for kw in MACRO_KEYWORDS:
            if kw.lower() in content_lower:
                return ('宏观研究', 'eastmoney-link+macro')
        return ('研报', 'eastmoney-link')

    # --- 规则 4: 韭研公社 ---
    if '韭研公社' in filename:
        name_has_hotspot = any(kw in filename for kw in HOTSPOT_KEYWORDS)
        content_has_hotspot = any(kw.lower() in content_lower for kw in HOTSPOT_KEYWORDS)
        if name_has_hotspot or content_has_hotspot:
            return ('市场热点', 'jiuyan+hotspot')
        return ('news-flash', 'jiuyan')

    # --- 规则 5: zsxq ---
    if 'zsxq' in name:
        hotspot = any(kw.lower() in content_lower for kw in HOTSPOT_KEYWORDS)
        macro = any(kw.lower() in content_lower for kw in MACRO_KEYWORDS)
        if hotspot:
            return ('市场热点', 'zsxq+hotspot')
        if macro:
            return ('宏观研究', 'zsxq+macro')
        return ('news-flash', 'zsxq')

    # --- 规则 6: 个股代码 ---
    if STOCK_CODE_PATTERN.search(filename):
        return ('uncertain', 'stock_code')

    # --- fallback: news-flash ---
    return ('news-flash', 'fallback')


def main():
    parser = argparse.ArgumentParser(description='对暂存目录文件添加 category 标记')
    parser.add_argument('directory', help='目标目录路径')
    parser.add_argument('--dry-run', action='store_true', help='仅预览，不修改文件')
    parser.add_argument('--sample', type=int, default=50, help='抽样验证数量')
    parser.add_argument('--force-category', help='强制所有文件使用此 category，跳过规则判断')
    parser.add_argument('--overwrite', action='store_true', help='覆盖已有非空 category')
    args = parser.parse_args()

    dir_path = Path(args.directory)
    if not dir_path.is_dir():
        print(f'错误: 目录不存在: {dir_path}')
        sys.exit(1)

    md_files = sorted(dir_path.glob('*.md'))
    total = len(md_files)
    print(f'找到 {total} 个 .md 文件')

    category_counts: dict[str, int] = {}
    uncertain_files: list[tuple[str, str]] = []
    modified_files: list[str] = []
    skipped_existing: list[str] = []

    for i, fp in enumerate(md_files):
        try:
            with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
        except Exception as e:
            print(f'  错误: 无法读取 {fp.name}: {e}')
            continue

        # 检查已有非空 category（除非 --force-category 或 --overwrite）
        existing_cat = get_existing_category(content)
        if existing_cat is not None and not args.force_category and not args.overwrite:
            category_counts[f'[已有]{existing_cat}'] = category_counts.get(f'[已有]{existing_cat}', 0) + 1
            skipped_existing.append(str(fp))
            if args.dry_run:
                print(f'  [{i+1}/{total}] {fp.name} → 跳过 (已有: {existing_cat})')
            continue

        # 判断 category
        if args.force_category:
            category = args.force_category
            reason = 'force'
        else:
            category, reason = classify_file(str(fp))

        category_counts[category] = category_counts.get(category, 0) + 1

        if category == 'uncertain':
            uncertain_files.append((str(fp), reason))
            if args.dry_run:
                print(f'  [{i+1}/{total}] {fp.name} → {category} ({reason})')
            continue

        if args.dry_run:
            print(f'  [{i+1}/{total}] {fp.name} → {category} ({reason})')
            continue

        # 修改文件
        new_content = set_category_in_content(content, category)
        if new_content != content:
            with open(fp, 'w', encoding='utf-8') as f:
                f.write(new_content)
            modified_files.append(str(fp))

    # 输出统计
    print(f'\n{"="*50}')
    print(f'分类分布 ({dir_path.name})')
    print(f'{"="*50}')
    for cat, count in sorted(category_counts.items(), key=lambda x: -x[1]):
        pct = count / total * 100
        print(f'  {cat:<25s} {count:>5d} ({pct:>5.1f}%)')
    print(f'  {"总计":<25s} {total:>5d} (100.0%)')

    if not args.dry_run:
        print(f'\n{"="*50}')
        print(f'修改统计')
        print(f'{"="*50}')
        print(f'  修改文件数: {len(modified_files)}')
        print(f'  跳过(已有分类): {len(skipped_existing)}')

    if uncertain_files:
        print(f'\n{"="*50}')
        print(f'uncertain 文件清单 ({len(uncertain_files)} 个)')
        print(f'{"="*50}')
        for fp, reason in uncertain_files[:50]:
            print(f'  {os.path.basename(fp)} ({reason})')
        if len(uncertain_files) > 50:
            print(f'  ... 还有 {len(uncertain_files)-50} 个')

    # 抽样验证
    if not args.dry_run and total > 0:
        sample_count = min(args.sample, total)
        # 从已修改文件中抽样
        if modified_files:
            sample_paths = random.sample(modified_files, min(sample_count, len(modified_files)))
        else:
            # 如果有跳过但没修改，从所有文件中抽
            sample_paths = random.sample(list(md_files), sample_count)

        print(f'\n{"="*50}')
        print(f'抽样验证 ({len(sample_paths)} 篇)')
        print(f'{"="*50}')
        errors = 0
        for fp_str in sample_paths:
            fp = Path(fp_str)
            with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
            if not has_frontmatter(content):
                print(f'  ✗ 无 frontmatter: {fp.name}')
                errors += 1
                continue
            fm_lines = get_frontmatter_lines(content)
            cat_line = None
            for line in fm_lines:
                m = re.match(r'^category\s*:\s*(.+)$', line.strip())
                if m:
                    cat_line = m.group(1).strip()
                    break
            if not cat_line or cat_line in ('', '""'):
                print(f'  ✗ category 为空: {fp.name}')
                errors += 1
            else:
                print(f'  ✓ {fp.name} → {cat_line}')

        print(f'\n抽样检查完成: {errors}/{len(sample_paths)} 错误')


if __name__ == '__main__':
    main()
