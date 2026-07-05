---
title: Session管理与子Agent
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:08:34+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25375.37
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6710.27
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/D03-Session管理与子Agent.md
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
- session
- subagent
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session管理与子Agent

## 摘要

Session 管理的核心机制是通过 `sessions_spawn(...)` 将任务派发给角色化的子 Agent（张良、项羽、白起），而非由主会话直接执行。派工模板规定了标准参数结构、上下文传递方式、超时设置基线以及模型参数使用规则。此外，cron 等特殊任务需使用 isolated session 以保持执行隔离。

## 关键信息

### 1. 子 Agent 角色化派工机制

Session 管理首先是一套角色化派工机制，`TOOLS.md` 定义了三个标准子 Agent 角色：

- **张良**：负责复杂编程代码任务
- **项羽**：负责执行类任务
- **白起**：负责复核或定点研究

派工通过 `sessions_spawn(...)` 函数实现，而非由主会话直接替代执行。

### 2. 标准参数结构与上下文传递

派工模板的核心参数包括：

- `agentId`：指定执行角色（如 `zhangliang`、`xiangyu`、`baiqi`）
- `runtime="subagent"`：以子 Agent 方式运行
- `message`：写明任务目标、边界与验收标准（是上下文传递的关键载体）
- `timeoutSeconds`：为任务设置超时上限

示例（复杂代码任务）：
```text
sessions_spawn(agentId="zhangliang", runtime="subagent", message="<复杂代码任务>+边界+验收标准", timeoutSeconds=1200)
```

对于白起复核任务，`message` 中需进一步写明任务类型，如“高质量审查 / 复核 / 定点研究”。

### 3. 超时设置与模型参数规则

**超时基线**：
- 项羽、张良模板默认 `1200` 秒
- 白起复核模板默认 `900` 秒
- cron、外部 I/O、回测、爬虫等任务需至少上浮一档，不能照搬普通编辑任务的超时

**模型参数规则**：
- 常规派工禁止手写 `model` 参数
- 默认由 `openclaw.json` 中对应 agent 的模型配置决定
- 目的是保持角色模型口径一致，避免临时覆盖导致执行行为漂移

### 4. cron 与 isolated session

对子 Agent 机制的重要补充：
- cron 默认不使用显式 `agentId`，而是走 `isolated session`
- 主会话不能直接用 `exec` 冒充这类独立运行形态
- 说明 Session 管理不仅涉及“派给谁”，也涉及“以什么运行隔离级别执行”

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/D03-Session管理与子Agent` (Session管理与子Agent) — `macraw/ai/ai-engineering-toolchain/D03-Session管理与子Agent.md` — 原始分类：AI工程与工具链

## 板块归类

- **AI工程与工具链**：聚焦 SDK、CLI、框架、测试、部署脚本、开发工具和工程实践。本文涉及 Session 管理、子 Agent 派工机制、参数结构与运行隔离等工程实践内容。

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

