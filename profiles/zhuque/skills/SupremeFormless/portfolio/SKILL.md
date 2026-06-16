---
name: supremeformless-portfolio
description: 当需要分析 SupremeFormless 主公持仓组合、现金、资产快照、盈亏归因、持仓风险或组合报告，以及记录必要的归因数据（如 PnL 归因、现金余额、资本事件、持仓快照）时使用。
---

# Portfolio 组合分析模块

`portfolio` 面向持仓组合的归因分析和报告。主要提供只读查询能力，同时包含必要的归因数据写入（记录关键归因数据，非账务修正）。涉及人工买卖记录或成本改写时，切换到 `portfolio_pool`。

## 入口

- 组合归因：`skills/SupremeFormless/portfolio/attribution/`
- 现金事件：`skills/SupremeFormless/portfolio/attribution/cash.py`
- 资产快照：`skills/SupremeFormless/portfolio/attribution/snapshot.py`
- PnL 归因：`skills/SupremeFormless/modules/pnl/realized_pnl.py`
- 风险工具：`skills/SupremeFormless/core/portfolio_risk.py`

## 权限说明

- **只读分析**：持仓查询、盈亏归因、风险计算等分析操作。
- **必要写入**：`attribution` 子模块提供 4 个写入函数，用于记录归因数据：
  - `write_pnl_attribution` — 记录 PnL 归因结果
  - `write_cash_balance` — 记录现金余额快照
  - `log_capital_event` — 记录资本事件（出入金等）
  - `write_holding_snapshot` — 记录持仓快照
  这些写入是归因分析的必要数据记录，不属于"顺手修账"。
- 持仓表现价必须使用实时行情或明确标注非实时。
- 归因结论应区分价格波动、新闻情绪、资金流向和交易行为。

## 输入

- 组合持仓与历史快照：`portfolio/attribution`、`public.portfolio_holding`
- 现金与事件：`public.portfolio_cash_balance`、`public.portfolio_capital_events`
- 报表与风控入口：`portfolio/attribution` 下的快照参数、时间窗
- 市场价格与指数时点：来自 `core` 的统一行情模块

## 输出

- 组合归因文本与结构化明细（PnL 分解、资产快照）
- 风险与仓位健康指标（可复用于 backtest/monitor/报告）
- 写入审计：归因记录与现金余额更新动作

## 禁止事项

- 不进行交易成本、买卖指令与账务手工修订。
- 不把 `attribution` 写入结果当作交易授权。
- 不混用 `portfolio` 与 `portfolio_pool` 的职责边界。

## 核验清单

- [ ] 已确认当前任务不需要账务写入（买卖记录、成本改写等）。
- [ ] 已说明数据时间点和价格口径。
- [ ] 发现账务异常时只报告，除非主公明确要求修复。
