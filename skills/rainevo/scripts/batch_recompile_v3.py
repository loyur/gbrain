#!/usr/bin/env python3
"""Batch recompile stock wiki pages using V3 template.
Usage: python3 batch_recompile_v3.py --stocks STOCK1,STOCK2,... [--max N] [--list /tmp/list.json]

Mode 1: --stocks comma-separated list of stock filenames
Mode 2: --list JSON file with stock entries [{file, name, raw_files, ...}]
"""
import json, os, re, sys, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

MACWIKI = os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析")
MACRAW = os.path.expanduser("~/.hermes/skills/rainevo/memory/macraw/finance/个股分析")
STOCK_RAW = os.path.expanduser("~/.hermes/skills/rainevo/memory/macraw/finance/stock")

V3_TEMPLATE = """严格按以下 Markdown 结构输出，不要代码块包裹：

# {股票名称}（{股票代码}）Wiki
> 最后更新：{日期} | 编译自研报、交流纪要、新闻及行业笔记
---
## 一、这家公司靠什么赚钱？
### 核心业务（当前） + 业务定位
---
## 二、现在赚得怎么样？（{最近报告期}）
### 已确认财务数据 + 业绩解读
---
## 三、未来增长点在哪？确定性如何？
### 🔥 增长点 N / 已确认事件 / 弹性预测 / 确定性评级
---
## 四、有什么风险？严重程度？
### 🔴🟡🟢 风险分级 + 缓释措施
---
## 五、现在值得关注吗？为什么？
### 核心矛盾 + 支持理由 + 警惕点 + 一句话总结
---
## 附录：关键验证点
### 来源锚点 + 冲突与待核实 + 板块归类"""

COMPILE_RULES = """
编译铁律（必须遵守）：
1. 精准摘取：只摘与目标股票直接相关的内容，不整篇 raw 照搬
2. 去冗余：同一数据点只出现一次
3. 预测 vs 事实分离：已确认用 ✅，预测放「弹性预测」表格
4. Frontmatter 精简：只保留 title/type/domain/stock_code/stock_name/compiled_at/tags
5. 体积 ≤ 20KB
6. 禁止跨股票污染：其他股票名/代码的行跳过
7. 禁止交易记录
8. 来源锚点精简：- [Sx] {简述}
9. 空章节不占位
"""

# ---------------------------------------------------------------------------
# AUTO region write helper (mirrors wiki_manager/normalizers.py pattern)
# ---------------------------------------------------------------------------
_AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
_AUTO_END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"


def _write_auto_region(out_path, new_content: str) -> None:
    """Write compiled content preserving non-AUTO sections (frontmatter, manual notes).

    1. File doesn't exist → write wrapped in AUTO markers.
    2. File has AUTO markers → replace only the content between them.
    3. File has no AUTO markers → keep existing content, append AUTO-wrapped new content.
    """
    wrapped = f"{_AUTO_START}\n{new_content.strip()}\n{_AUTO_END}\n"

    if not isinstance(out_path, Path):
        out_path = Path(out_path)

    if not out_path.exists():
        out_path.write_text(wrapped, encoding="utf-8")
        return

    existing = out_path.read_text(encoding="utf-8")

    if _AUTO_START in existing and _AUTO_END in existing:
        start = existing.index(_AUTO_START)
        end = existing.rfind(_AUTO_END) + len(_AUTO_END)
        merged = existing[:start] + wrapped + existing[end:]
        out_path.write_text(merged, encoding="utf-8")
    else:
        # No AUTO markers — preserve existing, append new
        out_path.write_text(existing.rstrip("\n") + "\n\n" + wrapped, encoding="utf-8")


def get_raw_content(stock_name, stock_code):
    """Find and read all raw files for a stock."""
    code_short = stock_code.split('.')[0]  # e.g. "688556" from "688556.SH"
    raws = []
    
    # Check raw/个股分析/ for matching files
    try:
        for f in os.listdir(MACRAW):
            if code_short in f or stock_name in f or stock_code.replace('.', '_') in f:
                fpath = os.path.join(MACRAW, f)
                if os.path.isfile(fpath) and f.endswith('.md'):
                    content = open(fpath, 'r', errors='replace').read()
                    # Skip .from_sources files if main file exists
                    if f.endswith('.from_sources.md'):
                        raws.append(('from_sources', content, len(content)))
                    else:
                        raws.append(('main', content, len(content)))
    except:
        pass
    
    # Check raw/stock/{code}/ dir
    try:
        stock_dir = os.path.join(STOCK_RAW, code_short)
        if os.path.isdir(stock_dir):
            for f in sorted(os.listdir(stock_dir)):
                fpath = os.path.join(stock_dir, f)
                if f.endswith('.md'):
                    content = open(fpath, 'r', errors='replace').read()
                    raws.append(('stock_dir', content, len(content)))
    except:
        pass
    
    # Sort: main files first, then by size descending
    priority = {'main': 0, 'stock_dir': 1, 'from_sources': 2}
    raws.sort(key=lambda x: (priority.get(x[0], 9), -x[2]))
    
    return raws

def build_compile_prompt(stock_name, stock_code, raws):
    """Build LLM prompt for recompilation."""
    raw_sections = []
    for i, (rtype, content, size) in enumerate(raws[:5]):  # Limit to 5 raws
        # Skip if .from_sources AND we have main files
        if rtype == 'from_sources' and any(r[0] == 'main' for r in raws):
            if size < 2000:  # Only include if significant
                continue
        label = f"【Raw {i+1} - {rtype}】({size}B)"
        # Trim very large raws
        trimmed = content[:8000] if size > 8000 else content
        raw_sections.append(f"{label}\n```\n{trimmed}\n```")
    
    today = __import__('datetime').date.today().isoformat()
    
    return f"""你是个股分析 Wiki 编译专家。请根据以下 raw 源和 V3 模板，重新编译 {stock_name}（{stock_code}）的个股分析 Wiki 页面。

目标股价：{stock_name}（{stock_code}）
编译日期：{today}

{COMPILE_RULES}

V3 模板结构：
{V3_TEMPLATE.format(股票名称=stock_name, 股票代码=stock_code, 日期=today, 最近报告期='最新报告期' if raws else '暂无数据')}

Raw 源文件内容：
{'---'.join(raw_sections) if raw_sections else '【无有效 raw 源】此股票暂无有效 raw 数据，输出简洁占位页，标记"等待 raw 源补充"。'}

请严格按照 V3 模板输出完整 Wiki 内容。开始："""

def call_llm(prompt):
    """Call LLM with fallback chain."""
    try:
        from skills.rainevo.wiki_manager.llm_adapter import call_with_fallback
        result, provider = call_with_fallback(prompt)
        return result or ""
    except Exception as e:
        print(f"  LLM call failed: {e}", file=sys.stderr)
        return ""

def recompile_stock(stock_file, stock_name):
    """Recompile a single stock page."""
    target = os.path.join(MACWIKI, stock_file)
    code = stock_file.split('-')[0] if '-' in stock_file else stock_name.split('-')[0]
    
    # Read raw content
    raws = get_raw_content(stock_name, code)
    
    if not raws:
        print(f"  SKIP {stock_name}: no raw files")
        return False
    
    # Build and call LLM
    prompt = build_compile_prompt(stock_name, code, raws)
    result = call_llm(prompt)
    
    if not result or len(result.strip()) < 100:
        print(f"  FAIL {stock_name}: LLM returned empty/short result")
        return False
    
    # Write output — AUTO region replace (never overwrite existing content)
    _write_auto_region(target, result)
    print(f"  ✅ {stock_name}: {len(result)}B written")
    return True

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--stocks', help='Comma-separated stock filenames')
    parser.add_argument('--list', help='JSON file with stock list')
    parser.add_argument('--start', type=int, default=0)
    parser.add_argument('--count', type=int, default=5)
    args = parser.parse_args()
    
    if args.list:
        with open(args.list) as f:
            stocks = json.load(f)
        batch = stocks[args.start:args.start+args.count]
    elif args.stocks:
        batch = [{'file': s, 'name': s.replace('.md','')} for s in args.stocks.split(',')]
    else:
        print("Need --stocks or --list")
        sys.exit(1)
    
    ok = 0
    fail = 0
    for s in batch:
        if recompile_stock(s['file'], s['name']):
            ok += 1
        else:
            fail += 1
    
    print(f"\nBatch complete: {ok} ok, {fail} fail")
