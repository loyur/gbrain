---
title: "knowledge wechat ai wiki 2026 04 17"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:54:30+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 19934.05, "model": "glm-4.7", "ok": 
          true, "provider": "zai"}], "llm_provider": "zai", "raw_file": "macraw/ai/knowledge-wechat-ai-wiki-2026-04-17.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-wechat-ai-wiki-2026-04-17"
ingestedAt: "2026-04-23 01:04:42.233000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-wechat-ai-wiki-2026-04-17.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:42.233000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge wechat ai wiki 2026 04 17

## 摘要
Harness 是 LLM Agent 的运行时编排层，负责任务执行过程中的工具调度、上下文管理、安全强制与状态持久化，是区别于 Scaffolding（初始化构建）的关键基础设施。谷歌 DeepMind 的 AutoHarness 研究提出通过自动合成代码级 Harness，显著解决了“动作适用性”问题，并证明小模型配合优质 Harness 的性能可超越更大模型。此外，终端原生 AI 编程 Agent 的架构实践也印证了 Harness 在复杂交互式环境中的必要性。

## 关键信息

### 1. Harness 的定义与核心职责
- **概念区分**：Harness 与 Scaffolding 有明确界限。Scaffolding 负责在第一条提示词之前组装 Agent（如系统提示词、工具模式、子代理注册）；而 Harness 在推理循环中工作，负责工具调度、上下文压缩、安全强制和状态持久化。
- **核心价值**：Harness 是决定已训练模型能否在真实长周期任务中安全高效运行的关键层。在不更换模型的情况下，仅改进 Harness 就能带来数量级的性能提升。

### 2. 自动合成 Harness 的方法与优势
- **方法**：AutoHarness 采用“环境反馈 → Thompson 采样选择节点 → LLM 作为变异算子生成代码改进 → 迭代精炼”的流程，通过算法（如树搜索）和 LLM 自动合成代码级 Harness。
- **优势**：自动合成优于人工设计，能够随环境动态演化，解决了固定手写 Harness 无法泛化到新任务的问题。在 145 个 TextArena 游戏上实现了 100% 的合法动作成功率。

### 3. Harness 的形态谱系与性能表现
- **形态分类**：
  1. Harness-as-Action-Filter：生成候选动作集并排序。
  2. Harness-as-Action-Verifier：生成后验证合法性。
  3. Harness-as-Policy：整个策略用代码写成，推理时零 LLM 调用。
- **性能影响**：实验显示，在 16 个单人游戏中，采用 Harness-as-Policy 的 Gemini-2.5-Flash 超越了 Gemini-2.5-Pro 和 GPT-5.2-High。这表明将决策逻辑固化在代码中能以更小计算成本获得更可靠结果。

### 4. 模型规模与 Harness 的权衡
- **性价比分析**：优化 Harness 可能比单纯扩大模型规模更具性价比。用更小模型（如 Gemini-2.5-Flash）合成自定义 Harness，效果比直接使用更大模型（如 Gemini-2.5-Pro）更便宜且更好。
- **结论**：Harness 质量在特定语境下比模型大小更为关键，颠覆了“模型越大越好”的认知。

## 来源锚点

- [S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17) — `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — "knowledge:wechat-ai-wiki-2026-04-17"（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-01 — **参考来源**：`knowledge:wechat-ai-wiki-2026-04-17`（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-01 — Path: `/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-wechat-ai-wiki-2026-04-17.md`（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-01 — `knowledge:wechat-ai-wiki-2026-04-17`（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）
- 2026-04-02 — Updated: 2026-04-23T01:04:42.233Z（来源：[S1] `macraw/ai/knowledge-wechat-ai-wiki-2026-04-17` (knowledge wechat ai wiki 2026 04 17)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
