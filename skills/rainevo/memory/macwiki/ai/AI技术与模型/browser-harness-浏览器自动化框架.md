---
type: compiled
title: Browser Harness — LLM自愈式浏览器自动化框架
domain: ai
status: published
created: '2026-06-29T00:00:00.000Z'
updated: '2026-06-29T00:00:00.000Z'
category: AI技术与模型
confidence: high
provenance:
  raw_file: macraw/browser-harness-2026-06-29
  workflow: 大象-compile
  compiled_at: '2026-06-29'
  llm_attempts:
    - ok: true
      model: deepseek-v4-flash
      provider: opencode-go
      latency_ms: 0
  final_compile: llm
  final_compiler_role: 大象
generated_by: 大象
ingested_via: 'mcp:put_page'
ingested_at: '2026-06-29T00:07:20.849Z'
source_kind: 'mcp:put_page'
tags:
  - agent-tools
  - browser-automation
  - CDP
  - chrome
  - LLM-agent
  - open-source

<!-- AUTO-GENERATED:WIKI-MANAGER START -->

# Browser Harness — LLM自愈式浏览器自动化框架

[Source: 微信公众号, https://mp.weixin.qq.com/s/giQaePN5Au2mfNnKZuSkmQ, 2026-06-29]

## 摘要

Browser Harness 是 browser-use 团队开源的 LLM 自愈式浏览器自动化框架（12k+ Stars）。它抛弃 Playwright/Selenium 封装，通过 CDP WebSocket 直连用户真实 Chrome 实例，核心代码仅 ~1000 行。Agent 可自动编写 helper 函数填补缺失功能，实现"自我进化"。坐标点击模式穿透 iframe/shadow DOM，显著降低传统 selector 定位的失败率。

## 关键特性

| 特性 | 说明 |
|------|------|
| **直连真实浏览器** | CDP WebSocket 直连 Chrome，继承登录态和扩展，零抽象层 |
| **自愈 Helper 机制** | Agent 自动在 `agent-workspace/agent_helpers.py` 写入自定义函数，下次运行即生效 |
| **坐标点击驱动** | `click_at_xy(x,y)` 基于 Chrome compositor 层，穿透 iframe/shadow DOM/跨域 |
| **Domain Skills** | 站点级可复用 Playbook（LinkedIn、Amazon、GitHub 等），由 Agent 在真实运行中生成 |
| **云浏览器集成** | Browser Use Cloud 免费层：3 并发浏览器 + 代理 + 验证码解决 |
| **Raw CDP 兜底** | `cdp("Domain.method", params)` 任意能力兜底，无功能缺失 |
| **极致精简** | 核心代码 ~1000 行，集中在 4 个文件，无 manager/retry/配置系统 |

## 为什么值得关注

1. **Agent 浏览器的底层基础设施** — 不是又一个自动化工具，而是让 LLM 真正掌控浏览器的极简方案，契合 AI Agent 主动操控 GUI 的趋势。
2. **自愈能力（Self-healing）** — Agent 遇到缺失功能时自动编写 helper，形成了"越用越强"的闭环，降低人工程序维护成本。
3. **坐标点击 vs 传统 selector** — 从基于 DOM selector 转向基于截图分析+坐标操作，绕过布局变化导致的失败，是浏览器自动化的范式革新。
4. **Domain Skills 社区进化** — 站点 playbook 由社区实际使用中生成并 PR 贡献，避免手动编写带来的"纸上谈兵"问题。

## 与同类方案对比

| 维度 | Browser Harness | Playwright/Selenium | Browser Use（前身） |
|------|-----------------|---------------------|-------------------|
| 架构 | CDP 直连，~1000行 | 厚重封装，复杂 API | 有中间层 |
| 自愈能力 | Agent 自动编写 helper | 无 | 有限 |
| 定位方式 | 坐标点击（截图像素分析） | DOM selector | 混合 |
| Domain Skills | 社区进化 playbook | 需手动编写 | 无 |
| 安装复杂度 | 一条命令 | 需多依赖 | 中等 |

## 适用场景

- LinkedIn 自动化外联
- Amazon 批量下单
- GitHub 仓库批量管理
- 费用报销自动化
- 数据抓取和采集
- 复杂长时自动化测试

## 关联知识

- browser-harness-2026-06-29

<!-- AUTO-GENERATED:WIKI-MANAGER END -->
