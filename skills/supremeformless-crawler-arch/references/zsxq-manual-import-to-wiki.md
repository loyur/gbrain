# zsxq 历史搜索 → macraw → macwiki 手动入库工作流

> 当某只个股不在爬虫覆盖范围（持仓/备选/观察池外），但知识星球有历史帖子时，
> 常规增量爬虫不会回溯抓取，需手动走本流程。

## 触发条件

- 主公问"为什么没有XX的个股Wiki" 或 "XX有没有信息"
- 查 `news_data` 表无相关记录（或只有日程类低质量数据）
- 但 `zsxq-cli topic +search` 在对应星球能搜到结果

## 工作流

### 第一步：搜索摸清数据

```bash
# 金斧头星球
zsxq-cli topic +search --group-id 28851184124151 --query "一品红" --json > /tmp/zsxq.json

# 基业长青星球
zsxq-cli topic +search --group-id 15285211418852 --query "一品红" --json > /tmp/zsxq.json
```

**⚠️ 陷阱：JSON 末尾有版本提示**
`zsxq-cli` 输出结束后会打印 `A new version of zsxq-cli is available...`，导致标准 `json.load()` 失败。

**解法：** 正则剥离尾部非 JSON 文本
```python
import re, json
with open('/tmp/zsxq.json') as f:
    raw = f.read()
match = re.match(r'^(\{.*\})\s*', raw, re.DOTALL)
data = json.loads(match.group(1)) if match else {}
```

### 第二步：筛选核心帖子

不是所有搜索结果都有价值。重点筛选：
- **研报分析类**（天风医药杨松团队等）— 最高质量
- **重大事件类**（并购/收购/公告）— 事实性高
- **题材催化类**（AI制药等）— 有情绪价值
- **日程类**（交流会邀请）— 低价值，仅作时间线条目

用 `zsxq-cli topic +detail --topic-id <id> --json` 获取完整内容。

### 第三步：写入 macraw

两个写入路径，按需选择：

#### 路径 A：按 stock 格式（推荐，编译后直接变个股Wiki）

已有 3522 个文件的格式 `{代码}.{交易所}-{名称}.md`：

```markdown
---
title: 一品红 (300723.SZ)
tags: [个股分析, zsxq, manual]
created: 2026-06-26T11:30:00
source: zsxq_manual_import
sectors: [医药生物, 化学制药]
---

# 一品红 (300723.SZ)

## 基本信息
- 代码: 300723.SZ
...

## 时间线
2025-07-21 | [研报] 天风医药杨松团队—AR882全球已入组上千人...
...

## 知识星球内容
### 1. {帖子标题}
> 来源：金斧头知识星球

{完整分析内容}
---

### 2. {下一个帖子}
...
```

写入路径：
```
skills/rainevo/memory/macraw/finance/raw/个股分析/300723.SZ-一品红.md
```

#### 路径 B：按 postcrawl_refine 格式（走自动化管道）

```markdown
---
title: "20250721-zsxq-jinfutou-..."
type: "raw"
domain: "finance"
source: "zsxq_jinfutou"
category: "个股分析"
...
---

## {date} {source}·{category}
### 1. {title}
- **来源**: ...
...
```

路径 A 更好，因为 wiki_compile_router 的 stock merge 逻辑会合并同代码的所有 raw 源，生成规范的个股Wiki。

### 第四步：触发 wiki 编译

```bash
cd /Users/loyuruan/.hermes

# --since 按 mtime 过滤，只编译刚修改/新增的文件（避免全量586组超时）
# 同时包含 parallel 和 high 通道（high 通道走玄武 DeepSeek，对大文件必需）
python3 scripts/wiki_compile_router.py \
  --domains finance \
  --tiers parallel,high \
  --max-parallel 20 \
  --max-high 5 \
  --since "2026-06-26T11:00:00"
```

**关键参数：**
- `--since`：只处理 `mtime > 该时间` 的 raw 文件。刚创建的 macraw 文件用此参数可精确命中。
- `--tiers parallel,high`：必须同时包含 high 通道，否则评分 > 50 的 job 只生成 plan 不执行。
- `--max-high 5`：限制 high 通道并发数。

### 第五步：验证

```bash
# 确认编译成功
ls -la skills/rainevo/memory/macwiki/finance/个股分析/300723.SZ-一品红.md

# 或用 Rainevo 查询
gbrain query "300723 一品红"
```

## 常见陷阱

| 陷阱 | 现象 | 处理 |
|------|------|------|
| JSON 尾部版本提示 | `json.load()` 抛 `JSONDecodeError: Extra data` | 用正则剥离非 JSON 尾部文本 |
| `--since` 不设 | wiki_compile_router 扫描5349个文件后超时 | 加 `--since` 缩小范围 |
| 只传 `--tiers parallel` | high 通道 job 只生成 plan 不执行 | 加 `,high` |
| macraw 路径错 | postcrawl_refine 用 `.hermes/skills/rainevo/memory/macraw/` | 确认 `WORKSPACE_ROOT` 路径，不是 `~/skills/...` |
| 忘记写 stock_codes 到 frontmatter | wiki_compile_router 无法识别为 stock merge 目标 | 确保 sectors 或 tags 标注板块 |
| 帖子内容含 HTML 标签 | zsxq 的 `<e type="hashtag">` 等标签污染显示 | `clean_html_tags()` 函数处理 |

## 参考

- [postcrawl-refine-pipeline-2026-06-26.md](postcrawl-refine-pipeline-2026-06-26.md) — 自动化管道细节
- [zsxq-topic-search 参考](../../../local-imports/zsxq-topic/references/zsxq-topic-search.md) — zsxq CLI 搜索用法
- 已有 macraw stock 文件示例：`skills/rainevo/memory/macraw/finance/raw/个股分析/000001.SZ-平安银行.md`
