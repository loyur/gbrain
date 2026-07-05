---
title: Session Crystallization 2026-06-23
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T05:25:08+00:00'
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
  raw_file: macraw/ai/hermes-session/2026-06-23/crystallization-20260623_210.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T13:46:04.306Z'
captured_via: capture-cli
ingested_at: '2026-06-23T13:46:13.624Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Crystallization 2026-06-23 (210)

## 摘要

本次会话记录了2026年6月23日一次Agent运行故障的诊断与修复过程。故障表现为Cron任务“每日信息汇总-20:30（玄武增量-晚间）”因provider timeout失败。经诊断，发现两个真实Bug：一是`_run_structure_audit`函数docstring声称有fallback，但实际代码中`call_llm(model="zai/glm-4.7", route="finality")`将chain锁定为单模型，导致zai/glm-4.7持续TimeoutError（12次重试均失败）且无fallback；二是`daily_info_important_report.py`存在配置问题。最终派青龙修复，后台运行review_gate和commit收尾。

## 关键信息

### 故障现象
- Cron任务“每日信息汇总-20:30（玄武增量-晚间）”失败，错误信息为“provider timeout. Fallback chain was exhausted or unavailable.”
- 任务ID：`97ed15dc-c3c7-4617-84ed-433c7228e8aa`，`last_status: error`
- 该任务为`no_agent`脚本（非LLM cron），超时发生在脚本内调用LLM时。

### 根因分析
- **Bug 1**：`_run_structure_audit`的docstring声称“glm-4.7 primary, deepseek fallback”，但实际代码`call_llm(model="zai/glm-4.7", route="finality")`在`llm_config.py:652`将chain锁定为`["zai/glm-4.7"]`单模型（显式指定model时route被忽略）。zai/glm-4.7持续TimeoutError共12次，无fallback，最终fail-closed。
- **Bug 2**：`daily_info_important_report.py`存在配置问题（具体细节素材未完整提供）。

### 修复与收尾
- 青龙已编辑相关文件，但600秒超时导致未commit。
- 重新派发紧凑的“verify + commit”brief，授权仅操作两个目标文件。
- 后台运行review_gate和commit，等待结果回报。

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_210` (Session Crystallization 2026-06-23) — `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_210.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 时间线

### 自动提取时间线

- 2026-06-02 — # Session Crystallization 2026-06-23（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_210` (Session Crystallization 2026-06-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

