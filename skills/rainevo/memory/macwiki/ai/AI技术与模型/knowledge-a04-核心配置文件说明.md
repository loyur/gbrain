---
title: "knowledge a04 核心配置文件说明"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:34:23+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25159.99,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          4732.98, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-a04-核心配置文件说明.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-a04-核心配置文件说明"
ingestedAt: "2026-04-23 01:01:49.222000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-a04-核心配置文件说明.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:01:49.222000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge a04 核心配置文件说明

## 摘要

本页面系统梳理卧龙系统中AGENTS.md与TOOLS.md两份核心配置文件的定位差异与协同关系。AGENTS.md承担系统架构层的定义职能，覆盖角色职责划分、任务路由规则及门禁约束；TOOLS.md聚焦于执行层面的操作规范，明确写任务入口标准与命令模板。两份文件形成“规则定义—操作落地”的互补架构，共同构成卧龙系统的配置说明层基础。

## 关键信息

### 一、AGENTS.md的角色架构定义职能

**核心观点**：AGENTS.md作为系统架构层文件，定义了卧龙系统的角色分工与协作规则体系。

**支撑论据**：
- 文件明确了“1主会话+3角色agent”的固定架构，其中卧龙（main）承担快速响应与派工中枢职能，项羽（xiangyu）为统一执行者，张良（zhangliang）负责复杂编程代码，白起（baiqi）担任高质量审查者与定点研究者
- 文件详细规定了角色间的路由规则，包括A/B双路由已废止、统一按角色路由执行等关键决策
- 文件设定了红线约束与门禁机制，涵盖证据包门禁、verdict闭环及知识闭环门禁
- 明确规定卧龙绝不亲自执行任何任务，白起、张良不承接cron和简单长链任务

**参考来源**：knowledge:A04-核心配置文件说明

### 二、TOOLS.md的本地执行规范职能

**核心观点**：TOOLS.md作为操作层文件，规定了任务实际落地的执行方式与入口约束。

**支撑论据**：
- 文件明确“包装器是唯一允许的写任务入口”，覆盖编程任务、配置任务、cron任务、SQL任务及自动化写任务
- 文件保留了openai-codex标准命令示例，提供三类派工模板的标准化格式
- 文件强调派工时不手写model参数，默认模型以`~/.openclaw/openclaw.json`中对应agent的配置为准
- 文件规定了cron/外部I/O的执行约束，明确禁止方式的边界

**参考来源**：knowledge:A04-核心配置文件说明

### 三、两份文件的协同分工关系

**核心观点**：AGENTS.md与TOOLS.md形成“规则定义—操作落地”的分层架构，实现系统协作规则与执行规范的解耦。

**支撑论据**：

| 文件 | 主要作用维度 |
|------|-------------|
| AGENTS.md | 系统架构、角色职责、路由规则、门禁与红线 |
| TOOLS.md | 本地执行方式、写任务入口、命令模板与操作约束 |

- AGENTS.md解决“谁负责、按什么规则协作”的问题
- TOOLS.md解决“实际怎么调用、怎么执行、怎么收口”的问题
- 两份文件共同覆盖的角色职责与边界、任务路由规则、派工模板、门禁闭环等核心内容，构成卧龙系统最核心的配置说明层

**参考来源**：knowledge:A04-核心配置文件说明

## 来源锚点

- [S1] `macraw/ai/knowledge-a04-核心配置文件说明` (knowledge a04 核心配置文件说明) — `macraw/ai/knowledge-a04-核心配置文件说明.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a04-核心配置文件说明` (knowledge a04 核心配置文件说明)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a04-核心配置文件说明` (knowledge a04 核心配置文件说明)）
- 2026-04-02 — Updated: 2026-04-23T01:01:49.222Z（来源：[S1] `macraw/ai/knowledge-a04-核心配置文件说明` (knowledge a04 核心配置文件说明)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
