---
title: "knowledge e02 记忆分层写入规则"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:50:47+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25141.3, "model": "glm-4.7",
        "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 6947.06, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-e02-记忆分层写入规则.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-e02-记忆分层写入规则"
ingestedAt: "2026-04-23 01:03:28.987000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-e02-记忆分层写入规则.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:03:28.987000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge e02 记忆分层写入规则

## 摘要

`memevo` 系统采用分层写入架构管理信息资产，将写入目标划分为四个层级：即时原始层（memory/*.md）、长期原子记忆层（fusion queue + fusion_write）、全局制度层（MEMORY.md）以及知识制品层（wiki编译链路）。核心原则是"先落账，再提纯"——原始材料先进入即时层，经过验证和提炼后再晋升到长期层。全系统以 `state/memevo/pending_fusion_write.jsonl` 作为唯一的 pending queue，确保所有长期原子记忆的写入都经过规范的候选、审批、写入流程。

## 关键信息

### 1. 分层写入架构的设计逻辑

记忆分层写入规则体现了信息生命周期管理思想。系统根据内容的性质将其路由到不同的存储层级，而非统一归并：
- **原始过程性材料**（如当日工作记录、排障经过）留在即时层供 Dreaming 回放使用
- **经过验证的原子结论、可复用规则**晋升到长期层
- **经过多次验证、具备全局稳定性的制度性内容**才进入 MEMORY.md

这种渐进式写入策略避免了信息的过早凝固，同时确保高价值知识得到适当沉淀。

### 2. 即时原始层（memory/*.md）的适用场景

`memory/*.md` 是默认写入目标，适用于尚未经过提炼的原始材料，包括：
- 当天工作记录、调研过程、排障经过
- 需要保留完整上下文的原始素材
- 尚未确认的发现

该层级的核心功能是"先落账"，确保信息不遗漏，为后续提炼提供原材料。判断依据是内容的原始性质而非文件名后缀。

### 3. 长期原子记忆的双写机制

当内容满足以下条件时，应进入长期原子记忆层：
- 已确认的结论或决策
- 可复用规则/流程/SOP
- 高价值事实（如关键路径、依赖、限制）
- 失败归因与风险模式
- 复盘结论

这些内容不能直接旁路写入，必须经过三步流程：
1. 调用 `enqueue_fusion_candidate()` 将内容加入候选队列
2. 写入 `state/memevo/pending_fusion_write.jsonl`（作为唯一 canonical pending queue）
3. 执行 `fusion_write` 完成实际写入

这一设计确保了长期记忆的写入经过审慎评估。

### 4. MEMORY.md 的写入边界

`MEMORY.md` 仅适合记录全局稳定规则，包括：
- 用户长期偏好、角色分工铁律
- 明确红线
- 多次验证后仍成立的工作流共识
- 不应频繁变化的基础架构口径

以下内容不应写入 MEMORY.md：
- 一次性 bug 处理过程、单日排障细节
- 临时脚本结果、未验证结论
- 更适合放进 wiki 的专题知识

清晰的边界定义防止了核心文档的膨胀与稀释。

### 5. Wiki 编译链路的定位

当内容需要形成可浏览的知识页而非单条长期记忆时，应走 wiki 流程。Wiki 页面内容进入 `review/`、`raw/`、`compiled/` 三个子目录，服务于知识制品的编译。Wiki 流程与长期原子记忆写入是两条独立的路径：
- **Wiki 流程**：面向知识的可读性与可发现性
- **Fusion 流程**：面向知识的复用性与制度化

### 6. 四问判断法的实践应用

系统提供了一个四问快速判断工具：
1. **原始过程还是长期结论？** 原始写 memory/*.md，长期结论进 fusion queue
2. **局部知识还是全局规则？** 局部知识进 wiki，全局规则更新 MEMORY.md
3. **短期回放材料还是长期资产？** 短期留给 Dreaming 与 memory/*.md，长期资产进入 canonical pending queue
4. **规则摘要还是知识页面？** 摘要进 MEMORY.md，页面走 wiki 链路

这一判断法为日常使用提供了可操作的决策框架。

## 来源锚点

- [S1] `macraw/ai/knowledge-e02-记忆分层写入规则` (knowledge e02 记忆分层写入规则) — `macraw/ai/knowledge-e02-记忆分层写入规则.md` — 原始分类：AI技术与模型

## 板块归类

- AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e02-记忆分层写入规则` (knowledge e02 记忆分层写入规则)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-e02-记忆分层写入规则` (knowledge e02 记忆分层写入规则)）
- 2026-04-02 — Updated: 2026-04-23T01:03:28.987Z（来源：[S1] `macraw/ai/knowledge-e02-记忆分层写入规则` (knowledge e02 记忆分层写入规则)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
