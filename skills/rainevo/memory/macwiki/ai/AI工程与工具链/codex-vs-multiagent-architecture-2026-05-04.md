---
title: Codex/CLI 与多 Agent 架构对比评估
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:09:19+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25167.86
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 9690.38
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/codex-vs-multiagent-architecture-2026-05-04.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
date: '2026-05-04'
source: memory/codex-cli-vs-multiagent-comparison.md
tags:
- 工具链
- 多agent
- codex
- opencode
- claude-code
- 架构决策
topic: 单 CLI agent vs 多 Agent 协作架构的效率与安全性权衡
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Codex/CLI 与多 Agent 架构对比评估

## 摘要

本页评估了当前多 Agent 架构（卧龙→项羽/张良/白起/张居正）与 codex、Claude Code CLI、opencode 三种工具在 AI 工程与工具链场景下的适用性。核心结论是**保持当前多 Agent 架构不做结构性替换**，仅试点将白起审查环节切换至 opencode explore agent。素材来源于 2026-05-04 的内部研究，由研究员白起完成。

## 关键信息

### 1. 当前架构与优化方向

- **核心结论**：保持多 Agent 架构（卧龙→项羽/张良/白起/张居正），不做结构性替换。
- **定向优化**：
  - 白起审查 → 试点 `opencode run --agent explore`（内置只读 agent，零配置安全）。
  - 张良编程 → 保持现状（OpenClaw subagent runtime），暂不切换到 codex/claude-cli。
- **理由**：多 Agent 架构的上下文隔离 + 复核闭环 + 角色专业化，在当前阶段的价值 > CLI 单 agent 的效率提升。

### 2. 三种 CLI 工具对比

| 工具 | 模型路径 | 集成状态 | 安全控制 | 关键风险 |
|------|---------|---------|---------|---------|
| **codex** | gpt-5.4（ChatGPT 认证路径） | 零集成，不在任何路由规则中 | 无（使用 `--dangerously-bypass-approvals-and-sandbox` 跳过所有权限检查） | 安全黑洞、模型隔离、集成断裂、成本不可控 |
| **claude --bare -p** | Anthropic 兼容层 → DeepSeek V4 Pro | 已深度集成（白起审查标准路径） | `--tools` 工具白名单 + `--max-budget-usd` 成本上限 | 效果稳定，审查质量已验证 |
| **opencode 1.14.33** | 原生支持 deepseek-v4-pro | 未集成，拟试点 | agent 级权限控制（explore 只读、build 全权限、plan 全读+plan 目录编辑） | 缺少成本上限控制 |

### 3. 效率瓶颈与可优化场景

- **瓶颈分析**：
  - 白起复核（verdict）耗时 15-60s，**可优化** → opencode explore。
  - 其他环节（Recall Gate、语义预检、sessions_spawn、卧龙 commit 收口）耗时低或不可优化。
- **可优化场景**：
  - 简单单文件修改：60-120s → 50-80s。
  - 快速代码审查：30-60s → 10-20s。
- **不可优化场景**（多 Agent 核心价值域）：跨模块重构、风险评估、cron 批处理、知识闭环、上下文安全。

### 4. 不引入 codex 的理由

1. **安全黑洞**：`--dangerously-bypass-approvals-and-sandbox` 跳过所有权限检查。
2. **模型隔离**：gpt-5.4 与 DeepSeek V4 Pro 完全隔离，维护两套模型生态。
3. **集成断裂**：输出无法进入 git commit → 白起复核 → 卧龙收口流程。
4. **成本不可控**：无 `--max-budget-usd` 机制。

### 5. 推荐试点与保留不变部分

- **试点**：白起审查 → opencode explore agent。
  - 当前命令：`claude --bare -p "审查任务..." --tools "Read,Grep" --max-budget-usd 0.2`
  - 试点命令：`opencode run "审查任务..." -m deepseek/deepseek-v4-pro --agent explore --pure`
  - 优势：explore agent 权限更完整（多了 webfetch/websearch/glob），agent 级权限控制比 `--tools` 白名单更安全。
  - 短板：缺少成本上限控制。
- **保留不变**：
  - 张良通过 subagent runtime 编程（codex 不安全，opencode build 缺少复核）。
  - 卧龙的 Recall Gate + 语义预检。
  - 白起复核闭环。
  - 项羽执行 cron/批处理。
  - 张居正 Wiki 管理。

### 6. 风险提示

| 风险 | 缓解 |
|------|------|
| opencode explore 审查质量下降 | 试点对比验证，设定质量阈值 |
| 无成本上限导致 token 失控 | 通过 `opencode stats` 事后审计 |
| 工具链碎片化 | 明确主力 vs 补充 vs 废弃定位 |

**当前架构无紧急风险，"不优化"本身不是风险。**

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/codex-vs-multiagent-architecture-2026-05-04` (Codex/CLI 与多 Agent 架构对比评估) — `macraw/ai/ai-engineering-toolchain/codex-vs-multiagent-architecture-2026-05-04.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-05-04 — > 研究时间：2026-05-04 | 研究员：白起（来源：[S1] `macraw/ai/ai-engineering-toolchain/codex-vs-multiagent-architecture-2026-05-04` (Codex/CLI 与多 Agent 架构对比评估)）
- 2026-05-04 — date: 2026-05-04（来源：[S1] `macraw/ai/ai-engineering-toolchain/codex-vs-multiagent-architecture-2026-05-04` (Codex/CLI 与多 Agent 架构对比评估)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

