---
title: Session Archive 2026-06-11 — wiki-review-notify · Jun 11 22:49
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-07-03T22:02:01+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  generated_at: '2026-07-03T01:19:07.415265+00:00'
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25166.02
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 5954.33
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-11/20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104.md
  session_id: cron_f8cfe63e-ea12-46d2-9be4-1ebd35e11040_20260611_223000
  source: cron
  workflow: wiki_manager.compile
created: '2026-06-11'
updated: '2026-07-03'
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
# Session Archive 2026-06-11 — wiki-review-notify · Jun 11 22:49

## 摘要

本次 cron 会话执行了 Wiki 编译任务（全等级路由，22:20 窗口），运行时长约 19 分钟，处理了 52 条消息，输入 tokens 约 88.7 万，输出 tokens 约 0.9 万。编译产出 2 篇个股分析页面（信科移动、华虹公司），但整体状态为 **DONE_WITH_CONCERNS**，存在三大阻塞问题导致部分作业跳过、索引更新崩溃及 commit 失败。

## 关键信息

### 编译产出与状态

- 成功编译 2 篇个股分析：`688387.SH-信科移动.md` 和 `688347.SH-华虹公司.md`，均通过 DeepSeek/玄武模型处理。
- 编译完成后**未触发 commit**，原因与 review gate 相关（非本次问题导致 FAIL）。
- 整体运行状态标记为 ⚠️ **DONE_WITH_CONCERNS**，表明产出不完整或存在隐患。

### 三大阻塞问题

1. **Xunfei baseUrl 未配置**：parallel 层（1000+ 作业）因 `xunfei baseUrl not set` 全部跳过，导致大量 finance-raw 积压（约 1276 篇 pending）无法通过 Xunfei 消化。
2. **UnicodeDecodeError 导致索引更新崩溃**：`high/finance/note-investment` 编译成功后，`update_hot_index.py` 在位置 1555888 遇到非法字节 `0xb8`，未能写入 `finance/index.md`。
3. **Review gate 问题**：具体原因未在素材中详细说明，仅提及“非本次问题导致 FAIL”。

### 运行元数据

- **Session ID**: `cron_f8cfe63e-ea12-46d2-9be4-1ebd35e11040_20260611_223000`
- **来源**: cron 定时任务
- **运行时间**: 2026-06-11 22:30:00 至 22:49:24
- **消息数**: 52
- **输入 tokens**: 887130
- **输出 tokens**: 9257
- **结束原因**: cron_complete

> [!gap] 素材未提供 review gate 失败的具体原因，也未说明 Xunfei baseUrl 配置缺失的根因及修复计划。

## 来源锚点

- [S1] 20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104 — `macraw/ai/hermes-session/2026-06-11/20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-06-01 — **开始**: 2026-06-11 22:30:00（来源：[S1] 20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104）
- 2026-06-01 — **结束**: 2026-06-11 22:49:24（来源：[S1] 20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104）
- 2026-06-01 — **运行时间**: 2026-06-11 22:39~22:47 CST（补回 22:21 空跑）（来源：[S1] 20260611_cron_f8cfe63e_ea12_46d2_9be4_1ebd35e1104）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

