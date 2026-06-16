# 持仓成本规则与 Carry 状态机

## 核心原则
部分卖出时**不立即确认**已实现盈亏，而是生成待回补的 `pending carry`。carry 与剩余持仓账面成本分开维护。

## 状态机逻辑

### 卖出时（任一持仓部分卖出）
- 先按卖出股数从当前持仓中**等比例移除**对应 `cost_value`
- 生成 `pending carry`：本质是 `net_proceeds - removed_cost`
- `carry` 使用已实现盈亏口径：`carry > 0` = 卖出盈利，`carry < 0` = 卖出亏损
- 剩余持仓的 `cost_per_share` **保持原口径**，不会因为这次部分卖出被立即重算
- `pending carry` 只是挂起盈亏，**不是** `public.portfolio_holding.cost_value` 的一部分

### 15:00 前买回
- 买回时优先消耗 `pending carry`
- 若买回数量 ≥ 待回补数量：对应 carry 全部清算，剩余 carry 清零
- 若买回数量 < 待回补数量：只消耗匹配部分，未匹配 carry 继续挂起
- 被回补的买入仓会吸收对应 carry；核心口径是 **carry 跟着回补仓走**，不是回头重算老仓剩余成本

### 15:00 后（收盘了结）
- 若收盘时**仍有持仓**：未回补 carry 不再挂起，直接并入剩余持仓 `cost_value`
  - `carry > 0`（卖出盈利）→ 剩余持仓成本下降
  - `carry < 0`（卖出亏损）→ 剩余持仓成本上升
- 若收盘时**已无持仓**：carry 转为 realized event，写入 `public.portfolio_capital_events`
  - `carry > 0` → `realized_profit`
  - `carry < 0` → `realized_loss`

## 账面 remaining cost vs 挂起 carry 的区别
- `remaining cost`：当前持仓的账面成本，体现在 `public.portfolio_holding`
- `pending carry`：等待回补或收盘了结的挂起盈亏，运行时由 carry 状态机维护
- 挂起期间，`pending carry` **不属于**账面持仓成本
- 已实现盈亏以 carry 状态机最终落账结果为准

## 完全清仓规则
- `realized_pnl` 只在**完全清仓**时记录（剩余股数 = 0 且无当天买回）
- `realized_pnl = 卖出净值 - 持仓总成本`（卖出净值 = 卖出收入 - 交易费 - 卖出印花税）
- realized_pnl 写入 `public.portfolio_capital_events`（event_type='realized_profit' 或 'realized_loss'，`affects_available_cash = false`）

## 日内买回规则（同股同日买卖）
- 卖出后当天买回相同股票：position 未真正了结，不记 realized_pnl
- 买回时优先吸收已挂起的 signed carry
  - `carry > 0`（递延盈利）→ **降低**新买回仓成本
  - `carry < 0`（递延亏损）→ **抬高**新买回仓成本
- 买回后持仓继续，盈亏在 `public.portfolio_holding` 中按正常公式更新
- 已了结亏损只在该股真正清仓时才记录

## 交易成本规则
- 交易费率：`FEE_RATE = TRADE_FEE_RATE = Decimal("0.000135")` = **0.0135%**（单向，基于 `stock_trades` 全量重建后反算）
- 卖出印花税率：`STAMP_TAX_RATE = Decimal("0.0005")` = **0.05%**（仅卖出计入成本）
- 买入实扣：交易额 + 交易费
- 卖出实收：交易额 - 交易费 - 卖出印花税，从持仓总成本中扣除
- 股票卖出收入必须扣除交易费与印花税后计入 `public.portfolio_cash_balance.cash_amount`

## 提取盈利规则
- 记录在 `public.portfolio_capital_events`（event_type='profit_extraction'，`affects_available_cash = true`）
- 提取盈利会减少可用资金和总资产
- **提取盈利必须同步扣减** `public.portfolio_cash_balance.cash_amount`

## 表结构说明
- `public.portfolio_holding`：只存股票持仓；核心字段 `ts_code / name / shares / cost_price / current_price / pnl / pnl_pct / update_time`
- `public.portfolio_cash_balance`：固定 `ts_code='FUND_CASH'`，金额写在 `cash_amount`
- `public.portfolio_capital_events`：记录已了结盈亏、提取盈利等资金事件
- `public.stock_trades`：记录买卖流水
- **`FUND_CASH` 不再存在于 `public.portfolio_holding`**
