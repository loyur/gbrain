---
title: Lark (飞书) 流式卡片响应配置
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:09:36+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][202606301309318c505b03e68548fb]\"},\"request_id\":\"202606301309318c505b03e68548fb\"}"}'
    latency_ms: 766.6
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 4646.24
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/lark-streaming-response-config.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
tags:
- 飞书
- lark
- 流式
- streaming
- 配置
- 工具链
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Lark (飞书) 流式卡片响应配置

## 摘要

本文档介绍飞书 Lark 插件（`openclaw-lark`）的流式卡片响应配置。流式卡片是 Lark 插件的内置能力，启用后助手回复会以“打字机效果”逐段实时显示，无需额外 SDK 配置。核心配置项为 `channels.feishu.streaming: true`。

## 关键信息

### 1. 启用条件与配置项

- **插件**：必须使用 `openclaw-lark` 插件，而非内置的 `feishu` 插件。
- **配置项**：在 `channels.feishu.streaming` 中设置为 `true`。
- **生效条件**：Lark 插件已启用（`plugins.entries.openclaw-lark.enabled: true`）且 channel 中 `streaming` 为 `true`。
- **无需额外配置**：流式卡片是插件自身的推送能力，不需要额外 SDK 配置。

### 2. 验证方法

发送一条任意消息给助手，观察回复方式：
- **流式已启用**：回复以交互卡片形式逐段实时出现，不等完整计算完。
- **流式未启用**：完整计算后才一次性显示一条消息。

### 3. 常见误区

- ❌ 内置飞书插件 `plugins.entries.feishu.enabled` 设为 `false` **不影响**流式功能。
- ✅ Lark 插件 `plugins.entries.openclaw-lark.enabled` 设为 `true` 即具备流式能力。
- ✅ `channels.feishu.streaming` 在 Lark 插件中复用 feishu channel 的 streaming capability。

### 4. 配置示例

```json
{
  "channels": {
    "feishu": {
      "streaming": true
    }
  },
  "plugins": {
    "entries": {
      "feishu": {
        "enabled": false
      },
      "openclaw-lark": {
        "enabled": true
      }
    }
  }
}
```

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/lark-streaming-response-config` (Lark (飞书) 流式卡片响应配置) — `macraw/ai/ai-engineering-toolchain/lark-streaming-response-config.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-04-01 — > 来源：`memory/archive/2026-04-14-lark-streaming-config.md`（来源：[S1] `macraw/ai/ai-engineering-toolchain/lark-streaming-response-config` (Lark (飞书) 流式卡片响应配置)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

