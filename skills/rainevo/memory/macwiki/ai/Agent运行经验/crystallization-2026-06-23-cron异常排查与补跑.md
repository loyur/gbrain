---
title: Session Crystallization 2026-06-23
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
  raw_file: macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T03:35:51.234Z'
captured_via: capture-cli
ingested_at: '2026-06-23T03:35:56.895Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Crystallization 2026-06-23

## 摘要

当前会话内无待办（todo 空），后台无活跃进程。记录了 4 个关键 cron 异常（last_status=error），但 next_run_at 都已重排，按 schedule 自动续跑。

## 关键信息

### 会话状态

- **待办**：空
- **后台活跃进程**：无

### 关键 cron 异常

| job | 上次失败 | 备注 |
|---|---|---|
| `skill-index-weekly` | 2026-06-22 09:00 | delivery 失败：Feishu 99992402 字段验证（消息体问题，cron 脚本本身跑完了） |
| `rainevo-maintain` | 2026-06-23 10:07 | 脚本报错，下次 12:07 再试 |
| `每日信息汇总-08:45` | 2026-06-23 08:45 | 脚本报错，下次 24 日 08:45 |
| `爬虫-preprocess-batch-兜底` | 素材不足 | 素材不足 |

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113` (Session Crystallization 2026-06-23) — `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 时间线

### 自动提取时间线

- 2026-06-02 — # Session Crystallization 2026-06-23（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113` (Session Crystallization 2026-06-23)）
- 2026-06-02 — `rainevo-maintain` | 2026-06-23 10:07 | 脚本报错，下次 12:07 再试（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113` (Session Crystallization 2026-06-23)）
- 2026-06-02 — `skill-index-weekly` | 2026-06-22 09:00 | delivery 失败：Feishu 99992402 字段验证（消息体问题，cron 脚本本身跑完了）（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113` (Session Crystallization 2026-06-23)）
- 2026-06-02 — `每日信息汇总-08:45` | 2026-06-23 08:45 | 脚本报错，下次 24 日 08:45（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_113` (Session Crystallization 2026-06-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

