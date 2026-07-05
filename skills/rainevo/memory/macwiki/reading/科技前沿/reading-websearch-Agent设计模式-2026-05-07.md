---
title: "《Agent设计模式》读书笔记"
type: "compiled"
domain: "reading"
category: "科技前沿"
sources:
  - "https://book.douban.com/subject/38231086/"
  - "https://www.perplexity.ai/search?q=%E3%80%8AAgent%E8%AE%BE%E8%AE%A1%E6%A8%A1%E5%BC%8F%E3%80%8B%E8%AF%BB%E4%B9%A6%E7%AC%94%E8%AE%B0%20%E6%80%9D%E7%BB%B4%E5%AF%BC%E5%9B%BE%20%E6%A0%B8%E5%BF%83%E8%A6%81%E7%82%B9%E6%80%BB%E7%BB%93"
provenance: {"compiled_at": "2026-06-24T01:22:14+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 15202.43, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/reading/reading-websearch-Agent设计模式-2026-05-07.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-24"
updated: "2026-06-24"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
ingestedAt: "2026-05-07T14:21:16+00:00"
sourcePath: "https://book.douban.com/subject/38231086/"
sourceType: "websearch"
updatedAt: "2026-05-07T14:21:16+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 《Agent设计模式》读书笔记

## 摘要
本书系统揭示了从“确定性软件”到“概率性智能”的范式跃迁，并提供了21个可复用的设计模式，教你如何在不可靠的大模型上构建可靠的Agent系统。全书分为上下两篇：上篇以历史演进为线索，剖析了软件范式从“确定性结构”向“概率性智能”的演进，揭示Agent诞生的必然性；下篇作为实战手册，系统构建了涵盖感知、记忆、推理、行动、反思与协作的通用架构，并拆解了21个核心设计模式。本书超越代码层面，从架构、机制与实践等多维度出发，通过丰富案例，为解决“如何在不确定的大模型上构建可靠系统”提供了可复用的方法论。

> [!gap] 此处缺少作者黄佳的背景信息及书籍出版年份证据，待补充

## 关键信息

### 一、核心理念：从单次调用到循环系统
- **Agent的本质是“组织模型”而非“模型能力”**：设计的核心不在于大模型本身有多强，而在于如何通过规划、工具、记忆和反馈循环来组织模型完成复杂任务。这标志着从“单次调用”向“可循环、可规划、可协作的系统”的范式转变。
- **核心公式**：`Agent = LLM + 规划 + 工具 + 记忆 + 反馈循环`
- **一句话概括**：Agent的本质 = 让模型“像人一样做事”：会想、会查、会改、会协作。

### 二、五大核心模块（OODA闭环）
Agent系统由以下五个模块构成一个类OODA循环的闭环系统：
1. **规划（Planning）**：将复杂任务拆分为子任务，决定执行顺序，动态调整策略（非一次性写死）。
2. **工具使用（Tool Use）**：调用外部API/数据库等，LLM负责决策调用什么工具及如何使用。关键点在于清晰的Tool schema设计和成本控制。
3. **记忆（Memory）**：分短期记忆（当前上下文）和长期记忆（用户偏好、历史信息），实现方式包括向量数据库（RAG）、KV存储、压缩摘要。
4. **反思（Reflection）**：采用“生成→评估→修正”的三段式结构，进行质量检查和自我改进，降低幻觉风险。
5. **执行循环（Loop）**：感知（输入）→思考（推理）→行动（调用工具）→观察（结果）→再决策，类似OODA循环。

### 三、经典设计模式对比
| 模式 | 特点 | 适用场景 |
|------|------|----------|
| **ReAct** | Thought + Action交替，边推理边调用工具 | 灵活，适合需要实时探索和调整的复杂任务 |
| **Plan-and-Execute** | 先规划后执行，按步骤严格执行 | 牺牲灵活性换取稳定性和可控性，适合步骤明确、容错率低的任务 |
| **Reflection** | 输出后自评和改进 | 提升输出质量，持续优化 |
| **Multi-Agent** | 不同角色分工协作（如规划者、执行者、评审者） | 模拟团队分工，适合多视角验证和专业化分工 |
| **Tool Calling / RAG Agent** | 自动调用API或检索增强 | 结构化交互或知识增强 |

### 四、设计原则与避坑指南
构建可靠Agent系统需遵循五大原则：
1. **简单优先**：能不用Agent就不用，单次prompt优先。
2. **可控性**：限制步骤数和工具调用。
3. **可观测性**：完整日志记录（Thought/Action），具备Debug能力。
4. **成本意识**：控制Token消耗和API费用。
5. **鲁棒性**：防止无限循环，处理错误返回。

**常见误区**：
- ❌ 一上来就做复杂Agent
- ❌ 过度依赖“自动规划”
- ❌ 忽视prompt设计
- ❌ 没有fallback机制
- ❌ 不做日志与评估

## 来源锚点

- [S1] reading-websearch-Agent设计模式-2026-05-07 — `macraw/reading/reading-websearch-Agent设计模式-2026-05-07.md` — 原始分类：科技前沿

## 板块归类
科技前沿

## 关联知识

### 自动交叉链接

- 领域索引: [[reading/index|READING 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
