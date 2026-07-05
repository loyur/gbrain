---
title: Session Crystallization 2026-06-23
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T05:25:09+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630132453422b0636e6044f50]\"},\"request_id\":\"20260630132453422b0636e6044f50\"}"}'
    latency_ms: 819.61
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 15366.86
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-23/crystallization-20260623_222.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T14:32:15.164Z'
captured_via: capture-cli
ingested_at: '2026-06-23T14:32:24.463Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Crystallization 2026-06-23 (222)

## 摘要

本次会话中，朱雀（已配reasoning_effort=high, gpt-5.5）被要求仅研究并出方案，不执行任何修改。任务是为`~/.hermes/config.yaml`中所有provider/model，根据各模型官方文档，给出推荐的context_length和max_output_tokens（embedding模型只设context_length）。朱雀给出了研究结论：8个模型中5个当前max_output偏保守，1个context可上调，2个已OK。opencode-go块需补充3个模型。并提供了模型能力对照表，示例中zai/glm-5.2当前context为1,000,000（推荐不变），当前max_output为32,768，推荐上调至131,072。

## 关键信息

### 任务目标
- 为`~/.hermes/config.yaml`中所有provider/model，根据官方文档，推荐context_length和max_output_tokens。
- embedding模型只设context_length。
- 朱雀被禁用执行工具，仅研究出方案。

### 研究结论
- 8个模型中：5个当前max_output偏保守，1个context可上调，2个已OK。
- opencode-go块需补充3个模型。

### 示例推荐
- **zai/glm-5.2**：当前context=1,000,000，推荐context=1,000,000（不变）；当前max_output=32,768，推荐max_output=131,072。
- 官方文档URL：https://docs.z.ai/guides/llm/glm-5.2

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_222` (Session Crystallization 2026-06-23) — `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_222.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 时间线

### 自动提取时间线

- 2026-06-02 — # Session Crystallization 2026-06-23（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_222` (Session Crystallization 2026-06-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

