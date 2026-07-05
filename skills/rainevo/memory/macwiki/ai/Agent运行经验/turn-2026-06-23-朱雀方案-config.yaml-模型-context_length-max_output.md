---
title: Turn 1 (22:32:12)
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T05:24:51+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630132440ab615dd272ce4f33]\"},\"request_id\":\"20260630132440ab615dd272ce4f33\"}"}'
    latency_ms: 752.22
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 11880.29
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-23/20260623_222.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T14:32:12.861Z'
captured_via: capture-cli
ingested_at: '2026-06-23T14:32:14.198Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 朱雀方案：config.yaml 模型 context_length / max_output_tokens 调优

## 摘要

朱雀（已配 reasoning_effort=high, gpt-5.5）为 `~/.hermes/config.yaml` 中所有 provider/model 给出推荐的 context_length 和 max_output_tokens 调优方案。研究结论：8 个模型中 5 个当前 max_output 偏保守，1 个 context 可上调，2 个已 OK。opencode-go 块需补 3 个模型。

## 关键信息

### 模型能力对照表

| provider | model | 当前 context | 推荐 context | 当前 max_output | 推荐 max_output | 官方文档 | 备注 |
|---|---|---|---|---|---|---|
| zai | glm-5.2 | 1,000,000 | 1,000,000 | 32,768 | **131,072** | https://docs.z.ai/guides/llm/glm-5.2 | 需改 max_output |
| zai | glm-5-turbo | 200,000 | 200,000 | 32,768 | **131,072** | https://docs.z.ai/guides/llm/glm-5 + https://openrouter.ai/z-ai/glm-5-turbo | 需改 max_output |
| zai | glm-4.7 | 200,000 | 200,000 | 131,072 | 131,072 | https://docs.z.ai/guides/llm/glm-4.7 | OK 无需改 |
| deepseek | deepseek-v4-flash | 1,048,576 | 1,048,576 | 32,768 | **384,000** | https://api-docs.deepseek.com/news/news260424 | 需改 max_output |
| deepseek | deepseek-v4-pro | 1,048,576 | 1,048,576 | 32,768 | **384,000** | https://huggingface.co/blog/deepseekv4 | 需改 max_output |
| minimax | MiniMax-M3 | 1,000,000 | 1,000,000 | 32,768 | 32,768（待补官方 spec） | https://developer.nvidia.com/blog/.../minimax-m3-on-nvidia-accelerated-infrastructure | OK（未找到官方 max_output spec，保守保留） |

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/20260623_222` (Turn 1 (22:32:12)) — `macraw/ai/hermes-session/2026-06-23/20260623_222.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

