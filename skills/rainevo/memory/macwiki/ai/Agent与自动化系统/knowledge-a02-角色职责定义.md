---
title: "knowledge a02 角色职责定义"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources: []
provenance: {"compiled_at": "2026-06-30T03:57:15+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25173.22,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          5897.66, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-a02-角色职责定义.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-a02-角色职责定义"
ingestedAt: "2026-04-23 01:01:36.018000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-a02-角色职责定义.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:01:36.018000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge a02 角色职责定义

## 摘要

卧龙系统通过 AGENTS.md 将人工智能工作流程划分为四个固定角色，形成分工明确、相互协作的运作体系。卧龙作为主会话入口承担决策与路由职能，项羽负责非代码执行任务，张良专注于复杂编程代码实现，白起则负责审核把关与定点研究。该体系的核心纪律在于“不串位”，即每个角色严格遵循职责边界，不越界执行其他角色的任务。这种角色划分旨在通过专业化分工提高系统效率，避免因职责混乱导致的返工、失焦或审查失效问题。

## 关键信息

### 一、四角色定位与分工体系

卧龙系统的角色划分体现了专业化分工的设计原则。根据 AGENTS.md 的定义，系统设置四个固定角色，每个角色拥有明确的定位：

- **卧龙**：主会话与问题路由器，负责快速响应问答并进行任务路由。
- **项羽**：统一执行者，承接各类非代码执行任务。
- **张良**：专门负责复杂编程代码执行。
- **白起**：承担高质量审查与定点研究职能。

四个角色的设置形成了从路由到执行再到审核的完整闭环，每个环节都有对应的专业角色负责。

> **支撑论据**：素材明确指出“AGENTS.md 将卧龙系统划分为 4 个固定角色，每个角色都有明确职责、适用任务和禁止事项”，并通过定位、职责、不做什么三个维度详细界定每个角色的工作范围。

### 二、角色边界约束机制

系统通过“不串位”原则强化角色边界约束。每个角色的不可做事项明确划定了行为红线：

- **卧龙**：不亲自执行任何任务、不写代码。
- **项羽**：不自行承接复杂编程代码任务、不做高质量审查。
- **张良**：不承接研究审核任务、不承接 cron 和简单长链任务。
- **白起**：不自行实现代码功能、不承接通用执行任务。

这种双向约束既防止了角色越权，也确保了任务分配的合理性。边界约束的具体化使得系统运作有章可循，减少了职责模糊带来的沟通成本。

> **支撑论据**：角色边界总表以表格形式清晰列出每个角色的“可做事项”与“不可做事项”，提供了可操作的执行依据。

### 三、任务分类与角色映射机制

卧龙作为任务路由的核心节点，承担判断任务类型并将其派发至合适角色的关键职能。系统将任务划分为四大类别：

1. **执行类**：由项羽承接。
2. **简单长链**：由项羽承接。
3. **复杂编程代码**：归口张良。
4. **高质量审查/定点研究**：由白起负责。

这种分类映射机制确保了任务与执行能力的匹配，是实现专业化分工的技术基础。任务完成后统一由卧龙收口，形成闭环管理。

> **支撑论据**：卧龙职责明确包含“判断任务属于执行类、简单长链、复杂编程代码，还是高质量审查/定点研究”及“将任务派发到对应角色”。

### 四、专业化分工的系统效益

角色分工体系的根本目标在于通过专业化实现系统效益最大化：

- 张良的职责定义强调“只负责复杂编程代码任务”，体现了专精化的工作思路。
- 白起的职责包含“对张良的代码提出批评意见”，则体现了专业审查的必要性。
- 项羽对执行类任务需“补充边界、验证点、回滚点”，反映出对任务完整性的要求。

这种分工使每个角色能够在其专业领域深耕，避免精力分散和多任务切换带来的效率损失。

> **支撑论据**：素材明确指出“这套职责定义保证了角色分工稳定，避免因为串位而导致返工、失焦或审查失效”，直接点明了专业化分工的核心价值。

## 来源锚点

- [S1] `macraw/ai/knowledge-a02-角色职责定义` (knowledge a02 角色职责定义) — `macraw/ai/knowledge-a02-角色职责定义.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a02-角色职责定义` (knowledge a02 角色职责定义)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-a02-角色职责定义` (knowledge a02 角色职责定义)）
- 2026-04-02 — Updated: 2026-04-23T01:01:36.018Z（来源：[S1] `macraw/ai/knowledge-a02-角色职责定义` (knowledge a02 角色职责定义)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
