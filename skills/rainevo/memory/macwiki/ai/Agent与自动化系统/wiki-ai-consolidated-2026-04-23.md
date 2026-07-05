---
title: "Wiki - AI 系统架构总览（memevo + dxwx）"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources:
  - "memory/obsidian-export/wiki/macraw/ai/wiki-memevo-2026-04-23.md"
  - "memory/obsidian-export/wiki/macraw/ai/wiki-dxwx-2026-04-23.md"
provenance: {"compiled_at": "2026-06-30T05:06:36+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: HTTP 429: {\"error\"\
          : \"HTTP 429\", \"detail\": \"{\\\"type\\\":\\\"error\\\",\\\"error\\\"\
          :{\\\"type\\\":\\\"rate_limit_error\\\",\\\"code\\\":\\\"1302\\\",\\\"message\\\
          \":\\\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130626e457d633b7624f49]\\\"\
          },\\\"request_id\\\":\\\"20260630130626e457d633b7624f49\\\"}\"}", "latency_ms": 
          568.41, "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "",
        "latency_ms": 9885.99, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/system-architecture/wiki-ai-consolidated-2026-04-23.md",
  "workflow": "wiki_manager.compile"}
created: "2026-04-23"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "卧龙-memevo-consolidation"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki - AI 系统架构总览（memevo + dxwx）

## 摘要

本文档编译了 AI 系统的两大核心子系统：**memevo（记忆治理系统）** 和 **dxwx（数据与信息基础设施）**。memevo 负责长期记忆的可靠写入、融合召回、知识编译与受控遗忘；dxwx 负责行情、新闻、情绪、评分等数据的采集与处理。两者共同为决策层（dayinxisheng）提供数据与记忆支持，并遵循严格的系统边界与禁止事项。

## 关键信息

### 1. 系统层级与定位

- **决策层（dayinxisheng）**：负责持仓分析、风险提示、交易执行，位于最上层。
- **数据层（dxwx）**：负责行情、新闻、情绪、评分等数据的采集，不做交易决策，位于中间层。
- **记忆层（memevo）**：负责长期记忆的落账、筛选、精炼与召回，位于最底层。
- 数据流向为：`dxwx → dayinxisheng` 和 `memevo → dayinxisheng`。

### 2. memevo 核心模块与数据流

- **核心模块**：
  - **fusion_write**：原子记忆双写（mem0 + ontology），必须通过 `pending_fusion_write.jsonl` 队列。
  - **fusion_recall / cascade_recall**：跨引擎融合召回，默认优先使用级联召回（L1~4ms，L3按需）以节省 token。
  - **auto_crystallize**：任务收口结晶，同一 task+date 不重复写 atom。
  - **active_context**：会话级活跃缓存，防止单会话污染。
  - **memory_orchestrator**：受控遗忘（prune），严禁删除 `memory/*.md` 原始来源。
  - **query_write_back**：知识问答回填，严禁未审校直接污染 `compiled/` 层。
  - **promotion_gate**：规则晋升 `MEMORY.md`，需热度≥0.8 且跨≥3 session。
- **数据流**：
  ```
  原始事实/会话 → memory/*.md / raw/*.md
      ↓
  Dreaming（.dreams/*）→ 短期联想/候选 staging
      ↓
  enqueue_fusion_candidate() → pending_fusion_write.jsonl（唯一权威队列）
      ↓
  fusion_write → mem0（向量）+ ontology（图谱）
      ↓
  fusion_recall / wiki compile / distillation
  ```
- **红线**：严禁旁路写入、严禁双轨 pending、严禁原始长文本直写。

### 3. dxwx 核心模块与调度

- **核心模块**：
  - **爬虫体系**：全量数据采集，数据>24h 过期的报告必须拒绝。
  - **新闻情绪分析**：LLM 量化评分，必须标注情绪标签+量化分数。
  - **三维评分**：中线持仓决策，结果写 `public.stock_score`。
  - **趋势评分**：短线趋势跟踪，实时计算无定时任务。
  - **盈亏评分**：原型相似度评分，定时任务 `compute_pnl_factor_daily.py`。
  - **辩论预测**：结构化辩论快照，输出至 `debate_predictions/`。
  - **股票池管理**：入池/移出/调仓，调仓入口 `run_trending_promote.py`。
  - **报告发送**：四维报告邮件推送，不含 PE/PB/ROE，不做交易建议。
- **Cron 时间表**：
  - 00:00 / 08:00 / 11:40 / 20:00：全量爬取+评分（`dxwx_runner.py --all`）。
  - 23:00：新闻提炼为知识条目（`daily_news_to_knowledge.py`）。
- **关键表**：`public.news_data` / `public.news_sentiment` / `public.stock_score` / `public.market_sentiment_daily`。
- **红线**：严禁交易决策、严禁重复建设、报告不含持仓盈亏分析。

### 4. 共享约束与快速命令

- **共享约束**：两个子系统均遵循严格的禁止事项，确保数据流单向、职责清晰。
- **快速命令**：
  - memevo：`fusion_recall.py cascade-recall`、`fusion_write.py write`、`auto_crystallize.py`。
  - dxwx：`dxwx_runner.py --all`、`four_dimension_report.py`。

## 来源锚点

- [S1] `macraw/ai/system-architecture/wiki-ai-consolidated-2026-04-23` (Wiki - AI 系统架构总览（memevo + dxwx）) — `macraw/ai/system-architecture/wiki-ai-consolidated-2026-04-23.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
