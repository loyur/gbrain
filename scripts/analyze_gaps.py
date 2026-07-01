#!/usr/bin/env python3
"""
macwiki/finance/ [!gap] 模式分析脚本
输出统计：纯模板占位 vs 有具体提示
"""

import os
import re

BASE = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki/finance")

# 纯模板/无信息 gap 关键字 — 这些是纯占位，可以批量替换
TEMPLATE_KEYWORDS = [
    "素材不足", "缺少", "待补充", "未提供", "无财务", "公开财报",
    "暂缺", "无法评估", "无法判断", "无法形成", "缺少相关",
    "建议补充", "无数据", "素材不足", "无法编译", "无法给出",
    "无法进行", "无法提供", "无法确认", "无法分析", "无法定位",
    "无该", "暂无", "未在", "未包含", "素材完全缺失", "素材极度匮乏",
    "未收录", "未披露", "仅提供", "仅提及", "仅包含",
    "未明确", "未展开",
]

# 这些是模板  > [!gap] 后面直接跟提示且有实质性内容的，要保留
SPECIFIC_PATTERNS = [
    r"暗场设备具体出货量",       # 给出具体方向
    r"广发证券目标价14300",       # 具体数据需核实
    r"部分研报对2026年净利润预测差异较大",
    r"M10量产时间表",
    r"文中提及",
    r"净利润预测差异显著",
    r"蓝特光学在苹果折叠屏",
    r"远期市场空间测算",
    r"Q4单季利润环比波动",
    r"此处缺少XX证据",           # 待补充但指明了方向（XX）
    r"此处缺少.*证据",
    r"苏州晶禧具体客户",
    r"传感器毛利率",
    r"AI一体机",
    r"金融核心交易库",
    r"DM9.*落地时间表",
    r"国资增持.*持股比例",
    r"胜科纳米.*关系未明示",
    r"国联民生自身为控股型投资平台",
    r"北极光芯与伟测股份关系",   # 如果存在
]

def is_template_gap(line):
    """判断是否为纯模板占位 gap"""
    # 去掉 [!gap] 标记
    after_gap = re.split(r'\[!gap\]', line, maxsplit=1)
    if len(after_gap) < 2:
        return True
    content = after_gap[1].strip()
    
    # 空的或只有标点
    if not content or content in (">", "-", "", "|", "**", "*"):
        return True
    
    # 检查是否匹配特定模式（有具体信息）
    for pat in SPECIFIC_PATTERNS:
        if re.search(pat, content, re.IGNORECASE):
            return False
    
    # 检查是否包含模板关键词
    for kw in TEMPLATE_KEYWORDS:
        if kw in content:
            return True
    
    # "数据来源：", "来源：" 后面空
    if re.match(r'^(数据)?来源：\s*$', content):
        return True
    
    # 纯 "建议等待" 类
    if re.match(r'^建议等待', content):
        return True
    
    # 纯占位
    if content in ("数据待补充", "待补充", "素材不足", "暂缺", "无"):
        return True
    
    return False

def classify_gaps():
    """遍历所有文件，分类统计 gap"""
    template_count = 0
    specific_count = 0
    template_files = set()
    specific_files = set()
    
    template_examples = set()
    specific_examples = set()
    
    for root, dirs, files in os.walk(BASE):
        for fname in files:
            if not fname.endswith('.md'):
                continue
            fpath = os.path.join(root, fname)
            relpath = os.path.relpath(fpath, BASE)
            try:
                with open(fpath, 'r', encoding='utf-8', errors='replace') as fh:
                    for line in fh:
                        if '[!gap]' in line:
                            if is_template_gap(line):
                                template_count += 1
                                template_files.add(relpath)
                                if len(template_examples) < 30:
                                    template_examples.add(line.strip()[:100])
                            else:
                                specific_count += 1
                                specific_files.add(relpath)
                                if len(specific_examples) < 30:
                                    specific_examples.add(line.strip()[:120])
            except Exception as e:
                print(f"  ERROR reading {fpath}: {e}")
    
    print("=" * 60)
    print("  macwiki/finance/ [!gap] 模式分类统计")
    print("=" * 60)
    print(f"\n  纯模板占位 gap: {template_count} 个 (可批量替换)")
    print(f"  有具体提示 gap: {specific_count} 个 (需保留)")
    print(f"  涉及纯模板文件: {len(template_files)} 个")
    print(f"  涉及具体提示文件: {len(specific_files)} 个")
    print(f"\n--- 纯模板示例 (前30) ---")
    for ex in sorted(template_examples):
        print(f"  • {ex}")
    print(f"\n--- 有具体提示示例 (前30) ---")
    for ex in sorted(specific_examples):
        print(f"  • {ex}")

if __name__ == '__main__':
    classify_gaps()
