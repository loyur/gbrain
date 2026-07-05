---
title: "knowledge d02 memory系统使用指南"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:36:23+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25154.0, "model": "glm-4.7",
        "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 5287.36, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-d02-memory系统使用指南.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-d02-memory系统使用指南"
ingestedAt: "2026-04-23 01:03:02.417000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-d02-memory系统使用指南.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:02.417000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge d02 memory系统使用指南

## 摘要

本文档阐述了当前AI工作区中Memory系统的多层架构设计及其功能边界。Memory系统由`MEMORY.md`、`memory/*.md`、Dreaming、fusion queue及wiki等组件构成，各层承担差异化的存储职责。文档明确了长期规则存储、原始事实记录、原子记忆双写及知识编译等场景的分层决策逻辑，并强调了系统对外召回接口的稳定边界设计。该架构的核心设计原则是各层职责分明，避免内容混写导致的语义模糊与召回效率下降。

## 关键信息

### 一、Memory系统的分层架构

Memory系统采用多层架构设计，各层之间职责边界清晰，共同构成完整的记忆管理生态。

- `MEMORY.md`：负责跨任务、跨会话仍稳定有效的边界与铁律，包括用户长期协作偏好、角色路由规则、执行与变更纪律及证据规范。
- `memory/*.md`：作为默认入口，承担原始事实账本功能，记录日常会话、调研过程、排障经过及未提炼发现。
- Dreaming层：定位于短期联想与候选staging，不承担长期存储职责。
- fusion_write：实现长期双写，同时写入mem0（语义检索）和ontology（实体关系与结构化查询）。
- wiki：作为编译后的知识制品层，与raw/目录的原始素材形成对照。

**来源锚点**：knowledge:D02-Memory系统使用指南

### 二、写入决策的分层逻辑

不同性质的内容应写入对应层级，写入决策需基于内容的成熟度、稳定性和复用价值。

- 原始过程、完整背景、未提炼材料写入`memory/*.md`。
- 已确认、可复用、值得长期召回的原子结论进入`pending_fusion_write.jsonl`，再走fusion_write链路。
- 跨会话稳定成立、影响协作方式的高层规则更新`MEMORY.md`。
- 需要形成可浏览知识页的内容进入wiki的review/raw/compiled流程。
- 单日状态或未验证结论不适合写入`MEMORY.md`，避免高层规则膨胀。

**来源锚点**：knowledge:D02-Memory系统使用指南

### 三、fusion链路的长期双写机制

长期记忆的持久化通过fusion queue与fusion_write实现双写，确保语义检索与结构化查询的双重能力。

- fusion链路是唯一canonical pending queue，入口为`state/memevo/pending_fusion_write.jsonl`。
- fusion_write双写到mem0（支持语义检索）和ontology（支持实体关系与结构化查询）。
- 处理完成后归档至`state/memevo/processed_fusion_write.jsonl`。
- 该机制将已压缩为可复用原子记忆的内容纳入长期召回层。

**来源锚点**：knowledge:D02-Memory系统使用指南

### 四、召回接口的稳定边界

Memory系统对外暴露的召回接口遵循OpenClaw公开稳定接口规范，与内部实现细节解耦。

- 稳定召回接口包括：`MEMORY.md`、`memory_search`、`memory_get`、DREAMS.md（只读）。
- 外部调用方不依赖任意内部实现细节。
- 系统设计强调接口稳定性与实现灵活性的分离。

**来源锚点**：knowledge:D02-Memory系统使用指南

## 来源锚点

- [S1] `macraw/ai/knowledge-d02-memory系统使用指南` (knowledge d02 memory系统使用指南) — `macraw/ai/knowledge-d02-memory系统使用指南.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d02-memory系统使用指南` (knowledge d02 memory系统使用指南)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-d02-memory系统使用指南` (knowledge d02 memory系统使用指南)）
- 2026-04-02 — Updated: 2026-04-23T01:03:02.417Z（来源：[S1] `macraw/ai/knowledge-d02-memory系统使用指南` (knowledge d02 memory系统使用指南)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
