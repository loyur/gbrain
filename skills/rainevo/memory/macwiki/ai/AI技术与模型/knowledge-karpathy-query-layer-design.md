---
title: "knowledge karpathy query layer design"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:53:34+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25135.93,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6095.45, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-karpathy-query-layer-design.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-karpathy-query-layer-design"
ingestedAt: "2026-04-23 01:04:15.684000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-karpathy-query-layer-design.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:15.684000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge karpathy query layer design

## 摘要

本方案旨在解决 Karpathy LLM Wiki 方法论中“知识在编译时积累，查询时直接复用”原则未能落地的问题。当前系统存在核心差距：编译后的知识库（`compiled/`目录）未被接入查询链路，导致查询时 LLM 绕过结构化知识而直接依赖原始素材或语义搜索。方案提出构建一个独立的 Query 层，作为现有 `fusion_recall` 机制的补充，通过强制优先读取编译版知识索引（`index.md`）和文档，为知识性查询提供一条结构化、确定性的快速通道。该设计强调编译知识库与语义召回系统的互补性，而非替代关系。

## 关键信息

### 1. 核心问题：编译知识库与查询链路脱节

- **核心观点**：当前系统架构下，编译生成的结构化知识库（compiled wiki）处于查询盲区，未被任何现有查询机制消费，违背了“查询时直接复用”的方法论原则。
- **支撑论据**：分析指出，所有现有查询入口（`memory_search`、`fusion_recall`、`auto_recall_executor.py`、`memory_get`）均不读取 `wiki/compiled/` 目录下的内容。编译知识库仅作为“知识制品仓库”在编译流程中被写入，却从未在回答用户问题时被主动查询，形成了积累与使用之间的断层。
- **参考来源**：`knowledge:Karpathy-Query-Layer-Design` 中明确指出“compiled wiki 没有被接入查询链路”，并列举了各查询入口的机制与目标，证实了编译内容的缺席。

### 2. 解决方案：构建互补的 Query 层

- **核心观点**：提出的 Query 层设计不旨在取代现有的 `fusion_recall` 语义搜索系统，而是在其之上增加一个优先使用编译知识的“快速通道”，实现两种知识获取方式的优势互补。
- **支撑论据**：方案对 `fusion_recall` 和 `compiled wiki` 的能力进行了清晰划分：前者擅长模糊语义搜索、跨文档联想和原子记忆召回；后者擅长提供结构化知识浏览、已编译专题的确定性答案以及高质量综合视图。Query 层的核心原则是“先查 compiled wiki 获取确定性答案，再按需用 fusion_recall 补充”。
- **参考来源**：`knowledge:Karpathy-Query-Layer-Design` 在“3.1 核心原则”和“3.2 Query 流程”中阐述了这一互补架构的设计思想。

### 3. 实施基础与路径

- **核心观点**：实施 Query 层所需的基础设施已部分存在，关键在于调整查询路由逻辑，强制知识性查询优先访问编译知识库。
- **支撑论据**：首先，OpenClaw 的 `memory_search` 工具已支持 `corpus=wiki` 参数，能够搜索已注册的编译 wiki 补充内容，表明底层检索能力已就绪。其次，方案规划了一个五步查询流程，其核心步骤包括：1) 判断是否为知识性查询；2) 读取对应领域（如 AI、金融）的 `index.md` 导航文件；3) 根据索引定位并读取具体的编译文档。这需要系统在查询路由层面增加对知识性问题的识别和指向编译库的强制跳转。
- **参考来源**：`knowledge:Karpathy-Query-Layer-Design` 在“2.2 `memory_search` 的 `corpus` 参数”和“3.2 Query 流程”中提到了现有技术基础和初步的流程设计。

> [!gap] 素材中 Query 流程只展示到 Step 2，后续步骤（如读取具体编译文档、与 `fusion_recall` 的协作细节、结果合成等）的完整设计未在提供的内容中体现。此外，方案中提到的“判断是否为知识性查询”的标准尚未明确，需要进一步定义具体的规则或分类器。

## 来源锚点

- [S1] `macraw/ai/knowledge-karpathy-query-layer-design` (knowledge karpathy query layer design) — `macraw/ai/knowledge-karpathy-query-layer-design.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — "design:2026-04-18:query-layer"（来源：[S1] `macraw/ai/knowledge-karpathy-query-layer-design` (knowledge karpathy query layer design)）
- 2026-04-02 — Updated: 2026-04-23T01:04:15.684Z（来源：[S1] `macraw/ai/knowledge-karpathy-query-layer-design` (knowledge karpathy query layer design)）
- 2026-04-02 — created: 2026-04-21（来源：[S1] `macraw/ai/knowledge-karpathy-query-layer-design` (knowledge karpathy query layer design)）
- 2026-04-02 — updated: 2026-04-21（来源：[S1] `macraw/ai/knowledge-karpathy-query-layer-design` (knowledge karpathy query layer design)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
