---
name: supremeformless-modules-strategies
description: 当需要买入、仓位分配、止盈止损三类策略算子时使用；只产出建议与信号，不直接执行交易。
---

# Strategies 子模块

`strategies` 提供纯策略算子，用于把统一特征向量转为买入/加仓/卖出建议，最终由上层 `qmt/portfolio/monitor` 决定执行路径。

## 职责

- `buy_strategy.py`：市场环境识别与买入信号打分，输出候选集与优先级。
- `capital_management.py`：基于账户状态与市场环境计算买入力度（单笔预算、仓位上限、市场环境系数）。
- `stop_loss_profit.py`：买后退出规则与止盈止损信号生成（含可选 ATR 风险预算）。
- 暴露两个辅助函数：
  - `calc_atr_position_size(...)`
  - `calc_atr_stop(...)`

## 入口

- `modules/strategies/buy_strategy.py`（已迁移至 `backtest/strategies/buy_strategy.py`）
- `modules/strategies/capital_management.py`（已迁移至 `backtest/strategies/capital_management.py`）
- `modules/strategies/stop_loss_profit.py`（已迁移至 `backtest/strategies/stop_loss_profit.py`）
- 包入口：`modules.strategies`（`__init__.py`）

## 输入

- `BuyStrategy.assess_market_environment(market_data)`：
  - 情绪/指数涨跌/涨停跌停计数等市场快照。
- `BuyStrategy` 生成/过滤流程：
  - `stock` 结构包含 `trend_score`、`pnl_score`、`bias_pct`、`vol_ratio` 等字段。
- `CapitalManagement.calculate_position_sizes(...)`：
  - `buy_signals`（候选列表）、`available_cash`、`current_positions`、`account_state`、`market_environment`。
- `StopLossProfitStrategy.generate_sell_signals(...)`：
  - `positions`（持仓快照）和可选 `market_data`。

## 输出

- 买入建议：包含 `action`（`buy`）、`ts_code`、目标 `shares`、`position_pct`、`reason`、`env_factor` 等字段。
- 仓位建议：每只股票建议买入金额/股数，确保总额度不超总仓位约束。
- 卖出/观察信号：
  - `action`（`sell` / `observe`）
  - `trigger_type`（`hard_stop` / `ma60_stop` / `trailing` / `bias_profit_take` 等）
  - `stop_price`、`priority`、`profit_pct`、`reason`。
- 辅助函数返回:
  - `calc_atr_position_size`：`int`（A 股手数级别）。
  - `calc_atr_stop`：动态止损价（数值）。

## 禁止事项

- 策略模块不直接写库、不改数据库 schema、不中转发起 QMT 委托。
- 不在算子内执行邮件/消息推送或 cron 调度。
- 不在缺失关键字段时硬失败，须按既定降级返回 `observe/hold`。

## 验证清单

- [ ] `BuyStrategy` 在市场环境为弱势时默认不允许买入。
- [ ] `CapitalManagement` 输出的 `shares` 与 `position_pct` 满足单股/总仓位约束。
- [ ] `StopLossProfitStrategy` 的 `hard_stop` 具有最高优先级。
- [ ] 输入缺失 MA/Bias 时，策略降级策略不抛异常且给出可审计结果。
- [ ] 任何信号都以“建议/条件驱动”为主，不直接产生执行命令。

