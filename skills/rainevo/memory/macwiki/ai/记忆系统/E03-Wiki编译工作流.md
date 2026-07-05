---
title: Wiki编译工作流
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:13:23+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][2026063013131963e145a60a314097]\"},\"request_id\":\"2026063013131963e145a60a314097\"}"}'
    latency_ms: 951.04
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 4310.49
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/E03-Wiki编译工作流.md
  workflow: wiki_manager.compile
created: '2026-04-16'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- skills/memevo/SKILL.md
tags:
- ai
- wiki
- memevo
- 编译工作流
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki编译工作流

## 摘要

Wiki编译工作流是 `memevo` 系统中用于将原始素材和长期高价值内容整理成可浏览知识页面的独立链路。它严格区分于旧的 weekly distill 链路，遵循 `review/ → raw/ → compiled/` 的固定边界，并规定了页面 schema 和 domain 结构的固定要求。

## 关键信息

### 1. 两条独立链路

`memevo` 要求先区分两条链路，不可混用：

- **Dreaming / 旧 weekly distill 链路**：面向 `MEMORY.md`、周级总结、长期规则提炼，处理高层共识和治理摘要。
- **wiki / inbox 新链路**：面向 `review/`、`raw/`、`compiled/`，处理知识制品编译与审校。

### 2. wiki 的职责与边界

- 将 raw source 与 mem0/ontology 的高价值内容编译为可浏览 Markdown 页面。
- 维护 AI 与 Finance 两个 domain 的独立导航、日志和审校边界。
- 承接 query write-back 的受控增长，避免 query 直接污染 compiled 层。
- 已落地的配套能力包括 `scripts/query_write_back.py`，其 CLI 支持：`list`、`submit`、`approve`、`reject`、`promote`、`stats`。
- 如果产出的是长期原子记忆，要进入 `enqueue_fusion_candidate()`；如果产出的是知识页面内容，就必须留在 wiki 边界内推进。

### 3. 页面 schema 与 domain 结构

**页面最低 schema** 必须包含：
- `title`、`type`、`domain`、`sources` 或 `source_memory_ids`、`provenance`、`created`、`updated`、`status`、`confidence`、`generated_by`
- `type` 可取：`raw`、`compiled`、`index`、`log`、`review`、`entity`、`concept`、`procedure` 等
- `domain` 使用：`ai`、`finance`、`shared`

**domain 结构固定要求**：每个 domain 都必须有独立索引和日志：
- `memory/obsidian-export/wiki/ai/index.md`
- `memory/obsidian-export/wiki/ai/log.md`
- `memory/obsidian-export/wiki/finance/index.md`
- `memory/obsidian-export/wiki/finance/log.md`

## 来源锚点

- [S1] `macraw/ai/memory-system/E03-Wiki编译工作流` (Wiki编译工作流) — `macraw/ai/memory-system/E03-Wiki编译工作流.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

