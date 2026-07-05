---
title: 大象无形（SupremeFormless）— 模块结构、运行逻辑与技术架构
type: compiled
domain: ai
category: Agent与自动化系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:13:09+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts: []
  llm_provider: deepseek
  raw_file: macraw/ai/system-architecture/wiki-supremeformless-overview.md
  workflow: wiki_manager.compile
created: '2026-05-07'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
aliases:
- 大象无形
- SupremeFormless
source:
- gbrain://wiki/ai/supremeformless/overview
tags:
- 架构
- ai
- supremeformless
- wiki
- 系统架构
- 金融系统
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 大象无形（SupremeFormless）— 模块结构、运行逻辑与技术架构

## 摘要

SupremeFormless（中文名：大象无形）是 A 股数据、评分、组合、交易、分析的一体化 OpenClaw skill。它统一承接了原 `dxwx`（数据管道）与 `dayinxisheng`（组合交易）的金融业务能力，并将原 `回望` skill 作为 backtest 子模块并入。该系统不负责持仓决策（归主公），只做分析、建议与自动化执行。其核心职责包括数据采集、多维度评分、形态选股、组合管理、QMT 实盘交易以及基于回望的闭环进化。

**别名映射**：以后「大象无形」默认指向 `SupremeFormless`。

## 关键信息

### 1. 系统架构与职责边界

- **职责边界**：不负责 Wiki 编译和知识库管理（归 `memevo` skill），不负责持仓决策（归主公），只做分析、建议、自动化执行。
- **历史沿革**：统一承接原 `dxwx`（数据管道，已 superseded）与 `dayinxisheng`（组合交易，已 superseded）的金融业务能力，原 `回望` skill 已作为 backtest 子模块并入。
- **目录结构**：采用分层模块化设计，核心层包括：
    - `core/`: 公共基础层（配置、代码归一化、实时行情、组合风控、LLM 调用封装）。
    - `data/`: 数据采集层（爬虫、ETL 管道、实时价格同步）。
    - `scoring/`: 评分引擎层（三维评分、趋势评分、盈亏评分、调池规则）。
    - `stock_pool/`: 形态选股。
    - `portfolio/` & `portfolio_pool/`: 组合管理与持仓池管理。
    - `qmt/`: QMT 实盘模块（交易器、策略）。
    - `backtest/`: 回望回测模块（闭环验证、策略优化）。
- **数据库**：使用 PostgreSQL `supremeformless` 库，包含 `public`（主公持仓）、`sf`（AI 实盘）、`wisdom`（经验知识）三个 schema。

### 2. 核心运行逻辑与数据流

- **数据流总图**：数据源（Tushare/东方财富等）→ `data/crawlers/`（定时抓取）→ `data/pipeline/`（ETL 入库）→ `scoring/`（评分计算）→ `stock_pool/` & `portfolio/`（选股与分析）→ `qmt/strategies/`（实盘执行）→ `backtest/`（闭环进化）。
- **核心运行时流程**：
    - **盘前 (9:00-9:15)**：生成星选报告、检查数据新鲜度、预览交易计划。
    - **盘中 (9:30-15:00)**：实时同步行情、监控止盈止损、执行买卖委托。
    - **盘后 (15:00-18:00)**：持仓归因分析、回填交易记录、更新评分、运行回望验证。
- **定时任务**：系统通过 cron 定时任务驱动，例如 `b8925992`（星选分析报告，0 9 * * 1-5）和 `7200fc66`（回望-三策略自动监控）。

### 3. 评分体系与回望闭环进化

- **评分体系**：包含多个独立评分模块，通过“三评分联动调池”规则进行股票池管理。
    - **三维评分**：技术面、基本面、数据面、情绪面的加权评分 → `total_score`。
    - **趋势评分**：独立模块，基于 K 线形态、MACD 等趋势因子计算 `trending_score`，并带有 `is_valid` 标记。
    - **盈亏评分**：基于历史持仓盈亏数据计算 `pnl_score`。
    - **三评分联动调池规则**：基于 `total_score`、`trending_score`、`pnl_score` 三个维度判定股票在推荐池、备选池或淘汰池之间的升降级。当 `trending_score` 的 `is_valid=False` 时，跳过趋势维度，仅基于另外两个维度判定。
- **回望闭环进化**：通过 `backtest/` 模块实现策略的自动验证与优化。
    - 运行 `run_backtest_feedback.py --all` 触发全模块回望。
    - 对 QMT 策略、各评分模块、调池规则、形态选股进行只读验证（如计算 IC、分档胜率、参数 sweep）。
    - 生成优化报告，但**所有参数修改均需主公确认**后才可应用。

### 4. 系统铁律与关键约束

- **两套股票体系严禁混淆**：主公持仓（`public.` schema）与 AI 实盘（`sf.` schema）严格分离。
- **禁止手写 raw SQL 改账本**：必须通过 `scripts/record_trade.py` 进行账务写入。
- **股票代码必须带后缀**：统一使用 `XXXXXX.SH` / `XXXXXX.SZ` 格式。
- **Agent 不擅自改持仓结构**：所有持仓结构调整需主公确认。
- **QMT 同步必须仓位与资金同时同步**。
- **回望验证只读**：回望产生的优化建议需主公确认后才可应用。

## 来源锚点

- [S1] `macraw/ai/system-architecture/wiki-supremeformless-overview` (大象无形（SupremeFormless）— 模块结构、运行逻辑与技术架构) — `macraw/ai/system-architecture/wiki-supremeformless-overview.md` — 原始分类：Agent与自动化系统

## 板块归类

- Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-02 — **历史沿革**：本模块统一承接原 `dxwx`（wiki-dxwx-2026-04-23，已 superseded）与 `dayinxisheng`（wiki-dayinxisheng-2026-04-23，已 superseded）的金融...（来源：[S1] `macraw/ai/system-architecture/wiki-supremeformless-overview` (大象无形（SupremeFormless）— 模块结构、运行逻辑与技术架构)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
