---
title: Cron 超时处理与 SIGKILL 误判诊断
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:09:29+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630130921c80f60801d1e45be]\"},\"request_id\":\"20260630130921c80f60801d1e45be\"}"}'
    latency_ms: 810.03
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 7700.65
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source: memory/logs/sigkill-diagnosis-20260418.md
tags:
- 运维
- cron
- 超时
- SIGKILL
- 故障诊断
- 工具链
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Cron 超时处理与 SIGKILL 误判诊断

## 摘要

本文档记录了 2026-04-16 至 2026-04-17 期间，`大象无形 每日新闻提炼(23:00)` cron job 连续报 `error` 的排查与修复过程。初始直觉判断为 OOM（内存溢出），但实际根因是 cron timeout 过短（默认 300s）导致进程被 SIGKILL 终止，以及交付配置缺失 `to` 字段导致任务成功但报错。文档总结了 SIGKILL 误判的排查经验、长任务 timeout 配置规范及 delivery 配置三要素。

## 关键信息

### 问题症状与根因真相

| 症状 | 初始诊断 | 实际真相 |
|------|----------|----------|
| 进程被终止 | OOM（内存溢出） | **cron timeout 过短**（默认 300s / 5 分钟） |
| 持续报 error | 执行失败 | **交付配置缺失 `to` 字段**，任务本身已成功执行 |
| 16s 完成 | 脚本崩溃 | **新闻条数为 0**，无数据可处理 |

### SIGKILL 真相（2026-04-16）

- 脚本 `daily_news_to_knowledge.py` 处理 903 条新闻（61 批次），每批 LLM 调用约 40-50s
- 预计总耗时约 61 分钟
- Cron job 未设置 `timeoutSeconds`，默认使用系统超时 300s（5 分钟）
- 在第 7 批（约 6-7 分钟时）被系统强制终止

**排除 OOM 的证据**：
- 2026-04-17 成功处理 1159 条新闻（78 批次），全程 53 分钟，未出现 OOM
- 系统日志无 dmesg OOM killer 记录
- Python 进程内存占用合理（单批次仅加载 15 条新闻文本）

### 交付配置错误

Cron 交付配置缺少 `to` 字段（只有 `channel: "feishu"`，无目标用户/群）：

```
Delivering to Feishu requires target <chatId|user:openId|chat:chatId>
```

**后果**：任务成功执行但报 error，实际已完整处理 1010 条保留记录 → 647 个 Wiki 更新，只是无法交付到飞书。

### 已执行的修复

**修复 1：补充交付 `to` 字段**

Cron delivery 必须显式配置 `channel` + `to`，不能省略目标：

```json
"delivery": {
  "mode": "announce",
  "channel": "feishu",
  "to": "user:ou_8968f16286b54723a71566fe6fc701a5",
  "bestEffort": true
}
```

**修复 2：长任务显式设置 timeoutSeconds**

预计耗时超过 5 分钟的 cron 任务，必须显式设置 `timeoutSeconds`。对于每日新闻提炼这种 LLM 批处理任务：

```
timeoutSeconds: 4200  // 70 分钟，留余量
```

### 经验教训

1. **"SIGKILL" 不一定是 OOM** — 在 OpenClaw 环境中，进程终止更可能是 cron timeout 而非内存问题。排查时应优先检查 `timeoutSeconds` 配置。
2. **Cron error ≠ 执行失败** — 交付配置错误会导致 error 状态，但任务本身可能已成功完成。检查执行日志和实际结果（如数据库写入、文件变更）以确认。
3. **长任务必须显式设置 timeout** — OpenClaw 默认 timeoutSeconds 无法满足 LLM 批处理任务的耗时需求（50+ 分钟），必须手动设置合理值（留 20% 余量）。
4. **Delivery 配置三要素**：`mode`、`channel`、`to` 缺一不可。`channel: "last"` 在 isolated session 中无上下文可引用。

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis` (Cron 超时处理与 SIGKILL 误判诊断) — `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-04-01 — ### SIGKILL 真相（2026-04-16）（来源：[S1] `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis` (Cron 超时处理与 SIGKILL 误判诊断)）
- 2026-04-01 — 2026-04-16 ~ 2026-04-17 期间，`大象无形 每日新闻提炼(23:00)` cron job 连续三天报 `error`，日志显示进程被终止。直觉判断为 OOM（内存溢出），实际根因与 OOM 无关。（来源：[S1] `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis` (Cron 超时处理与 SIGKILL 误判诊断)）
- 2026-04-01 — 2026-04-17 成功处理 1159 条新闻（78 批次），全程 53 分钟，未出现 OOM（来源：[S1] `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis` (Cron 超时处理与 SIGKILL 误判诊断)）
- 2026-04-01 — > 基于 2026-04-18 的大象无形每日新闻提炼(23:00) SIGKILL 诊断。（来源：[S1] `macraw/ai/ai-engineering-toolchain/cron-timeout-and-sigkill-misdiagnosis` (Cron 超时处理与 SIGKILL 误判诊断)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

