---
title: "Wiki Query 层设计方案——Karpathy LLM Wiki 方法论落地"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources:
  - "karpathy:llm-wiki-methodology"
  - "memevo:SKILL.md"
  - "wiki:finance/index.md"
  - "wiki:ai/index.md"
provenance: {"compiled_at": "2026-06-30T05:13:44+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: HTTP 429: {\"error\"\
          : \"HTTP 429\", \"detail\": \"{\\\"type\\\":\\\"error\\\",\\\"error\\\"\
          :{\\\"type\\\":\\\"rate_limit_error\\\",\\\"code\\\":\\\"1302\\\",\\\"message\\\
          \":\\\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131336a0ba603a268e4203]\\\"\
          },\\\"request_id\\\":\\\"20260630131336a0ba603a268e4203\\\"}\"}", "latency_ms": 
          648.49, "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "",
        "latency_ms": 8756.49, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/memory-system/Karpathy-Query-Layer-Design.md",
  "workflow": "wiki_manager.compile"}
created: "2026-04-18"
updated: "2026-06-30"
status: "archive"
confidence: "high"
generated_by: "xiangyu"
source_memory_ids:
  - "design:2026-04-18:query-layer"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Wiki Query 层设计方案——Karpathy LLM Wiki 方法论落地

## 摘要

本文档提出并设计了 Wiki Query 层，旨在解决当前系统中 compiled wiki（编译知识库）未被查询链路消费的问题。核心思路是在现有 fusion_recall 语义搜索之上，增加一层基于 compiled wiki 的结构化知识快速通道。查询时优先读取对应 domain 的 `index.md` 导航文件，定位并读取最相关的 compiled 文档，再决定是否需要补充语义搜索。该设计遵循 Karpathy LLM Wiki 方法论中“知识在编译时积累，查询时直接复用”的原则。

## 关键信息

### 1. 问题现状：compiled wiki 处于查询盲区

- **当前系统**：Finance Wiki 有 23 篇编译文档，`index.md` 结构清晰；AI Wiki 有 25 篇编译文档，但 `index.md` 内容为空（仅占位符）。
- **核心差距**：所有现有查询入口（`memory_search`、`fusion_recall`、`auto_recall_executor`、`memory_get`）均不读取 `wiki/compiled/` 目录。compiled wiki 仅在编译流程中被写入，从未在查询路径中被消费。
- **基础设施已存在**：`memory_search` 工具支持 `corpus=wiki` 参数，可搜索已注册的 compiled-wiki supplements，但未被充分利用。

### 2. 设计方案：Wiki Query 层作为快速通道

- **核心原则**：Wiki Query 层不替代 fusion_recall，而是在其之上增加一层结构化知识快速通道。两者互补——compiled wiki 提供确定性结构化知识，fusion_recall 提供语义模糊搜索。
- **查询流程（5 步）**：
    1. 判断是否为知识性查询（非知识性则走正常任务路由）。
    2. 读取对应 domain 的 `index.md`（AI 知识→`wiki/ai/index.md`，金融知识→`wiki/finance/index.md`，跨域或无法判断则两个都读）。
    3. 从 `index.md` 的链接列表中定位 1~3 篇最相关的 `compiled/` 文档，读取其摘要和关键信息。
    4. 综合回答：compiled 已覆盖则直接引用回答；不够则补充 `memory_search` 或 `fusion_recall`；过时则标注“需验证”。
    5. （可选）若发现 compiled 缺失/过时/有新知识，通过 `query_write_back.py` 提交，进入 review/→raw/→compiled/ 流程。
- **触发条件（知识性查询判定）**：包含“是什么/为什么/怎么做”等显式知识问题；提到 wiki 中已有专题的关键词；询问角色分工/流程/SOP；询问历史决策/经验；金融知识问题。操作类任务（执行指令、代码实现、临时操作）不触发。

### 3. 与 fusion_recall 的协同关系

- **Wiki 优先**：如果 compiled wiki 已有相关内容，直接用，不重复走 fusion_recall。
- **Recall 补充**：compiled 未覆盖或需要更多上下文时，再走 fusion_recall。
- **不重复**：避免对同一问题同时消费 compiled wiki 和 raw sources 中的同一信息。
- **Write-back 反哺**：查询中发现的知识缺口通过 `query_write_back.py` 反哺到 wiki，逐步提高 compiled 覆盖率。

### 4. 实现路径与验收状态

- **Phase 0（立即修复，0 工作量，规则层）**：修复 AI Wiki `index.md` 空壳问题；在 AGENTS.md §6A 中增加 L0 Wiki Query 层；在 memevo SKILL.md 中补充 Wiki Query 优先规则。
- **Phase 1（规则写入，文档层）**：在 AGENTS.md §6A 中定义新的 Recall Gate 层级：L0（Wiki 快速通道）→ L1（MEMORY.md 铁律）→ L2（当前 Skill 的 SKILL.md）→ L3（fusion_recall + .learnings/* + compiled wiki）。
- **Phase 2（memevo SKILL.md 补充）**：明确知识性查询必须先读 compiled wiki，不够时再走 fusion_recall，发现缺口时触发 query write-back。
- **Phase 3（自动 index 维护，后续可选）**：在 wiki compile 流程中自动更新 `index.md` 的 compiled 链接列表。
- **验收状态**：调研完成（确认覆盖度、机制、入口），设计方案已产出。待执行项：修复 AI Wiki `index.md`、更新 AGENTS.md、更新 memevo SKILL.md。

## 来源锚点

- [S1] `macraw/ai/memory-system/Karpathy-Query-Layer-Design` (Wiki Query 层设计方案——Karpathy LLM Wiki 方法论落地) — `macraw/ai/memory-system/Karpathy-Query-Layer-Design.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
