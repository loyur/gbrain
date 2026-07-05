---
title: Memevo架构总览
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:13:09+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131304477a543ed7ce4994]\"},\"request_id\":\"20260630131304477a543ed7ce4994\"}"}'
    latency_ms: 687.92
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 5104.68
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/E01-Memevo架构总览.md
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
- 记忆系统
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Memevo架构总览

## 摘要

Memevo 并非一套独立的记忆系统，而是当前工作区中用于长期记忆与知识编译的治理层。它位于原始记录、Dreaming、长期双写和 Wiki 编译之间，负责将这些层级串联成一条可靠的链路。其核心架构为五层结构：从原始来源（Raw sources）开始，经过短期联想（Dreaming）、长期双写（Fusion long-term write）、知识编译（Compiled wiki），最终到达治理审校（Governance）。

## 关键信息

### 1. 五层总体结构与数据流向

Memevo 的定稿架构是一个从“原始事实”到“长期资产”和“可浏览知识页”的完整流水线，具体流向如下：

- **Raw sources** → **Dreaming / candidate staging** → **Fusion long-term write (mem0 + ontology)** → **Compiled wiki (AI / Finance)** → **Lint / review / weekly governance**

### 2. 各层分工与职责

- **Raw sources**：原始来源层，主要由 `memory/*.md` 与知识原稿构成，负责保存事实、过程和上下文。
- **Dreaming / candidate staging**：短期联想与候选 staging 层。当前至少存在以下运行态文件：
    - `memory/.dreams/short-term-recall.json`
    - `memory/.dreams/events.jsonl`
    - `state/memevo/pending_fusion_write.jsonl`
    - `state/memevo/processed_fusion_write.jsonl`
    - **注意**：Dreaming 已启用，但它不是长期库，也不直接表示长期写入完成。
- **Fusion long-term write**：长期双写层，由 `fusion_write` 负责，将高价值原子记忆可靠写入两个系统：
    - `mem0`：承担语义检索。
    - `ontology`：承担结构化关系与图谱推理。
- **Compiled wiki**：知识编译后的制品层，负责将 raw source 与长期高价值内容整理成可浏览页面。**特别强调**：Wiki 不是原始笔记堆，也不是 `mem0` 的替代品。
- **Governance**：最上层，负责 lint、review、weekly distill 和遗忘治理。其职责是审校、受控增长、重试、审计与清理，而不是生产原始事实。

### 3. `memevo` 的职责边界

根据 `SKILL.md`，`memevo` 主要负责以下治理动作，不替代 Dreaming，也不把 Wiki 当成长期向量库：

- 长期原子记忆的双写
- 队列、幂等、处理锁、重试与审计
- `fusion_recall`
- weekly distill、procedure memory、pattern detection 等治理动作
- Wiki 的 review / raw / compiled 边界维护
- 低价值旧记忆的受控遗忘

## 来源锚点

- [S1] `macraw/ai/memory-system/E01-Memevo架构总览` (Memevo架构总览) — `macraw/ai/memory-system/E01-Memevo架构总览.md` — 原始分类：记忆系统

## 板块归类

- 记忆系统

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

