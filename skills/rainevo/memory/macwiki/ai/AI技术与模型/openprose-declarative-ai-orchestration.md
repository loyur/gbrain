---
type: compiled
title: OpenProse — 声明式 AI 编排语言
domain: ai
status: published
created: '2026-06-29T00:00:00.000Z'
updated: '2026-06-29T00:00:00.000Z'
category: AI技术与模型
confidence: high
provenance:
  raw_file: macraw/openprose-markdown-ai-orchestration-2026-06-28
  workflow: 大象-compile
  compiled_at: '2026-06-29'
  final_compile: llm
  final_compiler_role: 大象
generated_by: 大象
ingested_via: 'mcp:put_page'
ingested_at: '2026-06-29T04:12:43.051Z'
source_kind: 'mcp:put_page'
tags:
  - agent
  - agent-framework
  - AI编排
  - declarative
  - markdown-as-code
  - OpenProse
  - YC

<!-- AUTO-GENERATED:WIKI-MANAGER START -->

# OpenProse — 声明式 AI 编排语言

[Source: 闭环笔记/微信公众号, 2026-06-28]

## 摘要

OpenProse 是 YC Spring 2026 批次的 AI 编排语言（$1.25M 融资），核心理念是**用 Markdown 写声明式合约，让 LLM 负责对齐**。它不是又一个 Agent 框架，而是一门编程语言——长时 AI 会话就是图灵完备的计算机，OpenProse 给了它一门语言。

## 关键特性

| 特性 | 说明 |
|------|------|
| **声明式合约** | `*.prose.md` 文件，YAML frontmatter + Markdown body，五种合约类型 |
| **Forme 依赖注入** | 语义匹配，自动连线，非字符串匹配 |
| **Reactor 经济引擎** | "花费跟着变化走"——编译消耗 token，运行时只做指纹对比，零消耗 |
| **Receipt 链** | rendered(传播) / skipped(不传播) / failed(保持旧真相) |
| **ProseScript** | `call / parallel / if / loop / try-catch`，缩进敏感的 DSL |
| **单飞模型** | 同一节点一次只渲染一个，React batching 模型 |

## 为什么值得关注

1. **范式创新**：把编排推到模型内部（vs LangChain 从外面编排 Agent），是 Agent 工作流的编排层标准化尝试。
2. **声明式哲学**："你声明目标状态，系统负责对齐"——与 Terraform/SQL 一脉相承，降低心智负担。
3. **经济模型**：指纹缓存 + 跳过收据机制显著降低长运行成本，适合常驻目标类任务。
4. **生态验证**：OpenProse 在跑自己的 GTM/社区管线（13 个 responsibility），Kent Beck 关注。

## 与类似方案对比

| 维度 | OpenProse | LangChain/LangGraph | Browser Harness |
|------|-----------|---------------------|-----------------|
| 定位 | Agent 编排语言 | Agent 应用框架 | 浏览器操控层 |
| 范式 | 声明式合约 | Python 图编排 | 截图+坐标点击 |
| 编排位置 | Agent 内部 | 外部 | 外部 CDP 直连 |
| 可版本化 | ✅ Markdown 即代码 | ❌ Python 代码 | ❌ Python 代码 |

## 适用场景
- **最擅长**：常驻目标（竞争情报、品牌监测、Lead 挖掘）、跨平台 Agent 编排、声明式内容管线
- **边界**：精确 DAG 控制（LangGraph）、低延迟实时、确定性审批门

## 关联知识

- openprose-markdown-ai-orchestration-2026-06-28
- [[ai/ai技术与模型/browser-harness-浏览器自动化框架|Browser Harness]] — 同为 AI Agent 工具链

<!-- AUTO-GENERATED:WIKI-MANAGER END -->
