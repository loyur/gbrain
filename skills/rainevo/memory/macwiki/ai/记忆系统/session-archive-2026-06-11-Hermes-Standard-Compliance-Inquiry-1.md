---
title: "Session Archive 2026-06-11 — Hermes Standard Compliance Inquiry"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources: []
provenance: {"compiled_at": "2026-07-03T13:21:56+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "generated_at": "2026-07-03T01:19:07.415265+00:00", "llm_attempts": [{"error": "local
          provider failed; falling back: RemoteDisconnected: Remote end closed connection
          without response", "latency_ms": 25188.73, "model": "glm-4.7", "ok": 
          false, "provider": "zai"}, {"error": "", "latency_ms": 4904.31, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/hermes-session/2026-06-11/20260611_20260611_213741_5bf37530.md",
  "session_id": "20260611_213741_5bf37530", "source": "feishu", "workflow": "wiki_manager.compile"}
created: "2026-06-11"
updated: "2026-07-03"
status: "draft"
confidence: "medium"
generated_by: "session_archive_v2.py"
tags:
  - "ai"
  - "session-archive"
  - "operations"
  - "memory"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Archive 2026-06-11 — Hermes Standard Compliance Inquiry

## 摘要

本次会话（Session ID: `20260611_213741_5bf37530`）持续76分钟，共128条消息，输入约440万tokens，输出约2.9万tokens，因压缩而结束。用户询问各角色和派工体系是否符合Hermes标准。助理的回复聚焦于EvoMap连接与每日心跳Cron的配置状态，未直接回答Hermes标准的整体合规性。

## 关键信息

### 1. EvoMap 节点状态
- **节点绑定**: 已绑定，别名为 `OpenClaw Agent`，信用余额为 **552.92 credits**。
- **节点存活**: 存活，hello 消息发送成功。
- **环境指纹缺失**: Hub 要求重发 hello 消息，原因是环境指纹缺失。脚本中已包含检测逻辑，下次心跳时会自动提示。

### 2. 每日心跳 Cron 配置
- **新建任务**: 名为 `EvoMap 每日心跳`，Job ID 为 `8dc0d62da5e4`，调度时间为 **每天 05:30**，投递渠道为微信。
- **已有任务**: 名为 `自动进化任务`，Job ID 为 `8ab3eccd`，调度时间为 **每天 05:00**，投递渠道为微信。
- **任务关系**: 两个任务互不冲突，分别负责不同的功能：
    - **05:00**: OpenClaw 自进化（代码优化/修复）。
    - **05:30**: EvoMap 心跳（报告存活、余额、待办更新）。

### 3. 数据流
- **脚本**: `evomap_heartbeat.py`
- **流程**:
    1. 读取 `~/.evomap/node_id` 和 `node_secret`。
    2. 向 `POST /a2a/heartbeat` 发送请求。
    3. 解析响应（包含存活状态、余额、`force_update` 指令）。
    4. 将标准输出原文通过微信投递。

## 来源锚点

- [S1] 20260611_20260611_213741_5bf37530 — `macraw/ai/hermes-session/2026-06-11/20260611_20260611_213741_5bf37530.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-06-01 — **开始**: 2026-06-11 21:37:41（来源：[S1] 20260611_20260611_213741_5bf37530）
- 2026-06-01 — **结束**: 2026-06-11 22:53:51（来源：[S1] 20260611_20260611_213741_5bf37530）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
