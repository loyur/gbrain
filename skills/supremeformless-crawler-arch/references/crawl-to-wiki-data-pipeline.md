# 爬虫 → Wiki 完整数据管道

> **2026-06-26 更新**：本文件记录的是改造前的**两条独立管道**状态。改造后已通过 `postcrawl_refine.py` 自动桥接 news_data → macraw → Wiki 编译，详见 `references/postcrawl-refine-pipeline-2026-06-26.md`。以下内容保留作为架构理解参考，FAQ 部分已标注哪些回答已过时。

> 本文件记录从外部爬取到 Wiki 页面编译的完整数据流，回答
> "爬虫中午跑了，为什么下午的 Wiki 编译没有新内容"这类问题。

## 总览：两条独立管道

```
┌─────────────────────────────────────────┐
│          爬虫管道 (SupremeFormless)       │
│                                         │
│  crawl-01-midnight (00:00)              │
│  crawl-02-morning   (08:00)              │
│  crawl-03-noon      (11:40)              │
│  crawl-04-post-market (16:00, 工作日)     │
│  crawl-05-evening   (20:04)              │
│  雪球独立窗口       (20:00, 工作日)       │
│  散户情绪-午间      (12:10)              │
│  散户情绪-晚间      (17:00)              │
│  GitHub AI 热点     (15:20)              │
│         ↓                               │
│  SupremeFormless 数据系统                │
│  PostgreSQL news_data 表                 │
│  (原始数据，llm_preprocess 未/已填充)      │
└─────────────────────────────────────────┘

┌─────────────────────────────────────────┐
│       Wiki 管道 (Rainevo/玄武)            │
│                                         │
│  macraw/ - 原始入库素材                    │
│    ├── finance/raw/宏观分析/             │
│    ├── finance/raw/知识星球/             │
│    ├── finance/raw/韭研公社/             │
│    ├── finance/raw/金斧头/               │
│    ├── finance/raw/雪球/                 │
│    ├── finance/raw/散户情绪/             │
│    ├── finance/raw/其他新闻/             │
│    └── reading/raw/                     │
│                                         │
│  macwiki/ - Wiki 知识库                  │
│    ├── finance/raw/  ← 个股、行业 raw     │
│    ├── finance/个股分析/ ← compiled       │
│    ├── finance/每日信息汇总/ ← compiled   │
│    ├── ai/raw/                          │
│    └── ...                              │
│                                         │
│  Wiki 编译窗口 (6次/天 + 1次全路由):      │
│  02:00 / 06:00 / 09:20 / 13:20          │  ← 01:20→02:00, 05:20→06:00
│  17:20 / 21:20 + 22:20 全路由            │
└─────────────────────────────────────────┘

**2026-06-26 前的核心结论**：爬虫和 Wiki 编译是独立管道，数据不会自动从爬虫流入 Wiki，需要桥接任务。

**2026-06-26 后**：已通过 `postcrawl_refine.py`（每个 crawl 轮 +5~20m 触发）+ Wiki 编译触发实现自动桥接。详见 `references/postcrawl-refine-pipeline-2026-06-26.md`。

## 桥接任务（改造前）

连接爬虫管道和 Wiki 管道的原桥接任务（仍然存在，但 refine 管道已承担主要桥接职责）：

| 桥接任务 | 调度 | 职责 |
|---------|------|------|
| 每日信息汇总-08:45（玄武增量-早间） | 每天 08:45 | 从 news_data 读取 → 写入 macwiki/finance/每日信息汇总/ |
| 每日信息汇总-12:25（玄武增量-中午） | 每天 12:25 | 同上 |
| 每日信息汇总-20:30（玄武增量-晚间） | 每天 20:30 | 同上 |

这些任务仍然运行，作为后置汇总（跨来源整合），但不再需要承担"从爬虫到 Wiki 的第一步桥接"职责。

此外，`scripts/daily_news_to_knowledge.py` 是独立的桥接脚本（从 PostgreSQL news_data → macraw/finance/raw/宏观分析/），但**不是定时任务的一部分**。

## 各个 Wiki 编译窗口实际在编译什么

| 窗口 | 扫描范围 | 典型产出 |
|------|---------|---------|
| **02:00** — finance raw | macwiki/finance/raw/ 下个股/行业原始 markdown | 个股分析/行业基本面研究 compiled 页面 |
| **06:00** — finance raw | 同上（增量） | 同上 |
| **09:20** — finance raw | 同上 | 同上 |
| **13:20** — finance raw | 同上 | 同上 |
| **17:20** — finance raw | 同上 | 同上 |
| **21:20** — finance raw | 同上 | 同上 |
| **22:20** — 全路由 | finance + ai + reading 所有 raw | 全域 compiled |

这些窗口扫描的是 **macwiki 下的 raw 文件**，不是 crawler 写的 news_data 表。
**2026-06-26 后**：refine 写入 macraw 后立即触发 Wiki 增量编译（不等定时窗口），02:00/06:00 改为兜底窗口。

## 爬虫数据到 Wiki 的完整链路（改造后）

### 1. 爬虫抓取

所有 crawl-* 脚本通过 `run_all_cron_launcher.sh` 执行，写入 **PostgreSQL `news_data` 表**。

### 2. 预处理

`爬虫-preprocess-batch-兜底` (03:30) 运行 `run_preprocess_batch.sh`，读取 news_data 中未处理的记录，调用 LLM 填充 `llm_preprocess` 字段。
- 午夜轮 crawl 的预处理在 3.5 小时后才进行（03:30）
- 其他轮次的预处理在 crawl 结束后 ~10m 完成（通过 crawl 内置的 cached enricher）

### 3. 自动提炼（新增环节）

`postcrawl_refine.py`（每个 crawl 轮 +5~20m 触发）：

```
00:00  crawl → news_data
03:30  preprocess-batch (填充 llm_preprocess)
03:35  postcrawl_refine → macraw (路由写入) + 触发 Wiki 编译
05:20  ← 实际赶不上，但 05:20→06:00 窗口作为兜底

08:00  crawl → news_data
08:20  postcrawl_refine → macraw + 触发 Wiki 编译
09:20  Wiki 增量编译窗口

11:40  crawl → news_data
12:00  postcrawl_refine → macraw + 触发 Wiki 编译
13:20  Wiki 增量编译窗口
```

### 4. Wiki 编译

Wiki 编译窗口（02:00/06:00/09:20/13:20/17:20/21:20/22:20）扫描 macwiki 下的 raw 文件，编译已有 raw。
refine 触发的编译**不等定时窗口**，直接 subprocess 调用 wiki_compile_router.py。

### 5. 每日信息汇总（保留）

08:45/12:25/20:30 的每日信息汇总任务作为跨来源整合的后置步骤，将多来源数据合并为每日汇总页面。

## 各环节的关系矩阵

| 你想知道... | 答案（改造后） |
|------------|------|
| 为什么 00:00 爬了，02:00 Wiki 编译还 silent？ | 午夜轮 refine 在 03:35 才跑（等 preprocess 填充字段），02:00 兜底窗口没有新 raw 是正常的。05:20→06:00 窗口会看到新 raw。 |
| 爬虫数据最快什么时候进入 Wiki？ | 早晨轮：08:20 refine → 立即触发编译；中午轮：12:00 refine → 立即触发编译。延迟约 20-40 分钟。 |
| macraw 的内容从哪来？ | 现在由 `postcrawl_refine.py` 自动按来源+分类路由写入。 |
| refine 和每日信息汇总的关系？ | refine 负责快速桥接（crawl→macraw），每日信息汇总负责跨来源整合（macwiki 汇总页）。两者互补，不冲突。 |

## 改造后延迟对比

| 爬虫轮 | 改造前→Wiki | 改造后→Wiki | 改善 |
|---|---|---|---|
| 午夜 00:00 | 09:20（9h20m） | 06:00（5h） | -4h |
| 早晨 08:00 | 09:20（1h20m） | ~09:20（~20m refine→即时编译） | 更快 |
| 中午 11:40 | 13:20（1h40m） | ~12:00（~20m refine→即时编译） | -1h+ |
| 收盘 16:00 | 17:20（1h20m） | ~16:20（即时编译） | ~1h |
| 晚间 20:04 | 21:20（1h16m） | ~20:25（即时编译） | ~55m |

## 常见 FAQ

### Q: crawl-01-midnight 的 script 参数 `SF_CRAWLER_PREPROCESS_ENABLED=0` 意味着什么？

A：midnight 爬虫**禁用预处理**——只抓取原始数据存入 news_data，不调用 LLM 做结构化提取。预处理由独立的 `run_preprocess_batch.sh` 在 03:30 批量处理。这是午夜轮 refine 需要等到 03:35 的原因。

### Q: 为什么 macwiki/finance/ 下没有 raw/ 目录？

A：macwiki/finance/ 下的个股 raw 文件存在于 `finance/raw/`（相对于 macwiki），但由于 `.gitignore` 排除了 finance/ 目录，可能是由坚果云同步管理，不需要在 git 中出现。

### Q: daily_news_to_knowledge.py 和每日信息汇总的区别？

A：`daily_news_to_knowledge.py` 是一个独立脚本，从 news_data 写入 `macraw/finance/raw/宏观分析/`，不是定时任务。每日信息汇总（08:45/12:25/20:30）是定时 cron 任务，写入 `macwiki/finance/每日信息汇总/`。两者都被 `postcrawl_refine.py` 的新管道替代了桥接职责，但保留作为兜底。

### Q: 个股 raw 文件是怎么进入 macwiki 的？

A：个股 raw 文件（如 `macwiki/finance/raw/archive/603768.SH-常青股份.md`）由 `stock_merge.py` 或其他个股处理脚本写入，不是爬虫管道的一部分。这些文件通常在手动或自动的个股研究流程中创建。

### Q: refine 和 Wiki 编译触发的关系？

A：refine 写入 macraw 后立即 subprocess 调用 `wiki_compile_router.py --domain finance --tiers parallel --max-jobs 20`。加锁防止并发，失败只记录不阻塞 refine 主流程。原有的定时编译窗口（02:00/06:00/09:20/13:20/17:20/21:20）作为兜底。
