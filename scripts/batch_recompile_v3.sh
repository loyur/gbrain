#!/usr/bin/env bash
# batch_recompile_v3.sh — 批量重编旧格式个股 Wiki 页面（V3 模板）
# 每次运行重编一批，支持断点续跑

set -e
WIKI_DIR="$HOME/.hermes/skills/rainevo/memory/macwiki/finance/个股分析"
RAW_DIR="$HOME/.hermes/skills/rainevo/memory/macraw/finance/raw/个股分析"
STOCK_RAW="$HOME/.hermes/skills/rainevo/memory/macraw/finance/raw/stock"
PROGRESS_FILE="/tmp/stock_recompile_progress.txt"
LIST_FILE="/tmp/stock_recompile_list.json"
REPO="$HOME/.hermes/skills/SupremeFormless"
PYTHON="$REPO/venv/bin/python3"
BATCH_SIZE="${1:-10}"
START="${2:-0}"

# Generate stock list if not exists
if [ ! -f "$LIST_FILE" ]; then
  echo "Generating stock list..."
  "$PYTHON" -c "
import json, os
WIKI = os.path.expanduser('$WIKI_DIR')
MACRAW = os.path.expanduser('$RAW_DIR')
stocks = []
for f in sorted(os.listdir(WIKI)):
    if not f.endswith('.md'): continue
    fpath = os.path.join(WIKI, f)
    size = os.path.getsize(fpath)
    if size >= 3000: continue
    name = f[:-3]
    raws = []
    for rf in os.listdir(MACRAW):
        if name.split('-')[0] in rf or name in rf:
            raws.append(rf)
    total_raw = sum(os.path.getsize(os.path.join(MACRAW, rf)) for rf in raws)
    if total_raw > 1000:
        stocks.append({'file': f, 'name': name, 'compiled_size': size, 'raw_files': raws, 'raw_total': total_raw})
stocks.sort(key=lambda x: -x['raw_total'])
with open('$LIST_FILE', 'w') as f:
    json.dump(stocks, f, ensure_ascii=False, indent=2)
echo 'Stocks with raw data: ' \${#stocks[@]}
  "
fi

TOTAL=$("$PYTHON" -c "import json; print(len(json.load(open('$LIST_FILE'))))")
echo "Total stocks to process: $TOTAL"
echo "Batch size: $BATCH_SIZE, starting from: $START"

END=$((START + BATCH_SIZE))
if [ "$END" -gt "$TOTAL" ]; then END=$TOTAL; fi

echo "Processing stocks $START to $END..."

"$PYTHON" -c "
import json, os, subprocess, sys

WIKI = os.path.expanduser('$WIKI_DIR')
MACRAW = os.path.expanduser('$RAW_DIR')
REPO = os.path.expanduser('$REPO')
PYTHON = os.path.expanduser('$PYTHON')

with open('$LIST_FILE') as f:
    stocks = json.load(f)

batch = stocks[$START:$END]
ok = 0
fail = 0

for s in batch:
    fname = s['file']
    name = s['name']
    code = name.split('-')[0]
    target = os.path.join(WIKI, fname)
    
    # Read all raw content
    raw_content = ''
    for rf in s['raw_files']:
        rpath = os.path.join(MACRAW, rf)
        if os.path.exists(rpath):
            with open(rpath, 'r', errors='replace') as rf_handle:
                raw_content += f'\n--- {rf} ---\n' + rf_handle.read()[:15000]
    
    if not raw_content.strip():
        print(f'SKIP {name}: no raw content')
        continue
    
    # Build prompt
    today = __import__('datetime').date.today().isoformat()
    
    prompt = f'''你是个股分析Wiki编译专家。根据以下raw源和V3模板，重新编译{name}的个股分析Wiki页面。

## V3模板结构
# {{名称}}（{{代码}}）Wiki
> 最后更新：{today} | 编译自研报、交流纪要、新闻及行业笔记
---
## 一、这家公司靠什么赚钱？
核心业务（表格）+ 业务定位
---
## 二、现在赚得怎么样？
已确认财务数据（表格）+ 业绩解读
---
## 三、未来增长点在哪？确定性如何？
🔥增长点 / 已确认事件 / 弹性预测 / 确定性（极高/高/中高/中/中低/低）
---
## 四、有什么风险？严重程度？
🔴🟡🟢风险分级 + 缓释措施
---
## 五、现在值得关注吗？为什么？
核心矛盾 + 支持理由 + 警惕点 + 一句话总结
---
## 附录：关键验证点
### 来源锚点 + 冲突与待核实 + 板块归类

## 编译铁律
1. 精准摘取：只摘与目标股票直接相关的内容
2. 去冗余：同一数据点只出现一次
3. 预测vs事实分离：已确认用✅前缀
4. Frontmatter精简：title/type/domain/stock_code/stock_name/compiled_at/tags
5. 体积≤20KB
6. 禁止跨股票污染
7. 禁止交易记录入Wiki
8. 来源锚点精简：- [Sx] {{简述}}
9. 空章节不占位
10. 不要输出代码块包裹

## Raw源内容
{raw_content[:30000]}

请严格按照V3模板输出：'''
    
    # Call LLM via glm-4.7 chain
    result = subprocess.run(
        [PYTHON, '-m', 'wiki_manager.llm_adapter', '--prompt', prompt],
        capture_output=True, text=True, timeout=120,
        cwd=REPO
    )
    
    if result.returncode != 0 or not result.stdout.strip():
        print(f'FAIL {name}: LLM empty')
        fail += 1
        continue
    
    output = result.stdout.strip()
    
    # Write compiled page
    with open(target, 'w') as fw:
        fw.write(output)
    
    size = os.path.getsize(target)
    print(f'OK {name}: {size}B')
    ok += 1

# Save progress
with open('$PROGRESS_FILE', 'w') as pf:
    pf.write(f'Batch START={$START} END={$END}: {ok} ok, {fail} fail, {ok+fail} total\n')

print(f'\\nBatch result: {ok} ok, {fail} fail')
"
