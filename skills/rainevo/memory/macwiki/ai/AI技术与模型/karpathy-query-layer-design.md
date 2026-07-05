---
title: "Karpathy Query Layer Design"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:50:48+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25141.23,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          8407.79, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/karpathy-query-layer-design.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.karpathy-query-layer-design"
ingestedAt: "2026-04-23 01:01:16.232000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/Karpathy-Query-Layer-Design.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:01:16.232000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Karpathy Query Layer Design

## 摘要

本方案基于 Karpathy LLM Wiki 方法论（“知识在编译时积累，查询时直接复用”），为卧龙系统设计了一层 Wiki Query 快速通道。当前系统的 compiled wiki（AI 25 篇、Finance 23 篇）虽已编译但从未被查询链路消费，fusion_recall 和 memory_search 均不读 compiled/ 目录。方案提出在 Recall Gate 三层屏障（L1 核心层、L2 领域层、L3 深度层）之前增加 L0 Wiki 快速通道层，知识性查询先读对应 domain 的 index.md 定位 compiled 页面获取确定性答案，不够时再走 fusion_recall 补充。实现分三个阶段：Phase 0 修复 AI Wiki index.md 空壳问题，Phase 1 在 AGENTS.md §6A 写入 L0 规则，Phase 2 在 memevo SKILL.md 补充 Wiki Query 优先规则。方案强调 Wiki Query 层与 fusion_recall 是互补而非替代关系，不增加新工具，仅用现有 memory_get 即可。

## 关键信息

### 一、核心差距：compiled wiki 处于查询盲区

当前 AI/Finance Wiki 已有 48 篇 compiled 文档，但所有查询入口（memory_search、fusion_recall、auto_recall_executor.py、memory_get）都不读 compiled/ 目录，compiled wiki 形同“知识制品仓库”从未被消费。

**支撑论据**：
- `memory_search` 搜索 `MEMORY.md` + `memory/*.md`，不覆盖 `wiki/compiled/`
- `fusion_recall` 基于 mem0 语义向量 + ontology 图谱，与 compiled wiki 独立
- `memory_search` 的 `corpus=wiki` 参数虽然基础设施已存在，但未被充分利用
- AI Wiki 的 `index.md` 是空壳（仅占位符），进一步阻碍了查询路径

### 二、Query 层五步流程

知识性查询遵循“判断→读 index→定位 compiled→综合回答→write-back”的五步流程，不增加新工具，仅用现有 memory_get。

**流程步骤**：
1. **Step 1**：判断是否为知识性查询（“是什么/为什么/怎么做/规则是什么”等信号触发）
2. **Step 2**：读取对应 domain 的 index.md（AI→ai/index.md，金融→finance/index.md，跨域→两个都读）
3. **Step 3**：从 index.md 链接列表匹配标题/关键词，选取 1~3 篇最相关 compiled 文档
4. **Step 4**：compiled 已覆盖→直接回答引用来源；不够→补充 memory_search/fusion_recall；过时→标注“需验证”
5. **Step 5**（可选）：发现缺口时通过 query_write_back.py 反哺 wiki

### 三、与 fusion_recall 的互补关系

Wiki Query 层提供结构化确定性知识的快速通道，fusion_recall 提供语义模糊搜索的深度补充，两者互补而非替代。

**互补规则**：
- **Wiki 优先**：compiled 已有内容直接用，不重复走 fusion_recall
- **Recall 补充**：compiled 未覆盖或需要更多上下文时再走 fusion_recall
- **不重复**：避免对同一问题同时消费 compiled 和 raw 中的同一信息
- **Write-back 反哺**：查询中发现的缺口通过 query_write_back.py 反哺到 wiki，逐步提高 compiled 覆盖率

### 四、L0 Recall Gate 层级设计

在现有 Recall Gate 三层屏障（L1 核心层→L2 领域层→L3 深度层）之前增加 L0 Wiki 快速通道，形成四层查询架构。

**层级结构**：
- **L0（Wiki 快速通道）**：读对应 domain 的 index.md → 定位 compiled 页 → 综合回答
- **L1（核心）**：MEMORY.md 铁律
- **L2（领域）**：当前 Skill 的 SKILL.md
- **L3（深度）**：fusion_recall + .learnings/* + compiled wiki

**触发条件**：知识性查询先走 L0；操作类任务跳过 L0 直接走 L1→L2→L3

### 五、关键设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 独立系统 vs fusion_recall 的一部分 | 独立快速通道 | compiled wiki 提供确定性结构化知识，fusion_recall 提供语义模糊搜索，解决不同问题 |
| 触发方式 | 基于规则判断（非独立工具） | 避免增加新工具复杂度，LLM 在现有工具链中按规则执行即可 |
| 是否需要新脚本 | 不需要 | memory_get 读 index.md + compiled 文件即可 |
| AI index.md 空壳 | 需立即修复 | 否则 L0 层对 AI 知识域无效 |

## 来源锚点

- [S1] `macraw/ai/karpathy-query-layer-design` (Karpathy Query Layer Design) — `macraw/ai/karpathy-query-layer-design.md` — 原始分类：AI技术与模型

## 板块归类

- **板块**：AI技术与模型
- **子领域**：知识管理 / 系统架构设计

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/karpathy-query-layer-design` (Karpathy Query Layer Design)）
- 2026-04-01 — source_memory_id: "design:2026-04-18:query-layer"（来源：[S1] `macraw/ai/karpathy-query-layer-design` (Karpathy Query Layer Design)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/karpathy-query-layer-design` (Karpathy Query Layer Design)）
- 2026-04-02 — Updated: 2026-04-23T01:01:16.232Z（来源：[S1] `macraw/ai/karpathy-query-layer-design` (Karpathy Query Layer Design)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
