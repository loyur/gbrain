---
title: Turn 1 (21:29:13)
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
  raw_file: macraw/ai/hermes-session/2026-06-23/20260623_212.md
  workflow: wiki_manager.compile_batch
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T16:07:42.761Z'
captured_via: capture-cli
ingested_at: '2026-06-23T16:07:51.196Z'
ingested_via: put_page
source_kind: put_page
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# zai/glm-4.7 baseurl统一修复与Cron故障根因分析

## 摘要

针对每日信息汇总晚间Cron失败问题，排查发现zai/glm-4.7的baseurl在多个profile中不一致。用户确认所有glm模型应使用统一baseurl `https://open.bigmodel.cn/api/coding/paas/v4`。修复后3个profile（qinglong、xuanwu、zhuque）的zai credential pool完全一致。

## 关键信息

### 故障根因分析
- 6-23 20:30 Cron失败大概率是瞬时网络/服务抖动，非配额/账单问题
- 脚本中的fallback chain `zai/glm-4.7 → deepseek/deepseek-v4-flash`设计OK，只是zai当时retry太慢导致整体timeout
- 用户指出正确baseurl应为`https://open.bigmodel.cn/api/coding/paas/v4`（之前误用`/api/paas/v4`导致1113“余额不足”错误）

### baseurl不一致问题
扫描发现3处不一致：
| 文件 | 当前baseurl | 应改为 |
|---|---|---|
| `profiles/qinglong/auth.json` zai | `https://api.z.ai/api/coding/paas/v4` ❌ | `https://open.bigmodel.cn/api/coding/paas/v4` |
| `profiles/xuanwu/auth.json` zai第2条 | `https://api.z.ai/api/coding/paas/v4` ❌ | 同上 |
| `profiles/zhuque/auth.json` zai第2条 | `https://api.z.ai/api/coding/paas/v4` ❌ | 同上 |
- `config.yaml` zai provider：`open.bigmodel.cn/api/coding/paas/v4` ✅
- `profiles/xuanwu/auth.json`第1条zai：`open.bigmodel.cn/...` ✅
- `profiles/zhuque/auth.json`第1条zai：`open.bigmodel.cn/...` ✅

### 修复结果
- 3个profile的zai credential pool完全一致（各自1条，字段全一样）
- 单一baseurl：`open.bigmodel.cn/api/coding/paas/v4`
- Commit `1f3db7e2`：`fix(zai-auth): unify all profiles to env:GLM_API_KEY + open.bigmodel.cn`（metadata-only commit，磁盘变更已生效）
- 链路推演：明晚20:30 cron将使用统一配置自动运行

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/20260623_212` (Turn 1 (21:29:13)) — `macraw/ai/hermes-session/2026-06-23/20260623_212.md` — 原始分类：Agent运行经验

## 板块归类

- Agent运行经验

## 时间线

### 自动提取时间线

- 2026-06-02 — commit | `36361bc8 chore(skill): crystallize zai-coding-plan-ops from 2026-06-23 base_url alignment incident`（来源：[S1] `macraw/ai/hermes-session/2026-06-23/20260623_212` (Turn 1 (21:29:13))）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

