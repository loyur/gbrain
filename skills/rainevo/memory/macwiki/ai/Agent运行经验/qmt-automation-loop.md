---
title: "qmt-automation-loop"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources:
  - ".learnings/2026-04-11/qmt-automation-loop.md"
provenance: {"compiled_at": "2026-06-30T05:34:04+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25157.22,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          12589.05, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/ai-trends-info/qmt-automation-loop.md",
  "workflow": "wiki_manager.compile_batch"}
created: "2026-05-02"
updated: "2026-06-30"
status: "draft"
confidence: "medium"
generated_by: "wiki_manager"
date: "2026-04-11"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# qmt-automation-loop

## 摘要
本篇记录了 QMT 自动化交易系统的架构打通经验，重点解决午盘计划自动化和跨平台 Sell 决策去重问题。系统采用 Mac + Windows 双主机架构，通过唯一出口原则防止重复下单，并补全了原本缺失的 `midday_plan.py` 脚本，实现午盘计划的定时生成。

## 关键信息

### 架构原则：唯一出口原则
系统采用单点决策机制来防止重复下单：
- Windows v3 监控脚本仅负责检测触发条件，将结果写入 `pending_mac_sell` 字段到 JSON 文件，不执行任何 Sell 操作
- Mac 上的 `xtquant_tick_stop_monitor.py` 是唯一的 Sell 执行器，负责读取状态并执行交易
- 通过职责分离，避免了双进程同时检测到触发条件导致的重复下单问题

### midday_plan.py 补全
原本存在 cron job 配置但脚本文件缺失，现已完成补全：
- cron job 名称：`dayinxisheng-midday-plan`
- 执行时间：12:30
- 脚本路径：`modules/qmt/scripts/midday_plan.py`
新脚本实现了数据聚合能力，同时读取两个数据源：
- Mac 端的 `dayinxisheng.live_trading_pool`（实时更新）
- Windows 侧生成的 JSON 状态文件

### xtquant_tick_stop_monitor.py 的双重职责
该脚本在架构中承担两个核心功能：
1. **远程持仓获取**：通过 SSH 调用 xtquant 获取当前持仓数据，并执行 Sell 指令
2. **跨平台状态处理**：读取 Windows JSON 文件，处理 `pending_mac_sell` 状态
这种设计替代了传统的 QMT sidecar HTTP 方案，改为 Mac 侧桥接层实现。

### Windows JSON 跨进程通信
Mac 与 Windows 之间的文件交互采用间接方案：
- **读取**：使用 `sshpass ssh ... cmd /c type "path"` 命令读取 Windows 文件
- **写入**：通过临时文件 + scp 协议上传，规避复杂的 PowerShell 命令转义问题
这一方案解决了 Mac 无法直接访问 Windows 文件系统的限制。

## 来源锚点

- [S1] `macraw/ai/ai-trends-info/qmt-automation-loop` (qmt-automation-loop) — `macraw/ai/ai-trends-info/qmt-automation-loop.md` — 原始分类：Agent运行经验

## 板块归类
learnings

## 时间线

### 自动提取时间线

- 2026-04-01 — date: 2026-04-11（来源：[S1] `macraw/ai/ai-trends-info/qmt-automation-loop` (qmt-automation-loop)）
- 2026-04-01 — 原始素材：`./learnings/2026-04-11/qmt-automation-loop.md`（来源：[S1] `macraw/ai/ai-trends-info/qmt-automation-loop` (qmt-automation-loop)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
