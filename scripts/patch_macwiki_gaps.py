#!/usr/bin/env python3
"""
patch_macwiki_gaps.py — macwiki P3 [!gap] 填充方案 A+C

策略A：批量替换
对纯模板性/注释性 gap（如 "素材不足，缺少业务构成..."）统一替换为：
  > [!data_missing] 当前素材中未收录该章节数据，待补充。

对有具体提示的 gap（如 "暗场设备具体出货量..."）保留原样。

使用方式：
  python3 patch_macwiki_gaps.py          # 执行替换
  python3 patch_macwiki_gaps.py --dry-run  # 预览（不修改文件）
  python3 patch_macwiki_gaps.py --log-only  # 只输出分析不修改
"""

import os
import re
import sys

BASE = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki/finance")
REPLACEMENT = "> [!data_missing] 当前素材中未收录该章节数据，待补充。"

# === 有具体提示的特征检测 ===

# 这些 gap 有实质性内容，需要保留
SPECIFIC_PATTERNS = [
    # A. 具体提及特定公司/产品/数据
    r"暗场设备具体出货量",
    r"广发证券目标价14300",
    r"部分研报对2026年净利润预测差异较大",
    r"M10量产时间表",
    r"文中提及",
    r"净利润预测差异显著",
    r"蓝特光学在苹果折叠屏",
    r"远期市场空间测算",
    r"Q4单季利润环比波动",
    r"苏州晶禧具体客户",
    r"传感器毛利率",
    r"AI一体机",
    r"金融核心交易库",
    r"DM9.*落地时间表",
    r"国资增持.*持股比例",
    r"胜科纳米.*关系未明示",
    r"国联民生自身为控股型投资平台",
    r"北极光芯与伟测股份关系",
    r"旺能环境.*2025年报及2026一季报",
    r"芯能科技独立财务数据缺失",
    
    # B. 指明具体缺失方向 — "此处缺少XXX证据/数据" 且 XXX 是具体内容
    r"此处缺少.*(公司|业务|营收|财务|主营|风险|项目|客户|订单|产能|产品|产能|合同).*(证据|数据)",
    r"此处缺少(XX|具体).*证据",  # 含 XX 说明有预期方向
    
    # C. 指明数据来源具体建议
    r"建议从 Wind/同花顺",
    r"建议从.*拉取",
    r"建议补充.*(年报|季报|公告|年报/季报|财报).*(数据|原文|关键指标)",
    r"建议补充.*(应收账款|有息负债|经营性现金流)",
    
    # D. 指明具体风险方向
    r"以下为基于(业务属性|业务边界|研报措辞|逻辑推导|行业背景|行业属性).*(合理推断|常规推演|推断|推断认为|提示)",
    r"以下为基于.*共性的合理推断",
    
    # E. 有具体量化描述
    r"流通盘迷你袖珍，筹码集中",
    r"仅提供老铺黄金对比参考",
    r"仅有研报预测数据",
    r"仅为相关板块的宏观背景参考",
    r"以下为基于.*的常规推演",
    
    # F. 非典型结构 — 有实际指向
    r"^✅",
    
    # G. 指明具体缺失的财务指标维度
    r"缺少(净利润预测|可比公司|历史关店率|门店数量|品类结构|线上占比)",
    r"缺少(在手订单|长协比例|出货量).*量化证据",
    r"缺乏.*(订单量|产能规划|合作车企)",
    
    # H. 明确指出具体缺失信息
    r"素材仅提及",
    r"仅描述趋势变化",
    r"仅为.*宏观",
    r"仅为.*板块",
    r"仅为.*行业",
    r"仅从.*归类",
    r"仅涉及.*宏观",
    r"仅与.*板块",
    r"仅引用.*预测",
    r"以下为板块共性推断",
    
    # I. 其他具体提示
    r"国联民生自身为控股型",
    r"建议等待公司明确转型",
]

def is_template_gap(line):
    """判断是否为纯模板占位 gap"""
    # 提取 [!gap] 后的内容
    m = re.split(r'\[!gap\]', line, maxsplit=1)
    if len(m) < 2:
        return True
    content = m[1].strip()
    
    # 空内容
    if not content or content in (">", "-", "", "|", "**", "*", "❓", "✅", "⚠️"):
        return True
    
    # 检查是否匹配具体模式（有具体信息，需保留）
    for pat in SPECIFIC_PATTERNS:
        if re.search(pat, content, re.IGNORECASE):
            return False
    
    # 包含模板关键词 — 标记为模板占位
    template_kw = [
        "素材不足", "缺少", "待补充", "未提供", "无财务", "公开财报",
        "暂缺", "无法评估", "无法判断", "无法形成", "缺少相关",
        "建议补充", "无数据", "无法编译", "无法给出",
        "无法进行", "无法提供", "无法确认", "无法分析", "无法定位",
        "无该", "暂无", "未在", "未包含", "素材完全缺失", "素材极度匮乏",
        "未收录", "未披露", "未提及", "未展开",
        "无法完成", "无法获取",
        "无可直接引用的财报数据", "无可直接引用的财务数据",
        "当前无可用的最新", "当前素材无明确",
        "无历史已确认", "无经营",
    ]
    
    for kw in template_kw:
        if kw in content or kw in line:
            return True
    
    # 纯 "数据来源：" 或 "来源：" 后面无内容
    if re.match(r'^(数据)?来源：\s*$', content) or re.match(r'^(数据)?来源：\s*$', m[1]):
        return True
    
    # 纯占位标记
    if content in ("数据待补充", "待补充", "素材不足", "暂缺", "无"):
        return True
    
    # "数据待补充" 类
    if re.search(r'(数据待补充|待补充|暂缺|无)$', content):
        return True
    
    return False


def main():
    dry_run = '--dry-run' in sys.argv
    log_only = '--log-only' in sys.argv
    
    total_files = 0
    total_templates = 0
    total_specific = 0
    modified_files = []
    unchanged_files = []
    
    for root, dirs, files in os.walk(BASE):
        for fname in files:
            if not fname.endswith('.md'):
                continue
            fpath = os.path.join(root, fname)
            relpath = os.path.relpath(fpath, BASE)
            total_files += 1
            
            try:
                with open(fpath, 'r', encoding='utf-8', errors='replace') as fh:
                    lines = fh.readlines()
            except Exception as e:
                print(f"  ERROR reading {fpath}: {e}")
                continue
            
            new_lines = []
            changes = 0
            template_count = 0
            specific_count = 0
            
            for line in lines:
                if '[!gap]' in line:
                    if is_template_gap(line):
                        template_count += 1
                        # 替换整行中的 [!gap]... 部分为 REPLACEMENT
                        # 保留行首前缀（> 或 - 或 | 等）
                        prefix = ""
                        m = re.match(r'^(\s*(?:> )?(?:\*\*)?(?:- )?(?:\| )?)', line)
                        if m:
                            prefix = m.group(1)
                        new_line = prefix + REPLACEMENT + "\n"
                        new_lines.append(new_line)
                        changes += 1
                        if dry_run:
                            old_short = line.strip()[:80]
                            print(f"  [{relpath}] REPLACE: {old_short}...")
                    else:
                        specific_count += 1
                        new_lines.append(line)
                else:
                    new_lines.append(line)
            
            total_templates += template_count
            total_specific += specific_count
            
            if changes > 0:
                modified_files.append((relpath, changes, template_count, specific_count))
                if not dry_run and not log_only:
                    with open(fpath, 'w', encoding='utf-8') as fh:
                        fh.writelines(new_lines)
                    print(f"  ✓ {relpath}: {changes} replacements ({template_count} template, {specific_count} specific)")
            else:
                if changes == 0 and template_count == 0 and specific_count == 0:
                    pass  # 无 gap 的文件不输出
                else:
                    # 有 gap 但全是具体的，未修改
                    unchanged_files.append((relpath, template_count, specific_count))
    
    # Summary
    print("\n" + "=" * 60)
    print("  macwiki P3 [!gap] 填充方案 A+C — 执行报告")
    print("=" * 60)
    print(f"\n  扫描文件总数: {total_files}")
    print(f"  修改文件数: {len(modified_files)}")
    print(f"  未修改但有 gap 文件: {len(unchanged_files)}")
    print(f"\n  纯模板 gap 替换: {total_templates}")
    print(f"  有具体提示 gap 保留: {total_specific}")
    
    print(f"\n--- 已修改文件列表 ---")
    for f, n, t, s in sorted(modified_files):
        print(f"  {f}: {n} 替换 (模板{t}, 具体{s})")
    
    print(f"\n--- 未修改但含具体 gap 的文件 ---")
    for f, t, s in sorted(unchanged_files):
        print(f"  {f}: 模板{t}, 具体{s}")
    
    if dry_run:
        print(f"\n  [DRY RUN] 以上为预览 — 未实际修改任何文件。")


if __name__ == '__main__':
    main()
