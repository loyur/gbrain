---
title: "knowledge a05 模型配置与选型"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:34:48+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 23958.89, "model": "glm-4.7", "ok": 
          true, "provider": "zai"}], "llm_provider": "zai", "raw_file": "macraw/ai/knowledge-a05-模型配置与选型.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-a05-模型配置与选型"
ingestedAt: "2026-04-23 01:01:55.828000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-a05-模型配置与选型.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:01:55.828000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge a05 模型配置与选型

## 摘要
本页面总结了模型配置与选型的核心原则与机制。配置管理遵循分层记忆架构，长期记忆（MEMORY.md）仅保存稳定的原则与边界，具体版本明细下沉至中期记忆。模型选型与角色能力分层强耦合，高阶模型（如白起、张良）专司复杂任务，不承接简单场景。系统设计了超时联动机制，要求在特定任务类型提高阈值或连续超时时进行策略调整（如换模型）。此外，cron类任务被要求避免与特定agentId或model固定绑定，采用isolated session以维持调度灵活性。

## 关键信息

### 一、记忆分层与配置边界
- **原则定位**：MEMORY.md仅保存跨任务、跨会话保持稳定的配置原则与边界约束，不承担记录具体模型版本清单的职责。
- **管理架构**：阶段性的具体化模型明细（如“模型配置正确版本”）下沉至`memory/`目录（具体为`memory/mid-term.md`）进行管理。
- **核心规则**：长期记忆定义“什么情况下选什么模型”的规则，而非记录“哪个模型的具体版本号”。
- **来源锚点**：knowledge:A05

### 二、模型与角色能力分层
- **分层策略**：模型选型与角色路由存在结构性绑定，根据任务复杂度进行资源分配。
- **高阶角色限定**：白起、张良被定义为高阶模型角色，其职责被严格限定为承接复杂编程与审查任务。
- **排他性约束**：高阶模型角色明确不承接cron类任务和简单长链任务，以避免高阶资源浪费。
- **来源锚点**：knowledge:A05

### 三、超时联动与策略调整机制
- **阈值上浮规则**：对于测试、回测、爬虫、外部I/O、多文件联动、返工等任务类型，超时阈值要求至少上浮一档。
- **连续超时处理**：当连续两次发生超时时，系统要求必须改变策略。
- **可选调整手段**：策略调整的可选手段包括任务拆分或更换模型（换模型是明确选项）。
- **机制目的**：超时不仅仅是计时问题，更是触发策略评估和动态调整的信号。
- **来源锚点**：knowledge:A05

### 四、调度解耦与cron任务配置
- **默认配置**：cron类任务默认采用`isolated session`模式。
- **解耦原则**：调度逻辑需避免与特定的agentId或model形成固定绑定。
- **设计目的**：降低运行时耦合度，避免因模型变更而同步修改任务入口，提升系统的可维护性与灵活性。
- **来源锚点**：knowledge:A05

> [!gap] 此处缺少fallback链的完整定义及默认降级策略的细节，待补充。
> [!gap] 关于isolated session在cron场景中的具体实现方式及其与模型选择的交互细节，素材未提供。

## 来源锚点

- [S1] `macraw/ai/knowledge-a05-模型配置与选型` (knowledge a05 模型配置与选型) — `macraw/ai/knowledge-a05-模型配置与选型.md` — 原始分类：AI技术与模型

## 板块归类
- AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a05-模型配置与选型` (knowledge a05 模型配置与选型)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a05-模型配置与选型` (knowledge a05 模型配置与选型)）
- 2026-04-02 — Updated: 2026-04-23T01:01:55.828Z（来源：[S1] `macraw/ai/knowledge-a05-模型配置与选型` (knowledge a05 模型配置与选型)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
