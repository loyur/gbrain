---
name: supremeformless-modules-pnl
description: 当需要进行盈亏核算、交易成本核算、待冲提取/待冲清理账务归集时使用；不用于行情抓取、调度或实盘下单。
---

# PnL 子模块

`pnl` 负责主公账务侧的盈亏与交易成本计算，提供可复用的接口给回测、报表和 `modules/operations` 的复核链路。

## 职责

- `record_trade`：统一处理单笔买卖的仓位/现金/交易记录变更（含 `source_trade_id` 幂等控制与异常回退）。
- `fetch_today_realized_rows`：按交易日读取当日已实现盈亏事件（供日报/复盘）。
- `fetch_pending_carry_rows`：读取待冲提取记录（`pending_carry` 或兼容 `portfolio_capital_events`）并补齐持仓字段。
- `calc_trade_fee` / `calc_sell_cost`：按费率标准计算买入佣金与卖出总费用。
- `ensure_schema`：按需创建 PnL 账务相关表与索引，保证调用链可安全重入。

## 入口

- `modules/pnl/realized_pnl.py`
- `modules/pnl/trade_costs.py`
- 包入口：`modules.pnl`（`__init__.py`）

## 输入

- `record_trade(...)`：
  - `conn`：PostgreSQL 连接对象（`psycopg`）。
  - `ts_code/name/action/shares/price`：交易标的与价格/股数基础信息。
  - `trade_time`（可选）：交易时间，缺省为 `datetime.now()`。
  - `force_clear`：是否强制清仓处理。
  - `source_trade_id`：幂等键（缺省自动生成 UUID）。
  - `fund_source`：资金来源标签（用于 margin/normal 计价分流）。
- `fetch_today_realized_rows(conn, target_date)`：
  - `target_date: date`
- `fetch_pending_carry_rows(conn)`：无额外参数
- `calc_trade_fee(shares, price)` / `calc_sell_cost(shares, price)`：`shares` 为整数，`price` 为数值文本均可。

## 输出

- `record_trade`：返回 dict，含关键变更摘要（`ts_code`、`trade_type`、`source_trade_id` 等），并持久化以下副作用：
  - `public.stock_trades / public.portfolio_holding / public.stock_operation_log / public.portfolio_capital_events` 相关更新。
- `fetch_*`：返回结构化 `list[dict]`，字段保持可序列化、可供 JSON 中间产物传递。
- 成本函数：返回 `Decimal`，保留到分位小数。

## 禁止事项

- 不在此层直接发起 QMT/券商 API 调用。
- 不在此层做行情抓取、爬虫、文本理解。
- 不允许直接修改外部账户（非 `SupremeFormless` 自有账务表）或注入未核对参数。

## 验证清单

- [ ] 核对同一笔交易使用幂等键（`source_trade_id`）避免重复写入。
- [ ] `calc_sell_cost >= calc_trade_fee`（卖出含印花税）。
- [ ] `fetch_pending_carry_rows` 在 `pending_carry` 表不存在时仍能回退读取 `portfolio_capital_events`。
- [ ] `record_trade` 被调用后，持仓成本、现金、已实现盈亏、资金事件字段更新一致。
