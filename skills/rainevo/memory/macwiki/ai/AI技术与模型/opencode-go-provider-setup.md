---
title: OpenCode Go Provider 配置记录
type: compiled
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-30T03:55:40+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25163.42
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6064.91
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/opencode-go-provider-setup.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source: 2026-05-05 手动配置记录
tags:
- openclaw
- opencode
- go
- provider
- configuration
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# OpenCode Go Provider 配置记录

## 摘要
本文档记录了 OpenCode Go 订阅服务的配置方法，包括通过 OpenClaw 内置插件和自定义 provider 两种接入方式，以及各 Agent 的模型分配情况。OpenCode Go 提供对 DeepSeek V4 系列模型（flash/pro）的高效访问，月费 $5。

## 关键信息

### 1. 接入方式与配置

**方式一：OpenClaw 内置插件（推荐）**
- OpenClaw v2026.5.3 已内置 `opencode-go` publisher plugin，位于 `dist/extensions/opencode-go/index.js`
- 无需在 `models.providers` 中手动配置
- 启用条件：
  - `plugins.allow` 中加入 `"opencode-go"` 和 `"opencode"`
  - `plugins.entries.opencode-go.enabled` 设为 `true`
  - 环境变量 `OPENCODE_API_KEY` 设为 OpenCode Go API key
- 优势：支持 tool-calling 和 reasoning_content 的 round-trip

**方式二：自定义 provider（备用）**
- 适用于 Python 脚本直连（不经过 Gateway）
- 需在 `models.providers` 中保留 `opencode-go` 条目，提供 baseUrl + apiKey
- 限制：不支持 tool-calling 和 reasoning 圆传

### 2. 认证与 API 端点

- **认证方式**：通过 `OPENCODE_API_KEY` 环境变量传入 API key，Go 订阅与 Zen 共用同一个 API key
- **Base URL**：`https://opencode.ai/zen/go/v1`
- **协议**：OpenAI-compatible (`/v1/chat/completions`)
- **特殊要求**：Go API 会阻止非浏览器 HTTP 客户端，需在请求头中添加 `User-Agent: Mozilla/5.0`

### 3. 模型路由与 Agent 配置

| Agent | 主模型 | Fallback |
|-------|--------|----------|
| 白起 (baiqi) | opencode-go/deepseek-v4-pro | - |
| 张居正 (zhangjuzheng) | opencode-go/deepseek-v4-flash | deepseek/deepseek-v4-flash → zhipu/glm-5-turbo |
| 张良 (zhangliang) | openai-codex/gpt-5.5 | opencode-go/deepseek-v4-pro |
| 项羽 (xiangyu) | kimi/kimi-for-coding | zhipu/glm-5.1 |
| 主会话 (main) | deepseek/deepseek-v4-flash | zhipu/glm-5-turbo |

> [!note] 计费路由：Go 订阅计费要求通过 `opencode-go/` provider 路由，自定义 provider 可能不走计费通道。

### 4. 过程教训与注意事项

- Anthropic API 与 OpenAI-compatible 协议不兼容，不能混用
- `openclaw models list` 可能不显示插件注册的模型，但 Gateway 运行时仍能正常路由
- 内置插件通过 `api.registerProvider()` 注册 provider，自动处理 tool-calling 和 reasoning_content 的 round-trip

## 来源锚点

- [S1] `macraw/ai/opencode-go-provider-setup` (OpenCode Go Provider 配置记录) — `macraw/ai/opencode-go-provider-setup.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 时间线

### 自动提取时间线

- 2026-05-05 — 2026-05-05 发现 OpenCode 提供 Go 订阅服务（$5/月），可通过 `opencode-go/deepseek-v4-flash` 和 `opencode-go/deepseek-v4-pro` 模型高效访问 DeepSeek V4 系列模型。（来源：[S1] `macraw/ai/opencode-go-provider-setup` (OpenCode Go Provider 配置记录)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

