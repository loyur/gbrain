---
title: "QMTTrailingStop工作流程"
type: "compiled"
domain: "finance"
category: "方法论"
sources: []
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "finance/方法论/qmttrailingstop工作流程.md"
  workflow: "manual_compile"
created: "2026-04-13"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "xuanwu"

# QMTTrailingStop 工作流程

## 摘要

QMT TrailingStop 工作流，用于实盘止盈止损交易，在工作日 9:20-11:30/13:00-15:05 时段循环执行。

## 执行时段

| 执行时间 | 说明 |
|---------|------|
| 盘前执行 09:15 | 开盘前检查 |
| 午盘执行 12:30 | 午间检查 |
| 盘后执行 21:12 | 收盘后检查 |
| 时段控制 | 9:20-11:30 / 13:00-15:05 |

## 止盈止损参数

- **追踪止盈**：激活阈值 +5%，峰值回撤 -6% 触发止盈
- **固定止损**：-5%，跌至成本价 95% 即触发卖出
- 执行止盈止损条件单

## 来源

- 2026-04-13 手动录入确立
