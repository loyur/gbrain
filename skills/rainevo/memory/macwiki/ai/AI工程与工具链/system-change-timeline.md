---
title: 系统关键变更时间线
type: compiled
domain: ai
category: AI工程与工具链
sources: []
provenance:
  compiled_at: '2026-06-30T05:10:08+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25171.65
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 6183.22
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/ai-engineering-toolchain/system-change-timeline.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
tags:
- 运维
- 变更
- 时间线
- 系统架构
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 系统关键变更时间线

## 摘要

本文档基于 `memory/archive/` 中记录的会话与决策，整理了 2026年4月7日至4月24日期间的重要系统变更事件。变更覆盖交易规则、连接架构、执行链路、配置修复与系统治理等多个方面，并暴露了配置管理不足与模型配置错误导致的系统性降级问题。

## 关键信息

### 交易规则与数据基础（04-07 ~ 04-09）

- **主会话路由铁律强化**：明确卧龙边界，仅负责路由与 commit，不实现功能。
- **交易类型区分**：确立 `add` 与 `buy` 的区分，并建立实时录入铁律，禁止事后补录。
- **股票池更新流程修正**：每日快照库存池更新流程规范化。
- **交易数据修复**：对历史交易记录进行补录。
- **watchdog cron 状态确认**：验证自动化监控链路。

### 连接架构与执行链路（04-10 ~ 04-12）

- **QMT xtquant 直连方案**：确立 Mac-Windows 双端协同的 QMT 连接架构。
- **争鸣辩论系统重构**：辩论系统角色派工改造为 Hybrid 模式。
- **Memevo 治理系统清理验证**：完成 Dreaming 层清理与记忆管理规范化。
- **dxwx PnL 僵尸修复**：修复持仓盈亏计算错误。
- **exec allowlist agent 修复**：完善审批白名单机制。
- **exec 审批模式验证**：调试确认审批流程。

### 配置修复与系统治理（04-13 ~ 04-16）

- **白起 thinking config 修复**：校正推理能力增强配置。
- **股票池评分断连修复**：修复评分数据源链路问题。
- **Lark/飞书 streaming 配置**：配置飞书通道流式传输。
- **Obsidian Wiki Sync 搭建**：上线 wiki 双向同步机制。
- **配置过度修正反转**：卧龙擅自操作导致 active-memory 误关与恢复，后被叫停。
- **模型配置更新（agent 层）**：统一调整各角色模型配置。
- **QMT 快照 cron 设置**：上线定时持仓快照同步。

### 降级修复与新问题（04-22 ~ 04-24）

- **辩论系统持续 100% 降级**：因 Bear/Judge/Risk 模型配置错误，导致系统连续 12 天全降级。
- **辩论回填评估**：评估显示 20% 胜率，确认存在系统性卖出偏向。
- **降级根因分析完成**：定位 `ROLE_MODEL_CONFIG` 三处致命错误。

## 系统模式总结

- **早期（04-07~09）**：交易规范化，确立铁律。
- **中期（04-10~12）**：连接架构搭建 + 自动化链路。
- **中期（04-13~16）**：密集修复期，暴露配置管理不足。
- **后期（04-22~24）**：降级问题暴露，根因分析完成但方案待实施。

## 来源锚点

- [S1] `macraw/ai/ai-engineering-toolchain/system-change-timeline` (系统关键变更时间线) — `macraw/ai/ai-engineering-toolchain/system-change-timeline.md` — 原始分类：AI工程与工具链

## 板块归类

AI工程与工具链

## 时间线

### 自动提取时间线

- 2026-04-01 — ## 2026-04-10 ~ 04-12：连接架构与执行链路（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-change-timeline` (系统关键变更时间线)）
- 2026-04-01 — ## 2026-04-13 ~ 04-16：配置修复与系统治理（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-change-timeline` (系统关键变更时间线)）
- 2026-04-02 — ## 2026-04-22 ~ 04-24：降级修复与新问题（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-change-timeline` (系统关键变更时间线)）
- 2026-04-07 — ## 2026-04-07 ~ 04-09：交易规则与数据基础（来源：[S1] `macraw/ai/ai-engineering-toolchain/system-change-timeline` (系统关键变更时间线)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

