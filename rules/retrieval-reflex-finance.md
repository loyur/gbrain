# 会话检索反射 — Finance 读取端

## 触发条件

当用户问题涉及以下任意一项时，必须先查知识库再回答：
1. A 股代码（如 `000831.SZ`、`688347.SH`、`300724.SZ`）
2. Finance 类别（`AI算力`、`液冷`、`光模块`、`稀土`、`机器人`、`周期`、`新能源`）
3. 持仓/自选相关（已持有的股票、关注的赛道）
4. 明确查询：「看看」「最近」「有什么」「怎么看」「知识库里」
5. 个股名称（如「中国稀土」「华虹公司」）

## 查询协议（三步）

### 步骤 1：FS Manifest 精确命中

```bash
python3 scripts/rainevo_reading/finance_manifest.py --json 2>/dev/null | \
  python3 -c "
import sys, json
data = json.load(sys.stdin)
entries = data.get('entries', data if isinstance(data, list) else [])
query = sys.argv[1].lower() if len(sys.argv) > 1 else ''
matches = [e for e in entries 
  if (e.get('stock_code') and query in e['stock_code'].lower())
  or (e.get('title') and query in e['title'].lower())
  or (e.get('tags') and any(query in t.lower() for t in e['tags']))
  or (e.get('category') and query in e['category'].lower())]
for e in sorted(matches, key=lambda x: x.get('updated',''), reverse=True)[:5]:
  print(f\"  [{e.get('category','?')}] {e.get('title','?')[:50]} (upd:{e.get('updated','?')}) -> {e.get('path','?')}\")
" "$QUERY"
```

### 步骤 2：gbrain 补召回

如果 FS manifest 结果不足 3 条，用 gbrain 补检索：
```bash
gbrain search "$QUERY" 2>/dev/null | head -10
gbrain get "<slug>" 2>/dev/null
```

### 步骤 3：注入片段到回答

- 只注入 top 3-5 个片段，每个 ≤500 字
- 在回答中标注引用：`[来源: finance/compiled/个股分析/000831.SZ-中国稀土.md, updated 2026-06-18]`
- 引用路径使用相对路径（相对 MacClaw 根）
- 注明置信度（confidence 字段）和时效（updated 日期）

## 三不原则

1. **不全文预加载** — 不把最近 N 天全文塞进上下文
2. **不自己写代码** — 只调用现有脚本，不做修改
3. **不重复调用** — 同一查询在当前会话中缓存结果，不重复跑脚本

## 工具路径

- Manifest 脚本：`scripts/rainevo_reading/finance_manifest.py`
- 每日简报脚本：`scripts/rainevo_reading/finance_daily_brief.sh`
- 专题报告脚本：`scripts/rainevo_reading/finance_topic_report.py`
- gbrain CLI：`~/.hermes/skills/rainevo/scripts/gbrain_exec.sh`
- 状态目录：`state/rainevo_reading/`
