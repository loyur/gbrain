---
title: Agent设计模式读书笔记 - 摘要
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:14:53+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][2026063013144948f20a1ec557497b]\"},\"request_id\":\"2026063013144948f20a1ec557497b\"}"}'
    latency_ms: 1125.74
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 4285.16
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/agent-design-patterns-2026-05-07.md
  workflow: wiki_manager.compile
created: '2026-05-10'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source: reading/compiled/科技前沿/reading-websearch-Agent设计模式-2026-05-07.md
subdomain: reading_notes
tags:
- ai
- agent
- design-patterns
- reading
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Agent设计模式读书笔记 - 摘要

## 摘要
本书揭示了从“确定性软件”到“概率性智能”的范式跃迁，提供了21个可复用的Agent设计模式。核心公式为 **Agent = LLM + 规划 + 工具 + 记忆 + 反馈循环**，并围绕五大核心模块（规划、工具使用、记忆、反思、执行循环）展开。书中总结了ReAct、Plan-and-Execute、Reflection、Multi-Agent等经典设计模式，以及五大关键原则（简单优先、可控性、可观测性、成本意识、鲁棒性）。

## 关键信息

### 1. 核心公式与五大模块
- **核心公式**：Agent = LLM + 规划 + 工具 + 记忆 + 反馈循环
- **五大核心模块**：
  - **规划**：任务拆解与路径规划
  - **工具使用**：调用外部能力（API、搜索、代码执行）
  - **记忆**：短期上下文 + 长期知识存储
  - **反思**：自我评估与修正
  - **执行循环**：类OODA Loop的迭代执行

### 2. 经典设计模式
- **ReAct（推理+行动）**：思考与行动交替，灵活但成本高、易发散
- **Plan-and-Execute（先规划后执行）**：生成完整计划后逐步执行，稳定可控
- **Reflection（反思模式）**：生成→评估→修正，提升输出质量
- **Multi-Agent（多Agent协作）**：不同角色分工协作

### 3. 五大关键原则
1. **简单优先**：能不用Agent就不用，单次prompt优先
2. **可控性**：限制步骤和工具调用次数
3. **可观测性**：完整日志记录
4. **成本意识**：控制Token和API消耗
5. **鲁棒性**：防止无限循环、处理错误

### 4. 范式跃迁与系统启示
- **范式跃迁意义**：从“确定性结构”向“概率性智能”演进。核心转变：从“单次调用”转向“可循环、可规划、可协作的系统”。
- **对我们系统的启示**：
  - 当前多Agent（卧龙+项羽+张良+白起+张居正）本质上就是Multi-Agent模式的实践
  - 反思（Reflection）模式在白起复核回路中有对应实现
  - 可观测性方面，当前日志体系还有优化空间
  - Plan-and-Execute 更适合复杂长链任务

## 来源锚点

- [S1] `macraw/ai/memory-system/agent-design-patterns-2026-05-07` (Agent设计模式读书笔记 - 摘要) — `macraw/ai/memory-system/agent-design-patterns-2026-05-07.md` — 原始分类：记忆系统

## 板块归类
- 记忆系统

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

