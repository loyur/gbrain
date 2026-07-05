---
title: 系统运行表现与故障模式
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:10:17+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][2026063013101191d608c8d3ae41b1]\"},\"request_id\":\"2026063013101191d608c8d3ae41b1\"}"}'
    latency_ms: 734.58
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6112.78
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/system-performance-patterns.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
tags:
- 运维
- cron
- 性能
- 故障
- 工具链
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 系统运行表现与故障模式

## 摘要

本页基于 2026-04-16 的 OpenClaw Performance Audit 数据（窗口：7天，514次运行）及 W14-W16 周复盘报告，总结了系统在近期的运行表现、故障热点、失败原因、最慢任务、停机事件及已知脆弱点。系统整体成功率为 77.0%，存在多项高错误率任务和单点故障风险。

## 关键信息

### 总体运行表现与健康度
- 在 7 天窗口内，系统共运行 514 次，成功率为 77.0%。
- 中位耗时 (P50) 为 57.4 秒，P90 耗时 4.1 分钟，P95 耗时 6.7 分钟。
- 分析数据源来自 109 个 cron 日志文件。

### 故障热点与顶级失败原因
- **故障热点 Top 5**：包括“每日反思复盘”、“session-compact-weekly”、“QMT持仓快照同步”、“大象无形 Tushare 周更”和“QMT健康检查”，这些任务的错误率高达 60% 至 100%。
- **顶级失败原因**：cron 超时（55次）是首要原因，其次为模型全面降级失败（31次，因 google-gemini-3-pro-preview 额度耗尽）、未知模型（12次，zhipu/glm-5.1 已废弃/改名）、渠道未配置（5次）、API 限流（3次）和飞书推送配置错误（2次）。

### 最慢任务与停机事件
- **最慢任务 Top 5**：以“大象无形 Tushare 周更（统一）”最慢，P95 耗时达 1.9 小时，其次是“大象无形 Tushare增强(周更-财务低频)”57分钟、“大音希声 大盘环境辩论”24.6分钟、“Session维护”19.5分钟和“大象无形 大盘散户情绪扫描”17.3分钟。
- **系统停机事件**：在 W16（4月10日-4月15日），系统因 gateway 未运行或宿主机问题，共计停机约 4 天 23 小时，导致 62 个 cron 任务全部错过。恢复后自动补跑了部分任务。教训是缺乏存活监控和自动补跑机制。

### 已知脆弱点与防御建议
- **已知脆弱点**：
  - 模型 provider 单点故障：opencode-go/deepseek-v4-flash / zhipu/glm-5.1 曾同时不可用，fallback 链不短。
  - 长期运行任务（如 Tushare 周更）缺乏进度报告。
  - 多数辩论任务在降级（启发式）态运行，质量低于正常 LLM 模式。
  - “白起”负载过重，承担约 60% 的 cron 任务（37/62），与复核角色冲突。
- **防御建议**：
  - 增加存活监控（uptime robot 或 watchdog）。
  - 停机恢复后自动补跑机制。
  - 模型 fallback 链增加备用提供商。
  - 将可迁移的白起任务移给项羽执行。

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/system-performance-patterns` (系统运行表现与故障模式) — `macraw/ai/ai-engineering-toolchain/system-performance-patterns.md` — 原始分类：AI工程与工具链

## 板块归类
AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-04-01 — > 基于 2026-04-16 的 OpenClaw Performance Audit 数据（窗口：7天，514次运行）和 W14-W16 周复盘报告。（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-performance-patterns` (系统运行表现与故障模式)）
- 2026-04-01 — `memory/archive/openclaw-performance-audit-2026-04-16.md`（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-performance-patterns` (系统运行表现与故障模式)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

