# postcrawl_refine.py 管道 — 实现细节（2026-06-26 落地）

> 本文件记录 2026-06-26 会话中从方案设计到落地的完整实现细节。

## 背景

crawl-XX → news_data（PostgreSQL）→ **缺桥接到 macraw/Wiki**。
此前唯一桥接是每日信息汇总（08:45/12:25/20:30），午夜轮数据延迟 9h20m 才能进 Wiki。

## 决策记录（主公确认）

1. **午夜轮 refine** 等 preprocess-batch（03:30）完成后 03:35 跑
2. **写入 macraw 后立即触发 Wiki 编译**，同步调整编译窗口时间（01:20→02:00, 05:20→06:00）
3. **LLM 首选 SupremeFormless `call_llm()`**，fallback `deepseek/deepseek-v4-flash`

## 新建文件清单

| 文件 | 行数 | 说明 |
|---|---|---|
| `scripts/postcrawl_refine.py` | 574 | 核心提炼脚本 |
| `scripts/cron/no_agent/postcrawl-refine-crawl-01.sh` | ~30 | 午夜轮包装（03:35） |
| `scripts/cron/no_agent/postcrawl-refine-crawl-02.sh` | ~30 | 早晨轮包装（08:20） |
| `scripts/cron/no_agent/postcrawl-refine-crawl-03.sh` | ~30 | 中午轮包装（12:00） |
| `scripts/cron/no_agent/postcrawl-refine-crawl-04.sh` | ~30 | 收盘轮包装（16:20） |
| `scripts/cron/no_agent/postcrawl-refine-crawl-05.sh` | ~30 | 晚间轮包装（20:25） |
| `state/refine/marker.json` | — | 增量 marker（运行时，不 commit） |

## 修改文件清单

| 文件 | 改动 |
|---|---|
| `cron/jobs.json` | 新增 5 个 refine job；修改 2 个 Wiki 编译窗口时间 |
| `.gitignore` | 新增 `state/refine/` |

## 核心脚本设计

### CLI

```bash
python scripts/postcrawl_refine.py --window crawl-03-noon --limit 500
python scripts/postcrawl_refine.py --window crawl-03-noon --dry-run  # 预览
python scripts/postcrawl_refine.py --since "2026-06-26T00:00:00"  # 覆盖 marker
python scripts/postcrawl_refine.py --window crawl-XX --no-compile  # 不触发编译
```

### 核心函数

```python
def load_marker(path) -> dict           # 读 state/refine/marker.json
def save_marker(marker, path)            # 原子写入（.tmp → os.replace）
def fetch_incremental(db_url, last_id, limit) -> list[dict]
def call_sf_llm(item) -> str|None        # SF call_llm()，fallback deepseek
def route_subdir(source, category) -> str # 按路由矩阵映射
def write_macraw_file(batch, macraw_root, subdir) -> list[Path]
def trigger_compile() -> dict             # subprocess wiki_compile_router.py
```

### 写入格式

**文件名**：`<datetime>-<source>-<category>-batch-<n>.md`

**frontmatter**：
```yaml
---
title: "<date>-<source>-batch"
type: "raw"
domain: "finance"
source: "<source>"
category: "<category>"
crawl_window: "<window>"
crawled_at: "<timestamp>"
items_count: N
llm_processed: true
tags: ["auto_ingested", "<source>"]
---
```

**body**：每条新闻以 `### <n>.[标题]` 开头，含来源/情绪/股票/URL/摘要/news_data_id 字段。

### 锁保护

`/tmp/hermes-postcrawl-refine.lock`，mkdir 语义防并发，60s timeout 兜底。

### 错误处理

- LLM 调用失败：记录 `state/refine/errors/`，降级写入
- DB 连接失败：跳过本轮，下次自动重补
- 编译触发失败：不阻塞 refine 主流程

## 各角色参与记录

1. **大象**（本节点）：分析爬虫→Wiki gap，派朱雀出方案
2. **朱雀**：研究架构，出完整方案（7 节 + 执行 Brief）
3. **主公**：确认 3 个决策点
4. **青龙**：按 Brief 执行全部 8 步（脚本 + cron + 验证）
5. **大象**：验证落盘成果并汇总
