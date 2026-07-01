#!/usr/bin/env python3
"""
generate_priority_list.py — 生成 macwiki P3 人工填充优先级清单
"""

import os
import re

BASE = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析")

# 持仓股（主公的持仓）
POSITION_STOCKS = [
    ("300723.SZ", "一品红"),
    ("605090.SH", "九丰能源"),
    ("300840.SZ", "酷特智能"),
    ("300264.SZ", "佳创视讯"),  # 可能存在代码变化
    ("688556.SH", "高测股份"),
]

# 高频关注股（从文件名推断）
def list_remaining_gap_files():
    """列出还包含 [!gap] 的文件（需要人工填充）"""
    remaining = []
    for fname in os.listdir(BASE):
        if not fname.endswith('.md'):
            continue
        fpath = os.path.join(BASE, fname)
        try:
            with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            gap_count = content.count('[!gap]')
            if gap_count > 0:
                remaining.append((gap_count, fname, fpath))
        except Exception:
            pass
    return sorted(remaining, key=lambda x: -x[0])

def main():
    remaining = list_remaining_gap_files()
    
    print("=" * 70)
    print("  macwiki P3 方案 C — 人工填充优先级清单")
    print("=" * 70)
    
    print("\n## 第一批：持仓股")
    print()
    for code, name in POSITION_STOCKS:
        found = False
        for count, fname, fpath in remaining:
            if code in fname and name in fname:
                found = True
                print(f"  {fname}: {count} 个 [!gap] 待填充")
                break
        if not found:
            print(f"  {code} {name}: 无 [!gap] 或文件不存在")
    
    print("\n## 第二批：剩余高 gap 文件（前20）")
    print()
    for i, (count, fname, fpath) in enumerate(remaining[:20]):
        code_match = re.match(r'(\d+\.\w+)', fname)
        label = fname
        if code_match:
            code = code_match.group(1)
        print(f"  {i+1}. {fname}: {count} 个 gap")
    
    print("\n## 总览")
    print(f"\n  待处理文件数: {len(remaining)}")
    print(f"  待处理 gap 数: {sum(c for c,_,_ in remaining)}")

if __name__ == '__main__':
    main()
