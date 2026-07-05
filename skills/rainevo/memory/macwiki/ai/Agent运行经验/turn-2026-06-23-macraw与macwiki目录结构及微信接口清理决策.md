---
title: Turn 1 (20:10:30)
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T05:24:54+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][202606301324406423f2b7e89444e1]\"},\"request_id\":\"202606301324406423f2b7e89444e1\"}"}'
    latency_ms: 857.57
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 14870.85
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-23/20260623_183.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T14:20:30.667Z'
captured_via: capture-cli
ingested_at: '2026-06-23T14:20:39.951Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# macraw与macwiki目录结构及微信接口清理决策

## 摘要

确认macraw为原始文档知识库（4660文件），macwiki为编译后Wiki（11核心结构）。用户曾要求清理微信端接口统一使用飞书，但随后撤销该指令，微信端接口全部保留不动。

## 关键信息

### 目录结构确认
- `macraw/`：原始文档，4660个文件
- `macwiki/`：编译后Wiki，11个核心结构文件
- 旧名`MacClaw/`已按玄武方案更名为`macraw/` + `macwiki/`

### 微信接口清理决策
- 用户最初要求“把微信端接口清理掉，后续统一用飞书”
- 助手确认撤销，微信端接口全部保留不动
- 保留内容：`.env`中`WEIXIN_*`变量、`~/.hermes/weixin/`目录、`cron/jobs.config.json`微信sessionKey、公众号内容源链路（`news_data` `ps:`前缀、`news-data-ingest skill`）、`dispatch-seed-rainevo.md`旧引用

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/20260623_183` (Turn 1 (20:10:30)) — `macraw/ai/hermes-session/2026-06-23/20260623_183.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

