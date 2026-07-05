---
title: 分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:16:36+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25230.84
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 11655.22
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/wechat-ai-wiki-2026-04-17.md
  workflow: wiki_manager.compile
created: '2026-04-17'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source: PaperAgent公众号 (https://mp.weixin.qq.com/s/yPlAxrDxsNxgWKBf8MN94Q)
source_memory_id: knowledge:autoharness-opendev-papers-2026-04-17
summary: Harness是AI Agent运行时的控制层骨架，负责工具调度、上下文管理、安全强制和状态持久化。谷歌DeepMind提出AutoHarness，用Gemini-2.5-Flash自动综合代码Harness，使小模型超越大模型；OpenDev提出终端原生AI编程Agent的系统架构，强调Scaffolding（初始化构建）与Harness（运行时编排）的明确区分。Harness层而非模型层正成为Agent系统的核心竞争点和性能约束。
tags:
- AI-Agent
- Harness-Engineering
- Scaffolding
- Google-DeepMind
- Terminal-Agent
- Context-Engineering
- Code-Synthesis
- arxiv-2026
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent

## 摘要

本文编译了两篇关于 Agent Harness（运行时编排层）的最新论文。第一篇为 Google DeepMind 的 AutoHarness，提出利用 LLM 自动综合代码级 Harness，无需人工编写，在 145 个游戏上实现 100% 合法动作成功率。第二篇为 OpenDev，首个全面的开源终端原生交互式编程 Agent 技术报告，详细阐述了其复合 AI 系统架构、扩展 ReAct 执行流水线、五层安全架构及上下文工程等核心设计。两篇论文共同定义了 Harness 作为 Agent 运行时编排层的核心职责，并指出 2026 年是 Agent Harness 元年。

## 关键信息

### 1. Harness 概念与核心价值

- **定义**：Harness（套索/驾驭层）是围绕 LLM Agent 的运行时编排层，区别于 Scaffolding（初始化构建阶段）。Scaffolding 负责组装 Agent（如 system prompt、tool schemas），发生在第一条 prompt 之前；Harness 负责运行时编排（工具调度、上下文压缩、安全强制、状态持久化），发生在每次推理循环中。
- **核心价值**：解决“动作适用性”（Action Applicability）问题，即知道在当前状态下哪些动作是合法的。例如，在 Kaggle GameArena 国际象棋比赛中，**78% 的 Gemini-2.5-Flash 失败源于非法移动**，而非战略失误。
- **性能影响**：在不换模型的情况下，改变 Harness 可带来 10×（coding）、+26%（TerminalBench）、+4.7pp（math reasoning）的提升。Harness 质量比模型大小更关键。

### 2. AutoHarness：自动综合代码 Harness

- **来源**：Google DeepMind，arXiv: 2603.03329
- **方法**：Code-as-Harness + 树搜索。流程为：环境反馈 → Thompson采样选择节点 → LLM作为mutation算子生成代码改进 → 迭代精炼。
- **三种 Harness 形态**：
    1.  **Harness-as-Action-Filter**：调用 LLM 生成候选动作集，再用 LLM 排序。
    2.  **Harness-as-Action-Verifier**：先用 LLM 生成动作，验证合法性，不合法则拒绝重试。
    3.  **Harness-as-Policy**（极端）：整个策略用代码写成，**推理时无需 LLM 调用**。
- **实验结果**：
    - 在 145 个 TextArena 游戏上达到 **100% 合法动作成功率**。
    - 在 16 个 1-player 游戏中，Gemini-2.5-Flash + Harness 超越 Gemini-2.5-Pro。
    - **Harness-as-Policy** 在 16 个 1-player 游戏中超越 Gemini-2.5-Pro 和 GPT-5.2-High。
    - 用更小的模型合成自定义 Harness，比直接用更大模型更便宜、效果更好。
- **核心知识提炼**：
    - 自动综合 > 人工设计：树搜索 + LLM 迭代精炼可以自动发现比人工更优的 Harness。
    - Code-as-Policy 消除了推理时对 LLM 的依赖。
    - 小模型 + 好 Harness 可以超越大模型。
    - Harness 需要随环境动态演化，固定的手写 Harness 无法泛化到新任务。

### 3. OpenDev：终端原生 AI 编程 Agent 系统架构

- **来源**：开源项目，arXiv: 2603.05344
- **背景**：AI 编程助手正从复杂 IDE 插件转向纯命令行界面（CLI-native）。Claude Code 开创了这一范式。
- **三大工程挑战**：
    1.  有限上下文窗口管理。
    2.  破坏性操作防护（Agent 可执行任意 shell 命令）。
    3.  能力扩展（不压垮 Agent 的 prompt 预算）。
- **五大贡献（OpenDev 架构）**：
    1.  **复合 AI 系统架构（Per-Workflow LLM 配置）**：Session → Agent → Workflow → LLM 四层体系，每个认知 Workflow 独立绑定 LLM，支持成本/延迟/能力的细粒度权衡。
    2.  **扩展 ReAct 执行流水线**：每个 Turn 包含上下文压缩、Thinking 阶段、Self-Critique 阶段、Reason-Act-Execute-Observe 标准循环。
    3.  **长期行为引导**：事件驱动系统提醒（在决策点注入定向引导）和条件 Prompt 组合（模块化指令仅在上下文相关时加载）。
    4.  **五层安全架构（纵深防御）**：
        - Layer 1: Prompt级 guardrails
        - Layer 2: Schema级工具门控（双Agent分离）
        - Layer 3: 运行时审批系统 + 持久化权限
        - Layer 4: 工具级验证
        - Layer 5: 用户自定义生命周期钩子
        每层独立运作，单层故障不影响其余四层。
    5.  **上下文工程作为一等公民**：自适应上下文压缩、事件驱动系统提醒、经验驱动记忆管道（跨会话累积项目知识）。
- **四层系统架构**：
    1.  Entry & UI 层：CLI解析 + 四个共享管理器。
    2.  Agent 层：5个专业模型角色，MainAgent 统一入口。
    3.  Tool & Context 层：ToolRegistry + MCP懒发现，Context Engineering 四子系统。
    4.  Persistence 层：配置/会话/模型能力/操作日志持久化。
- **核心知识提炼**：
    - Scaffolding ≠ Harness。
    - 复合 AI 系统 > 单体 LLM。
    - 上下文压缩必须进入推理循环，而非仅在 context window 耗尽后被动压缩。
    - 五层安全是终端 Agent 的必要条件。
    - 渐进降级原则：系统应在资源耗尽时优雅降级。

### 4. Harness 与其他概念的对比

| 概念 | 范围 | 说明 |
|------|------|------|
| Prompt Engineering | 单次调用 | 决定单次 LLM 调用质量 |
| Context Engineering | 单次调用上下文 | 为单次调用设计 prompt 和检索内容 |
| Scaffolding | 构建时 | Agent 初始化组装 |
| **Harness** | **运行时** | **跨多步、多轮次、多工具的编排层** |
| Memory | 跨会话 | 持久化知识积累 |

### 5. 关键趋势

- **2026 年是 Agent Harness 元年**：Anthropic、OpenAI、Microsoft、Sequoia 等都在投资 Harness 层基础设施。
- **自然语言 Harness 正在兴起**：NLAH 将 Harness 逻辑外部化为可移植的自然语言 artifact。
- **自动化 Harness 综合是未来方向**：AutoHarness 证明可以无需人工设计 Harness。

## 来源锚点

- [S1] `macraw/ai/memory-system/wechat-ai-wiki-2026-04-17` (分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent) — `macraw/ai/memory-system/wechat-ai-wiki-2026-04-17.md` — 原始分类：记忆系统

## 板块归类

- **记忆系统**：本文聚焦于 Agent 运行时编排层（Harness）的设计与实现，属于 Agent 运行经验与系统架构的沉淀。其中 OpenDev 的“经验驱动记忆管道”和“跨会话累积项目知识”直接关联记忆系统。本文内容应迁入 **08-Agent运行经验** 板块。

## 时间线

### 自动提取时间线

- 2026-02-01 — **提交时间**：2026年2月10日（来源：[S1] `macraw/ai/memory-system/wechat-ai-wiki-2026-04-17` (分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent)）
- 2026-03-05 — **提交时间**：2026年3月5日（来源：[S1] `macraw/ai/memory-system/wechat-ai-wiki-2026-04-17` (分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent)）
- 2026-04-01 — > 来源：PaperAgent 微信公众号（2026-04-17）（来源：[S1] `macraw/ai/memory-system/wechat-ai-wiki-2026-04-17` (分享2篇最新Harness论文：谷歌AutoHarness与终端原生AI编程Agent)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

