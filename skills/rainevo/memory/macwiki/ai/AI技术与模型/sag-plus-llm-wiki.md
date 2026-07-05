---
title: "SAG+LLM Wiki：最强知识库方法论"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"author": "公众号 (未具名)", "compiled_at": "2026-07-03T05:20:52+00:00", "date": "2026-06-30T00:00:00.000Z",
  "final_compile": "llm", "final_compiler_role": "wiki_manager_llm", "llm_attempts": [
     {"error": "local provider failed; falling back: RemoteDisconnected: Remote end
          closed connection without response", "latency_ms": 25153.04, "model": "glm-4.7",
        "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 7718.08, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/sag-plus-llm-wiki.md",
  "source": "微信公众号", "url": "https://mp.weixin.qq.com/s/cpv8FOCZ02UhiMuyyu3EkA", "workflow": "wiki_manager.compile"}
created: "2026-07-03"
updated: "2026-07-03"
status: "draft"
confidence: "medium"
generated_by: "wiki_manager"
ingested_at: "2026-06-30T13:07:16.243Z"
ingested_via: "mcp:put_page"
source_kind: "mcp:put_page"
tags:
  - "知识库"
  - "知识管理"
  - "组织记忆"
  - "LLM-Wiki"
  - "RAG"
  - "SAG"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# SAG+LLM Wiki：最强知识库方法论

## 摘要

本文介绍了一种将 **SAG (SQL-RAG)** 与 **LLM Wiki** 相结合的知识库方法论，旨在解决企业组织记忆（organizational memory）缺失的问题。该方法论适用于数据密集型企业的指标问答、数据溯源、字段起源、异常复盘、会议记忆等场景。SAG 作为轻量深度召回器，通过动态 SQL 查询构建局部关系链；LLM Wiki 作为长期知识维护者，采用“入库时整理”的三层结构。两者互补形成知识生命周期闭环。

## 关键信息

### 1. 核心问题：组织记忆缺失

- 文章指出，传统知识库无法有效保留“组织记忆”，即资料之间的关联、原始证据以及被反复验证过的理解。
- 一个好的知识库应具备：知道资料在哪、知道资料之间如何关联、保留原始证据、沉淀被验证过的理解。

### 2. SAG：侦察兵 — 轻量深度召回器

- **核心机制**：不预先构建全局知识图谱，而是从文本块中提取**事件**和**实体**，存入 SQL 表（`event`、`entity`、`event_entity`）。
- **查询时**：通过 SQL JOIN 动态组装局部关系链，支持增量更新，无需重建全局图。
- **性能声称**（来源为论文，需独立验证）：
    - 在 HotpotQA、2WikiMultiHop、MuSiQue 三个数据集上，9 项 Recall@K 指标中 8 项排名第一。
    - 在 MuSiQue 数据集上，Recall@5 达到 **80.0%**。

### 3. LLM Wiki：修史官 — 长期知识维护者

- **核心转变**：从“问了再检索”变为“入库时就整理”。
- **三层结构**：
    1.  **原始证据层**：PDF、SQL、会议纪要等绝对真实源。
    2.  **Wiki 页面层**：由 LLM 生成和维护的指标、表格、系统、事件等页面。
    3.  **Schema/规则层**：由 LLM 组织、引用和更新的约束。
- **维护循环**：
    1.  新文档到达。
    2.  LLM 识别受影响的 Wiki 页面。
    3.  LLM 更新页面或标记冲突。
    4.  用户查询时，先取 Wiki 页面，如需更详细信息再回溯原始证据。
- **关键原则**：Wiki 页面不能脱离证据，每个判断必须链接回原始来源和更新记录。

### 4. 集成工作流与现有架构关联

- **集成工作流**：SAG 负责深度证据检索，LLM Wiki 负责长期知识维护，两者互补形成知识生命周期闭环。
- **与现有架构的初步关联**（来源为素材内分析）：
    - 素材提及的 gbrain/Rainevo 架构已实现类似 LLM Wiki 的“三层结构”。
    - SAG 的“动态 SQL 超边”概念与现有检索策略可能有互补关系。
    - 文章提出的“知识库受众是 Agent 而非人类”与当前方向一致。

## 来源锚点

- [S1] sag-plus-llm-wiki — `macraw/ai/sag-plus-llm-wiki.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-04 — LLM Wiki 起源：Andrej Karpathy `llm-wiki.md` gist (2026-04-04)（来源：[S1] sag-plus-llm-wiki）
- 2026-06-01 — SAG 论文：Yuchao Wu et al., *SAG: SQL-Retrieval Augmented Generation with Query-Time Dynamic Hyperedges*, arXiv:2606.15971 (2026-06-14)（来源：[S1] sag-plus-llm-wiki）
- 2026-06-03 — > 爬取时间：2026-06-30（来源：[S1] sag-plus-llm-wiki）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
