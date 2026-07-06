---
title: Session Crystallization 2026-06-23
type: compiled
domain: ai
category: Agent运行经验
sources: []
provenance:
  compiled_at: '2026-06-30T03:55:32+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: RemoteDisconnected: Remote end closed
      connection without response'
    latency_ms: 25167.65
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 12366.46
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
captured_at: '2026-06-23T07:23:30.674Z'
captured_via: capture-cli
ingested_at: '2026-06-23T07:23:39.531Z'
ingested_via: put_page
source_kind: put_page
---
# Session Crystallization 2026-06-23

## 摘要

本 session 记录了 2026 年 6 月 23 日的一系列持仓操作指令及 Agent 派工执行过程。核心内容包括：用户下达多笔融资买入指令，并明确简化了持仓操作派工流程——直接由青龙（qinglong）处理，跳过朱雀（zhuque）方案通道。执行过程中遭遇了青龙依赖的 zai 模型（GLM-5.2）HTTP 429 rate limit 故障，**经多次重试失败后****，最终通过白虎（baihu）本地兜底路径完成。同时，用户指定了青龙的 fallback 模型为 `deepseek/deepseek-v4-flash`，并统一了同日同标的同方向多笔交易的默认时间为 10:00:00。

## 关键信息

### 1. 持仓操作指令与执行

- **指令 1**：2026-06-23，融资买入 奥特维（688516.SH）1500 股。此为当日第二笔融资买入（第一笔为 09:30 @55.76 5500 股）[S1]。
- **指令 2**：2026-06-23，融资买入 高测股份（688556.SH）49700 股。被识别为 T+0 部分回补操作（当日已平仓 134231 股）[S1]。
- **执行结果**：指令 1 由青龙执行完成（账务已落，id=16506），但存在 trade_time 从 09:30 调整为 09:31 及 id=16505 跳号的情况[S1]。指令 2 因青龙依赖的 zai 模型持续 429 故障，经 3 次重试失败后，由白虎（baihu）本地兜底执行[S1]。

### 2. 派工流程简化与规则确立

- **简化规则**：用户明确指示“持仓操作直接走青龙处理就行了，不需要这么麻烦还要经过朱雀”。后续所有持仓操作派工均跳过朱雀方案通道，直接派青龙[S1]。
- **时间默认规则**：用户指定“9:30 到 15:00 之间哪个时间段写入都没问题。后面统一改成 10:00 吧”。后续同日同标的同 trade_type 的多笔交易，trade_time 默认使用 10:00:00，不再询问[S1]。
- **模型配置变更**：用户指令将青龙的 fallback 模型改为 `deepseek/deepseek-v4-flash`[S1]。

### 3. 故障与兜底路径

- **故障现象**：青龙在执行指令 2 时，其主模型 zai（GLM-5.2）连续 3 次触发 HTTP 429 rate limit，导致 0 工具调用即中断，DB 未改。尝试 `--resume` 重试后进入 TUI 模式退化，也未执行[S1]。
- **兜底路径**：根据 routing.md 规则（同类工具错 >=3 次停止重试），升级至白虎（baihu）本地兜底。白虎主模型为 Kimi K2.7，fallback 为本地 qwen27b（127.0.0.1:18085），不依赖 zai 服务[S1]。
- > [!stale] 素材中青龙的 fallback 模型配置（`google-gemini-cli`）在故障时未成功切换，与用户后续指令要求改为 `deepseek/deepseek-v4-flash` 存在冲突。用户指令是在故障发生后下达的，因此故障发生时 fallback 机制未生效[S1]。

### 4. 资金与持仓状态（执行过程中）

- **初始状态（指令 1 前）**：现金 1,111,884.38，融资负债 783,628.35，总资产 2,373,750.38，净资产 1,590,122.03[S1]。
- **指令 1 后**：持仓奥特维 7000 股（加权成本 @55.6713），融资负债增至 866,658.56[S1]。
- **指令 2 前**：高测股份持仓状态为 `pending_close`，股数为 0（当日已平仓 134231 股）。融资负债 866,658.56[S1]。

## 来源锚点

- [S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23) — `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133.md` — 原始分类：Agent运行经验

## 板块归类

- **Agent运行经验**

## 时间线

### 自动提取时间线

- 2026-06-02 — # Session Crystallization 2026-06-23（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23)）
- 2026-06-02 — 2026年6月23日，融资买入 高测股份 49700（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23)）
- 2026-06-02 — 2026年6月23日，融资买入 奥特维 1500股（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23)）
- 2026-06-02 — 【主公指令】2026-06-23，融资买入 高测股份 49700股（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23)）
- 2026-06-02 — 【主公指令】2026-06-23，融资买入 奥特维 1500股（来源：[S1] `macraw/ai/hermes-session/2026-06-23/crystallization-20260623_133` (Session Crystallization 2026-06-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
