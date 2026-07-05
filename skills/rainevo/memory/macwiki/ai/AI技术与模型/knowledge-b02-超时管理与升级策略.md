---
title: "knowledge b02 超时管理与升级策略"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:35:52+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25175.15,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          4411.72, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-b02-超时管理与升级策略.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-b02-超时管理与升级策略"
ingestedAt: "2026-04-23 01:02:29.021000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-b02-超时管理与升级策略.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:29.021000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge b02 超时管理与升级策略

## 摘要

本文档基于`AGENTS.md`中派工模板的超时配置，梳理了当前系统中超时管理的基本框架。系统采用角色级别的超时配置策略，而非任务颗粒度的超时分级。执行类任务与复杂编程任务统一配置1200秒超时阈值，而审查、复核及定点研究类任务则配置900秒超时。该设计反映了任务复杂度与角色职责的对应关系，同时将超时管理内嵌于派工流程之中。然而，现有素材未能覆盖轻量/中型/大型任务的细分超时矩阵、连续超时处理流程及特殊场景的加档规则，因此本文仅呈现模板级策略。

## 关键信息

### 一、角色级超时配置的设计逻辑

**核心观点**：当前系统的超时管理采用角色维度而非任务维度的配置策略，体现了职责分工与任务复杂度的结构性对应。

**支撑论据**：
- `AGENTS.md`定义了三个标准派工模板，超时参数直接嵌入调用格式。
- 项羽与张良执行类任务超时设为1200秒，白起审查类任务超时设为900秒。
- 角色差异反映任务性质差异：执行与编程需要更多调试时间，审查复核相对聚焦。

**参考来源**：knowledge:B02-超时管理与升级策略

### 二、超时配置的内嵌机制

**核心观点**：超时管理并非事后补充条件，而是派工信息的有机组成部分，体现了前置规划的设计理念。

**支撑论据**：
- 三类模板均将`timeoutSeconds`作为固定参数写入调用格式。
- 派工时即需明确超时上限，而非执行过程中动态调整。
- 不同角色使用不同的默认超时基线，形成稳定的预期边界。

**参考来源**：knowledge:B02-超时管理与升级策略

### 三、当前"升级"策略的局限性

**核心观点**：现有素材中所谓的"升级"仅体现在角色路由层面，尚未形成细粒度的多档升级规则体系。

**支撑论据**：
- 不同任务类型通过路由到不同角色实现超时差异化。
- 模板级策略缺乏轻量/中等/大型任务的分级矩阵。
- 无连续超时后的专门处理流程说明。
- 缺乏外部I/O、测试、回测等场景的额外加档规则。

**参考来源**：knowledge:B02-超时管理与升级策略

## 来源锚点

- [S1] `macraw/ai/knowledge-b02-超时管理与升级策略` (knowledge b02 超时管理与升级策略) — `macraw/ai/knowledge-b02-超时管理与升级策略.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b02-超时管理与升级策略` (knowledge b02 超时管理与升级策略)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b02-超时管理与升级策略` (knowledge b02 超时管理与升级策略)）
- 2026-04-02 — Updated: 2026-04-23T01:02:29.021Z（来源：[S1] `macraw/ai/knowledge-b02-超时管理与升级策略` (knowledge b02 超时管理与升级策略)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
