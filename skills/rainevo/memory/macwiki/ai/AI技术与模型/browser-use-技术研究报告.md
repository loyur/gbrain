---
title: browser-use 技术研究报告
type: compiled
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-30T03:33:52+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25176.75
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6355.96
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-tech-models/browser-use-技术研究报告.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
date: '2026-05-04'
source: memory/browser-use-research.md
tags:
- 工具链
- ai-agent
- browser-use
- 浏览器自动化
- LLM
topic: LLM 驱动的浏览器自动化 Agent 技术分析
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# browser-use 技术研究报告

## 摘要

browser-use 是一个基于 LLM 的浏览器自动化 Agent 框架（开源版 v0.12.6），用户通过自然语言描述任务，Agent 通过“观察 DOM → LLM 推理 → 执行动作 → 观察新 DOM”的迭代循环完成操作。其核心架构分为 Agent、LLM、Tools、Actor、Browser、DOM 六层，采用 CDP 原生方式与浏览器通信，不依赖 Playwright 等高层抽象。当前适合简单、结构明确的页面交互，但每次迭代均调用 LLM 导致成本较高，不适合高频实时数据采集。

## 关键信息

### 核心架构与通信方式

- **架构分层**：系统分为六层——Agent（主循环编排与任务管理）、LLM（12+ 提供商支持，负责页面状态理解与动作决策）、Tools（动作注册与参数校验）、Actor（底层页面交互，如点击、输入）、Browser（事件驱动的 CDP 原生浏览器管理）、DOM（DOM 树提取与序列化）。
- **浏览器连接**：采用 **CDP 原生**方式（非 Playwright），直接通过 Chrome DevTools Protocol 与浏览器通信。优势在于连接更快、控制更精细，支持 attach 到已有浏览器实例；劣势是需要手动管理浏览器生命周期。

### DOM 处理与动作系统

- **DOM 处理**：采用选择性树遍历，只提取可交互元素以减少 token 消耗；为每个可交互元素分配唯一 ID 进行自定义索引标注；通过 `prevState` 快照对比实现状态变更检测。
- **动作系统**：采用注册式架构，每个动作通过 `@registry.action(...)` 装饰器声明。基础动作包括 click、type、scroll、go_back、wait；高级动作包括 select_option、upload_file、drag_and_drop；视觉验证通过 screenshot 返回 base64 给 LLM；内置动作包括 done（标记任务完成）和 retry（失败重试）。

### 历史管理与压缩策略

- 每步记录 `BrowserState` + `BrowserAction` + `ModelOutput`。
- 当 token 接近上限时，LLM 自动压缩历史为摘要。
- 支持 `inject_vision_failure()` 用于模拟视觉能力降级。

### 能力评估与适用场景

- **适用场景**：简单、结构明确的页面交互；需要自然语言描述爬取逻辑的场景（无需写 selectors）；需要登录/交互的页面数据采集（如持仓情绪数据采集）；自然语言描述的 UI 回归测试。
- **限制与风险**：
  - ⚠️ 对复杂 SPA / 动态加载页面仍需调试。
  - ⚠️ 每次迭代都调用 LLM，成本较高。
  - ❌ 不适合高频、实时的数据采集（延迟太高）。
- **技术选型建议**：当前阶段作为补充工具，主力爬虫保持 crawl4ai / Playwright 脚本（确定性、可调试、低成本）；browser-use 用于需要自然语言交互的场景（如探索性数据采集、临时页面分析）；未来若生态成熟可考虑替代简单爬虫。

## 来源锚点

- [S1] `macraw/ai/ai-tech-models/browser-use-技术研究报告` (browser-use 技术研究报告) — `macraw/ai/ai-tech-models/browser-use-技术研究报告.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-05-04 — > 研究日期：2026-05-04 | 对象：browser-use/browser-use v0.12.6（开源版）（来源：[S1] `macraw/ai/ai-tech-models/browser-use-技术研究报告` (browser-use 技术研究报告)）
- 2026-05-04 — date: 2026-05-04（来源：[S1] `macraw/ai/ai-tech-models/browser-use-技术研究报告` (browser-use 技术研究报告)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

