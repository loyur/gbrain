---
title: OpenClaw工具链总览
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:07:34+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130727c996b0a4433e4b85]\"},\"request_id\":\"20260630130727c996b0a4433e4b85\"}"}'
    latency_ms: 789.06
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 7449.03
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/D01-OpenClaw工具链总览.md
  workflow: wiki_manager.compile
created: '2026-04-16'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- TOOLS.md
tags:
- ai
- wiki
- 工具指南
- openclaw
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# OpenClaw工具链总览

## 摘要

OpenClaw 工具链是当前工作区中围绕“任务如何进入、如何执行、如何复核、如何处理特殊场景”建立的固定流程体系。其核心不是罗列底层命令，而是通过角色化分工、标准入口、证据要求与复核闭环，形成一套结构化的任务处理机制。工具链由 `TOOLS.md` 定义，涵盖路由规则、标准执行命令、写任务入口、派工模板与门禁约束。

## 关键信息

### 一、角色化路由：按任务类型分配执行链路

工具链的总入口规则基于任务类型进行角色化分工，而非由主会话直接执行一切：

- **快速问答、澄清**：由卧龙直接响应。
- **复杂编程代码任务**：走张良，完成后交白起复核。
- **其他执行任务**（配置、cron、SQL、自动化、文件操作、数据处理）：走项羽。
- **简单长链任务**：也走项羽。
- **高质量审查、验收复核、定点研究**：走白起。

### 二、编程任务的标准执行命令

编程任务有固定的标准调用命令，通过包装命令进入统一执行环境：

```bash
/Users/loyu/bin/codex-with-env exec --skip-git-repo-check --full-auto -C /Users/loyu/.openclaw/workspace -c 'model="gpt-5.4"' -c 'model_reasoning_effort="medium"' "<任务描述>"
```

该命令体现了对编程执行的标准化要求：固定工作目录、固定模型、固定推理强度。

### 三、写任务的唯一入口约束

所有编程、配置、cron、SQL、自动化写任务，**包装器是唯一允许的写任务入口**。此约束旨在避免不同流程各自直接落盘，导致执行口径不一致、缺少证据包或绕过复核门禁。

### 四、派工模板作为调度接口

工具链的实际调度接口是 `sessions_spawn(...)` 模板，具体分工如下：

- **张良模板**：用于复杂代码任务。
- **项羽模板**：用于执行类任务。
- **白起模板**：用于复核与定点研究。

常规派工不手写 `model` 参数，默认读取 `openclaw.json` 中对应 agent 的模型配置。

### 五、门禁与闭环规则

工具链规定了“什么时候算完成”，形成“执行入口 + 证据要求 + 复核闭环”的组合：

- 无证据包或 `exit_code != 0`，白起直接 `fail`。
- 所有编程和执行任务都必须经过白起复核。
- `fail`、`pass-with-risk` 需要打回修正。
- `pass-with-note` 可带备注收口。
- `pass` 才能直接收口。

### 六、cron 与外部 I/O 的单独规范

对于 cron、外部 I/O、回测、爬虫类任务，有额外特殊规则，按任务风险和运行形态分层约束：

- 超时时间至少上浮一档。
- cron 默认用 `isolated session` 触发。
- 不显式绑定 `agentId`。
- 主会话不能直接用 `exec` 代替 isolated session。

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/D01-OpenClaw工具链总览` (OpenClaw工具链总览) — `macraw/ai/ai-engineering-toolchain/D01-OpenClaw工具链总览.md` — 原始分类：AI工程与工具链

## 板块归类

- AI工程与工具链

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

