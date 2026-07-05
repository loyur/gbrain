---
title: "knowledge e03 wiki编译工作流"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:51:19+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25180.62,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          5941.73, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-e03-wiki编译工作流.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-e03-wiki编译工作流"
ingestedAt: "2026-04-23 01:03:35.636000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-e03-wiki编译工作流.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:35.636000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge e03 wiki编译工作流

## 摘要

Wiki编译工作流是memevo系统中知识整理的核心机制，旨在将原始素材和高价值内容转化为可浏览的Markdown页面。该工作流明确区分于旧的weekly distill链路，采用独立的review/raw/compiled边界运行模式。在知识制品编译过程中，系统维护AI与Finance两个领域的独立导航和审校边界，通过标准化的页面schema确保内容的一致性和可追溯性。query write-back机制实现了受控的内容增长，避免直接污染compiled层，体现了知识管理中的分层治理思想。

## 关键信息

### 一、双链路架构与边界管理

**核心观点**：memevo系统通过Dreaming链路与Wiki/inbox链路的分离，实现知识处理的职责区分与边界管理。

**支撑论据**：
- Dreaming/旧weekly distill链路面向MEMORY.md、周级总结和长期规则提炼，处理高层共识与治理摘要
- Wiki/inbox新链路专注于review/raw/compiled的循环，处理知识制品的编译与审校
- 两条链路具有独立的运行边界，不能混用同一概念框架

**参考来源**：knowledge:E03-Wiki编译工作流

### 二、强制边界与工程约束

**核心观点**：Wiki页面必须遵循review/→raw/→compiled的固定边界流动，这一约束具有工程强制性。

**支撑论据**：
- 长期原子记忆需进入enqueue_fusion_candidate()流程
- 知识页面内容必须严格保留在Wiki边界内推进
- 边界隔离确保了知识编译过程的可控性与可审计性

**参考来源**：knowledge:E03-Wiki编译工作流

### 三、标准化页面Schema

**核心观点**：Wiki页面Schema是冻结的标准，至少包含title、type、domain、sources/source_memory_ids等十个字段。

**支撑论据**：
- type字段可取值包括：raw、compiled、index、log、review、entity、concept、procedure
- domain字段限定为：ai、finance、shared三个枚举值
- provenance、created、updated、status、confidence、generated_by等字段确保内容溯源
- Schema的冻结状态表明该标准具有稳定性要求，不允许随意扩展

**参考来源**：knowledge:E03-Wiki编译工作流

### 四、领域隔离的导航结构

**核心观点**：每个domain必须维护独立的索引与日志文件，这是系统级别的强制要求。

**支撑论据**：
- AI领域：index.md与log.md位于wiki/ai/目录
- Finance领域：index.md与log.md位于wiki/finance/目录
- 独立结构支持领域内的导航组织与变更追踪
- 该要求明确标注为“固定要求”，而非建议性质

**参考来源**：knowledge:E03-Wiki编译工作流

### 五、Query Write-back的受控增长机制

**核心观点**：query write-back机制通过CLI工具实现内容提交、审批与晋升的受控流程。

**支撑论据**：
- scripts/query_write_back.py提供完整的CLI接口
- 支持操作：list（列表）、submit（提交）、approve（批准）、reject（拒绝）、promote（晋升）、stats（统计）
- 该机制的设计目的是避免query直接污染compiled层
- 通过审批流程实现内容质量的gatekeeping

**参考来源**：knowledge:E03-Wiki编译工作流

## 来源锚点

- [S1] `macraw/ai/knowledge-e03-wiki编译工作流` (knowledge e03 wiki编译工作流) — `macraw/ai/knowledge-e03-wiki编译工作流.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e03-wiki编译工作流` (knowledge e03 wiki编译工作流)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e03-wiki编译工作流` (knowledge e03 wiki编译工作流)）
- 2026-04-02 — Updated: 2026-04-23T01:03:35.636Z（来源：[S1] `macraw/ai/knowledge-e03-wiki编译工作流` (knowledge e03 wiki编译工作流)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
