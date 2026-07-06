---
title: "FINANCE 知识库索引"
type: "index"
domain: "finance"
sources: []
provenance: {workflow: wiki_manager}
created: "2026-07-06"
updated: "2026-07-06"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
---
# FINANCE 知识库索引

> ⚠️ **目录冻结**：以下 raw/compiled 目录为权威基准，未经主公授权不得新增/删除/改名。

## 编译板块（compiled）

| 板块 | 篇数 | 说明 |
|------|------|------|
| [[AI算力/|AI算力]] | 143 | 算力/光模块/服务器等 |
| [[个股分析/|个股分析]] | 2879 | 个股深度研报/分析 |
| [[交易规则/|交易规则]] | 15 | SupremeFormless 交易规则 |
| [[周期行业/|周期行业]] | 70 | 化工/有色/航运等 |
| [[宏观研究/|宏观研究]] | 11 | 宏观经济/利率汇率 |
| [[政策/|政策]] | 51 | 政策解读/监管动态 |
| [[散户情绪/|散户情绪]] | 7 | 散户情绪/群聊围观 |
| [[新能源/|新能源]] | 64 | 储能/锂电/光伏等 |
| [[方法论/|方法论]] | 8 | 投资方法论/交易体系 |
| [[每日信息汇总/|每日信息汇总]] | 14 | 每日市场/行业/政策综合信息 |
| [[每日简报/|每日简报]] | 9 | 盘前/盘后简报 |
| [[消费医药/|消费医药]] | 104 | 消费/医药/医美 |
| [[金融地产/|金融地产]] | 33 | 银行/保险/地产 |
| [[高端制造/|高端制造]] | 45 | 军工/半导体/机器人等 |

> 共 14 个板块，3496 篇（截至 2026-07-06）。

---

## 原始素材目录（raw）

> 🔴 **入库铁律（2026-07-06 v1.11.0 确立）**：
> - 新内容**只写入 Active 目录**
> - **禁止写入 Frozen 目录**（旧目录文件保留不动，新旧划断）
> - domain=finance 只走 `daily-info/` + `concept-stock/` 两个 Active 目录
> - domain=ai 走 `macraw/ai/`，domain=reading 走 `macraw/reading/`

### Active 目录（finance）

| 目录 | 用途 | 编译方向 | 入库规则 |
|------|------|---------|---------|
| `macraw/finance/daily-info/` | 当日综合信息流（市场日报/TMT日报/弹幕组/宏观政策快讯/散户情绪/群聊汇总） | → `finance/每日信息汇总/{date}` | 文件名格式：`{前缀}-{标识}-{date}.md` |
| `macraw/finance/concept-stock/` | 聚焦特定概念/板块/个股的深度材料（行业产业链/个股研报/调研纪要） | → `finance/{板块}/{概念}.md` 或 `finance/个股分析/{code}-{name}.md`（经 Step 3.5 检测门） | 文件名格式：`{前缀}-{标识}-{date}.md` |

### Active 目录（非 finance）

| 目录 | 用途 | 编译方向 |
|------|------|---------|
| `macraw/ai/` | AI/技术/方法论文章（非财经类） | → `ai/{板块}/` |
| `macraw/reading/` | 读书笔记 | → `reading/{板块}/` |

### Frozen 目录（finance — 21 个旧目录，划断日期 2026-07-06）

> 🧊 **划断规则**：这些目录不再新增任何文件。已有文件保留不动，由编译管线 cron 兜底编译（按 `wiki_classification.yaml` 路由）。

| # | 目录 | 文件数 | 旧用途 |
|---|------|--------|--------|
| 1 | `macraw/finance/zsxq/` | 16,445 | 知识星球 |
| 2 | `macraw/finance/other-news/` | 10,923 | 其他新闻 |
| 3 | `macraw/finance/stock-analysis/` | 3,767 | 个股分析 |
| 4 | `macraw/finance/raw/` | 2,458 | 旧 raw（嵌套 raw，已废弃） |
| 5 | `macraw/finance/macro-analysis/` | 1,839 | 宏观分析 |
| 6 | `macraw/finance/stock/` | 667 | 个股 |
| 7 | `macraw/finance/daily-digest/` | 464 | 市场日报/TMT日报/弹幕组 |
| 8 | `macraw/finance/market-hotspots/` | 348 | 市场热点/行业新闻 |
| 9 | `macraw/finance/xueqiu/` | 174 | 雪球 |
| 10 | `macraw/finance/trading-rules/` | 57 | 交易规则 |
| 11 | `macraw/finance/policy/` | 51 | 政策解读 |
| 12 | `macraw/finance/ai-computing/` | 19 | AI算力/技术 |
| 13 | `macraw/finance/retail-sentiment/` | 18 | 散户情绪/群聊 |
| 14 | `macraw/finance/methodology/` | 12 | 方法论 |
| 15 | `macraw/finance/new-energy/` | 7 | 新能源 |
| 16 | `macraw/finance/cyclical-industries/` | 4 | 周期行业 |
| 17 | `macraw/finance/consumer-healthcare/` | 4 | 消费医药 |
| 18 | `macraw/finance/macro-research/` | 3 | 宏观研究 |
| 19 | `macraw/finance/group-chat-logs/` | 2 | 群聊日志 |
| 20 | `macraw/finance/semiconductor/` | 1 | 半导体 |
| 21 | `macraw/finance/research-notes/` | 1 | 研报/调研纪要 |

> 共 37,271 文件。划断日期：2026-07-06。

### 删除候选（低文件数目录）

> 以下目录文件极少，可考虑归档/删除，但需主公授权：

| 目录 | 文件数 | 建议 |
|------|--------|------|
| `group-chat-logs/` | 2 | 归档删除（2 文件可合并到 daily-info 的群聊类目） |
| `semiconductor/` | 1 | 归档删除（内容已覆盖于 ai-computing） |
| `research-notes/` | 1 | 归档删除（内容已覆盖于 macro-analysis） |
| `raw/` | 2,458 | 暂不处理（文件量大，但命名混乱且嵌套层级错误，等主公决策） |

### macraw 完整目录树（全局视图）

```
macraw/
├── finance/                          ← domain=finance
│   ├── daily-info/                    ← 🔵 Active (0 文件)
│   ├── concept-stock/                ← 🔵 Active (0 文件)
│   ├── daily-digest/                  ← 🧊 Frozen (464 文件)
│   ├── zsxq/                          ← 🧊 Frozen (16,445 文件)
│   ├── other-news/                    ← 🧊 Frozen (10,923 文件)
│   ├── stock-analysis/                ← 🧊 Frozen (3,767 文件)
│   ├── raw/                           ← 🧊 Frozen (2,458 文件)
│   ├── macro-analysis/                ← 🧊 Frozen (1,839 文件)
│   ├── stock/                         ← 🧊 Frozen (667 文件)
│   ├── market-hotspots/                ← 🧊 Frozen (348 文件)
│   ├── xueqiu/                        ← 🧊 Frozen (174 文件)
│   ├── trading-rules/                 ← 🧊 Frozen (57 文件)
│   ├── policy/                        ← 🧊 Frozen (51 文件)
│   ├── ai-computing/                  ← 🧊 Frozen (19 文件)
│   ├── retail-sentiment/              ← 🧊 Frozen (18 文件)
│   ├── methodology/                   ← 🧊 Frozen (12 文件)
│   ├── new-energy/                    ← 🧊 Frozen (7 文件)
│   ├── cyclical-industries/           ← 🧊 Frozen (4 文件)
│   ├── consumer-healthcare/           ← 🧊 Frozen (4 文件)
│   ├── macro-research/                ← 🧊 Frozen (3 文件)
│   ├── group-chat-logs/              ← 🧊 Frozen (2 文件) ⚠️ 删除候选
│   ├── semiconductor/                  ← 🧊 Frozen (1 文件)  ⚠️ 删除候选
│   └── research-notes/                 ← 🧊 Frozen (1 文件)  ⚠️ 删除候选
├── ai/                                ← 🔵 Active (655 文件)
└── reading/                           ← 🔵 Active (50 文件)
```
