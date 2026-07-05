---
title: "knowledge d03 session管理与子agent"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:53:01+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25214.35,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6769.99, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-d03-session管理与子agent.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-d03-session管理与子agent"
ingestedAt: "2026-04-23 01:03:09.019000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-d03-session管理与子agent.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:09.019000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge d03 session管理与子agent

## 摘要

本文档系统阐述了当前工作区中Session管理的核心架构与实现机制。Session管理并非由主会话直接执行任务，而是通过`sessions_spawn`函数将任务派发给符合特定角色的子Agent，形成标准化的角色化派工体系。该体系设计了张良（复杂代码任务）、项羽（执行类任务）、白起（复核研究）三类标准角色，各角色配备专属的参数模板与超时口径。在上下文传递层面，`message`字段承担压缩式上下文封装的核心职能，需明确任务目标、执行边界与验收标准。常规派工场景下禁止手写`model`参数，模型选择由`openclaw.json`统一配置决定。此外，cron等特殊任务类型采用isolated session机制以确保执行隔离性。

## 关键信息

### 一、子Agent作为标准执行形态

**核心观点**：Session管理的标准执行形态是派发给子Agent，而非主会话直接替代执行。

**支撑论据**：
- `sessions_spawn(...)`是核心派工函数，将任务指派给符合任务需求的子Agent角色
- 三类标准派工模板（张良、项羽、白起）分别对应不同任务类型，形成完整的角色化分工体系
- 这种设计将“派给谁”与“如何执行”解耦，提升了任务调度的灵活性与专业化程度

**参考来源**：knowledge:D03-Session管理与子Agent

### 二、标准参数结构的统一规范

**核心观点**：子Agent调用遵循严格的参数结构规范，确保执行行为的确定性。

**支撑论据**：
- `agentId`参数指定执行角色，取值包括`zhangliang`、`xiangyu`、`baiqi`
- `runtime="subagent"`明确以子Agent方式运行
- `message`字段包含任务目标、边界与验收标准的完整描述
- `timeoutSeconds`参数为任务设置超时上限
- 参数模板示例：`sessions_spawn(agentId="zhangliang", runtime="subagent", message="<任务内容>", timeoutSeconds=1200)`

**参考来源**：knowledge:D03-Session管理与子Agent

### 三、message字段的上下文传递机制

**核心观点**：`message`是子Agent获取上下文的唯一标准通道，需按照结构化要求编写。

**支撑论据**：
- 上下文传递采用压缩封装模式，而非随意口头转交
- 标准结构包含三要素：任务目标、执行边界、验收标准
- 对白起等复核类角色，需额外标注任务类型（如“高质量审查/复核/定点研究”）
- 这种结构化设计确保了任务意图的准确传达与执行边界的有力约束

**参考来源**：knowledge:D03-Session管理与子Agent

### 四、超时设置的层级化口径

**核心观点**：超时配置遵循分级标准，不同任务类型对应不同的超时基线。

**支撑论据**：
- 常规任务超时基线：项羽、张良模板默认1200秒（20分钟）
- 复核任务超时基线：白起复核模板默认900秒（15分钟）
- cron、外部I/O、回测、爬虫等特殊任务需至少上浮一档
- 分级机制确保长时间运行任务不被误杀，同时避免短任务资源空耗

**参考来源**：knowledge:D03-Session管理与子Agent

### 五、模型配置的集中管控策略

**核心观点**：常规派工场景下禁止手写`model`参数，由`openclaw.json`统一决定。

**支撑论据**：
- 手写模型参数被明确禁止，以确保角色行为一致性
- `openclaw.json`配置文件中为每个agent预设了模型选择
- 禁止临时覆盖的目的在于防止执行行为漂移
- 这种设计实现了模型能力的集中管理与版本控制

**参考来源**：knowledge:D03-Session管理与子Agent

### 六、isolated session的隔离执行机制

**核心观点**：cron等特殊任务采用isolated session机制，区别于标准派工流程。

**支撑论据**：
- cron任务默认不走显式`agentId`，而是进入isolated session
- 主会话不可用`exec`冒充独立运行形态
- 隔离机制确保定时任务与主会话的运行环境分离
- 隔离级别设计兼顾了定时任务的独立性需求与资源管控要求

**参考来源**：knowledge:D03-Session管理与子Agent

## 来源锚点

- [S1] `macraw/ai/knowledge-d03-session管理与子agent` (knowledge d03 session管理与子agent) — `macraw/ai/knowledge-d03-session管理与子agent.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d03-session管理与子agent` (knowledge d03 session管理与子agent)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d03-session管理与子agent` (knowledge d03 session管理与子agent)）
- 2026-04-02 — Updated: 2026-04-23T01:03:09.019Z（来源：[S1] `macraw/ai/knowledge-d03-session管理与子agent` (knowledge d03 session管理与子agent)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
