---
title: Session Archive 2026-06-11 — 模型生效需要重启
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-07-04T05:21:40+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  generated_at: '2026-07-03T01:19:07.415265+00:00'
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25165.68
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 3900.65
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-11/20260611_20260611_182020_5fd66891.md
  session_id: 20260611_182020_5fd66891
  source: weixin
  workflow: wiki_manager.compile
created: '2026-06-11'
updated: '2026-07-04'
status: raw
confidence: medium
generated_by: session_archive_v2.py
tags:
- ai
- session-archive
- operations
- memory
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Archive 2026-06-11 — 模型生效需要重启

## 摘要
本 session 记录了模型配置修正与生效的流程。用户发现当前会话仍在使用旧模型，要求将模型修正为 `evomap-deepseek-v4-flash` 并提交。助理确认网关已启动成功（feishu + weixin 已连接），但当前会话是网关自动恢复的旧会话（`resumable`），因此仍加载旧模型。新模型已在线上就绪，用户需发送新消息触发新会话，才能使用新模型。

## 关键信息

### 模型修正与生效机制
- 用户要求将模型修正为 `evomap-deepseek-v4-flash` 并 commit。
- 助理确认新模型已在线上就绪，但当前会话是网关自动恢复的旧会话（`resumable`），因此仍使用旧模型。
- **生效条件**：用户发送一条新消息，触发新会话，即可使用新模型。

### 网关状态
- 网关已启动成功，feishu 和 weixin 连接正常。
- 当前会话为自动恢复的旧会话，非新会话。

## 来源锚点

- [S1] [[macraw/ai/hermes-session/2026-06-11/20260611_20260611_182020_5fd66891|Session Archive 2026-06-11 — 模型生效需要重启]] — `macraw/ai/hermes-session/2026-06-11/20260611_20260611_182020_5fd66891.md` — 原始分类：记忆系统

## 板块归类
- 记忆系统

## 时间线

### 自动提取时间线

- 2026-06-01 — **开始**: 2026-06-11 18:20:20（来源：[S1] [[macraw/ai/hermes-session/2026-06-11/20260611_20260611_182020_5fd66891|Session Archive 2026-06-11 — 模型生效需要重启]]）
- 2026-06-01 — **结束**: 2026-06-11 18:31:27（来源：[S1] [[macraw/ai/hermes-session/2026-06-11/20260611_20260611_182020_5fd66891|Session Archive 2026-06-11 — 模型生效需要重启]]）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

