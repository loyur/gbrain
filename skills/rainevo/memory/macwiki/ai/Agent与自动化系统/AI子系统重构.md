---
title: 争鸣辩论系统重构
type: compiled
domain: ai
category: Agent与自动化系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:06:15+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130608b6818685c2fc4957]\"},\"request_id\":\"20260630130608b6818685c2fc4957\"}"}'
    latency_ms: 713.18
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6871.66
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/system-architecture/AI子系统重构.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
date: '2026-05-06'
source: memory/archive/2026-04-11-debate-restructuring.md
tags:
- architecture
- debate
- dayinxisheng
- dxwx
- restructuring
topic: 争鸣辩论系统重构与模块边界
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 争鸣辩论系统重构

## 摘要

本文档记录了“争鸣”辩论系统当前存在的架构问题及推荐的重构方案。核心问题在于辩论能力被分散在多个子系统和链路中，且存在 cron 任务名实不符的情况。推荐将辩论信号子模块统一归入 `dxwx`，`dayinxisheng` 作为业务入口，并废弃 `debate-advisor/` 独立 skill。

## 关键信息

### 一、当前问题：辩论能力散落三处

“争鸣”并非独立 skill，其能力被拆散在 3 个链路中，职责不清：

| 链路 | 归属 | 实际功能 |
|------|------|---------|
| 晨会辩论（05:30） | dayinxisheng | 读取持仓 → 生成辩论结论 → 输出 Markdown |
| 辩论结果回填（15:10） | dayinxisheng | 读取 Markdown → 写入 `trade_plan_backtest` |
| 结构化 snapshot（extract） | dxwx | 读取 realtime JSON → 写入 JSONL |
| 命中率 validation | dxwx | 读取 JSONL → 查询行情 → 写入 validation 表 |

**关键问题**：cron 20:18 任务名为「争鸣 晚盘 Tushare 辩论」，实际执行的是回填操作，并非辩论生成，名实不符。

### 二、推荐架构

重构方案将辩论信号子模块统一归入 `dxwx`，`dayinxisheng` 作为业务入口，职责划分如下：

- **dxwx**：
  - 新增 `debate_predictions.py`（标准化模块）
  - 建立 `extract/validate/report` 流水线（pipeline）
  - 数据存储于 `debate_predictions/*.jsonl`
  - 在 `SKILL.md` 中新增辩论子模块说明

- **dayinxisheng**：
  - 负责晨会辩论（05:30）和辩论结果回填（15:10）
  - 消费 `dxwx` 的 `debate_predictions/` 数据，用于制定计划和复盘

- **debate-advisor/**：
  - 不再作为独立 skill 扶正
  - 标记为「已废弃，入口归 dxwx」

### 三、遗留问题

1. `skills/debate-advisor/` 当前为空壳，20:18 的 cron 任务名实不符。
2. 存在两套回填口径：`trade_plan_backtest` 与 `debate_prediction_validation`，口径不统一。
3. 需要完成 cron 任务的正名和文档同步更新。

## 来源锚点

- [S1] `macraw/ai/system-architecture/AI子系统重构` (争鸣辩论系统重构) — `macraw/ai/system-architecture/AI子系统重构.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — > 来源：`memory/archive/2026-04-11-debate-restructuring.md`（来源：[S1] `macraw/ai/system-architecture/AI子系统重构` (争鸣辩论系统重构)）
- 2026-05-06 — date: 2026-05-06（来源：[S1] `macraw/ai/system-architecture/AI子系统重构` (争鸣辩论系统重构)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

