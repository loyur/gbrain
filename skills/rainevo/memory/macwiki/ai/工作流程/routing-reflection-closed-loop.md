---
title: "路由反思闭环追踪机制"
type: "compiled"
domain: "ai"
category: "工作流程"
sources: []
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "ai/工作流程/routing-reflection-closed-loop.md"
  workflow: "manual_compile"
created: "2026-04-28"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "xuanwu"

# 路由反思闭环追踪机制

## 摘要

Routing Reflection 发现的配置/脚本问题必须形成「问题识别 → 工单派发 → 修复验证 → 闭环确认」完整链路，防止问题遗漏。

## 工单来源

每日「卧龙每日路由与调度复盘」cron 执行后自动扫描识别出的配置错误条目，识别到未闭环问题则追加到工单表。

## 工单格式

```
[YYYY-MM-DD] | 问题描述 | 派给 | deadline | 状态 | 验证结果
```

状态：⏳ 待修复 / 🔨 修复中 / ✅ 已闭环 / ❌ 修复失败

## Deadline 规则

统一设为问题发现日次日 18:00 前。

## 执行机制

1. **项羽**：每次 routing reflection 执行完后，检查 deadline 当日⏳条目 → 领取 → 执行 → 验证 → 更新状态
2. **卧龙**：每次 routing reflection 派发前检查本文档 → 若有 deadline 已过积压条目 → 不允许发起新的 reflection

## 经验案例：Tushare 路径漂移修复

- 发现：2026-04-18，`dxwx/update_tushare.py` 不存在
- 根因：文件随重构移动到 `dxwx/data_pipeline/`，残留 pyc 文件
- 修复：清理 `__pycache__/update_tushare.cpython-314.pyc`
- 状态：已闭环

## 经验教训

1. 路径漂移是渐变问题，定期全量路径检查比逐文件追踪更可靠
2. Deadline 驱动防止问题进入遗忘区
3. 验证比修复更重要——路径修复后必须验证 cron 实际执行
