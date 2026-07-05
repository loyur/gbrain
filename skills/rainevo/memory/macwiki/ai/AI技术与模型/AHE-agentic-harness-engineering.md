---
title: 'AHE: Agentic Harness Engineering — 可观测性驱动的Coding-Agent Harness自动进化'
type: compiled
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-28T09:54:19+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: ''
    latency_ms: 16780.8
    model: astron-code-latest
    ok: true
    provider: xunfei
  llm_provider: xunfei
  raw_file: macraw/ai/AHE-agentic-harness-engineering.md
  workflow: wiki_manager.compile
created: '2026-05-02'
updated: '2026-06-28'
status: published
confidence: medium
generated_by: wiki_manager
source: https://mp.weixin.qq.com/s/QKZb2kzZI2K7OEa96X0Flw
source_author: PaperAgent
source_paper: https://arxiv.org/pdf/2604.25850
source_title: 复旦&北大：Harness也能Agentic自进化了
tags:
- ai
- agent
- harness-engineering
- self-evolution
- observability
- paper
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# AHE: Agentic Harness Engineering — 可观测性驱动的Coding-Agent Harness自动进化

## 摘要
复旦&北大提出 **AHE（Agentic Harness Engineering）**，让一个「进化 Agent」通过**组件可观测性、经验可观测性、决策可观测性**三大支柱，自动迭代优化 Coding Agent 的 Harness（系统提示、工具、中间件、记忆等外围工程层）。核心洞察：瓶颈不在 Agent 能力，而在可观测性；只要进化 Agent 能拿到结构化上下文和清晰动作空间，就能可靠收敛到更好的 Harness 设计。

## 关键信息

### 1. 核心方法论与架构
- **目标**：自动迭代优化 Coding Agent 的 Harness（系统提示、工具、中间件、记忆等外围工程层）。
- **三大支柱**：
  - **组件可观测性**：基于 NexAU 框架，将 Harness 解耦为 7 种正交组件类型（System Prompt / Tool Description & Implementation / Middleware / Skill / Sub-agent Configuration / Long-term Memory），每种是独立文件；失败模式映射到单一组件类别，修改中间件无需动 Prompt，新增技能无需改工具代码。种子 Harness 被刻意设计极简（仅一个 shell 执行工具），迫使后续组件靠实测数据证明自身价值。
  - **经验可观测性**：引入 Agent Debugger 框架，将原始轨迹视为可导航文件环境，输出两层报告——Per-task Analysis（每个任务根因分析）与 Benchmark-level Overview（全局概览，作为每轮进化入口）；采用渐进式披露以省 token 并保证决策有据可依。
  - **决策可观测性**：每个编辑附带 Manifest 记录（失败证据 → 推断根因 → 目标修复方案 → 预测影响：预期修复哪些任务 + 可能引发哪些回归）；下一轮 rollout 后将预测与真实 delta 做交集给出 verdict（确认有效 / 回滚）；受可控性约束：只能在 Harness 工作区写入，种子 System Prompt 不可删除，防止走捷径。

### 2. 实验结果与量化结论
- **Terminal-Bench 2（10 轮，约 32 小时）**：
  - 种子 Harness：69.7%
  - AHE（10 轮后）：77.0%
  - Codex-CLI（人类设计）：71.9%
  - ACE（自进化基线）：68.9%
  - TF-GRPO：72.3%
- **组件消融（单独移植增益）**：
  - + Long-term Memory：+5.6 pp
  - + Tools：+3.3 pp
  - + Middleware：+2.2 pp
  - + System Prompt：-2.3 pp（回归）
  - 三正项相加 +11.1 pp，但完整 AHE 只 +7.3 pp，因组件间非加性交互在 Hard 任务上造成冗余。
- **跨模型迁移（冻结 Harness 换基座，全部正向）**：
  - GPT-5.4 medium：+2.3 pp
  - GPT-5.4 high：+7.3 pp
  - GPT-5.4 xhigh：+2.3 pp
  - Gemini-3.1-flash-lite：+5.1 pp
  - DeepSeek-v4-flash：+10.1 pp（最大增益）
  - Qwen-3.6-plus：+6.3 pp
  - 规律：离饱和越远的模型增益越大；AHE 编码的是通用协调模式（何时调用工具、如何保护状态、如何闭环验证），而非特定模型的提示词玄学。
- **跨基准迁移（SWE-bench-verified）**：AHE 取得最高整体成功率，且比种子少用 12% token；ACE 和 TF-GRPO 的 Prompt 级注入在跨任务表面时变成“昂贵噪音”。

### 3. 局限与未来方向
- **回归预见能力偏弱**（自归因）：
  - Regression Precision：11.8%（随机 5.6%）
  - Regression Recall：11.1%（随机 5.4%）
- 论文将“回归预见能力”定位为未来最清晰的改进方向。

> [!gap] 素材未提供 AHE 训练/推理的具体资源消耗（GPU/显存、能耗）、超参设置、是否开源实现或评测协议细节，上述结论依赖原文表格与描述，建议补充实验条件以便复现评估。

## 来源锚点

- [S1] `macraw/ai/AHE-agentic-harness-engineering` (AHE: Agentic Harness Engineering — 可观测性驱动的Coding-Agent Harness自动进化) — `macraw/ai/AHE-agentic-harness-engineering.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

