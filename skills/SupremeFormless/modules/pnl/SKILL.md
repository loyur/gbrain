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

## T+0 成本公式实现位置（2026-06-23 实战高测股份 bug）

T+0 模式（日内卖出后买回同股，15:00 前）下 cost 计算分两路：

1. **全清后 buyback（`old_shares == 0`）**：调 `_calculate_t0_buyback_cost`（realized_pnl.py line 554-572）
   - 公式：`adjusted_total = existing_total_cost + buy_gross_amount + deferred_cost`；`cost = adjusted_total / buy_shares`
   - `deferred_cost = matched_original_cost - matched_sell_amount`（保留早 6-22 末 cost - 卖价的浮亏）
   - **结果**：cost 继承 6-22 末 cost（含 T+0 浮亏）—— 主公预期 ✓

2. **Partial sell+buyback（`old_shares > 0`）**：在 `realized_pnl.py` line 1167-1180
   - 公式：`(old_cost × old_shares + gross_buy_amount) / new_shares_after`（**buy 加权平均**）
   - **结果**：cost 走 buy 加权平均，**丢失 6-22 末 cost 继承**（主公 6-23 实战发现——高测股份 4 笔 buyback 11.76-11.80 共 78500 股合并 cost 11.9791，应为 12.2526）

**修复方向**（待朱雀研究方案 + 青龙改 realized_pnl.py，2026-06-23 在跑）：
- partial sell+buyback 分支应继承 `existing_total_cost` 累加 `(买价 - 加权卖价)`，最终合并 cost = 6-22 末 cost
- 或在每次 buyback 累加 cost 基础（"cost 基础累加"公式），而不是 buy 加权覆盖
- 影响范围：所有 partial sell+buyback 场景（old_shares > 0 + T+0 模式）当前 cost 偏低

详细 bug 描述与修法：见 `skills/SupremeFormless/portfolio_pool/SKILL.md` Pitfall 7。

## Pitfall 8：跨日 carry 消耗使用历史 sell_cost_before 而非当前持仓成本

**场景**：跨日 T+0 模式（前一天卖、后一天买回），`pending_carry` 表中 `sell_cost_before` 字段记录了**卖出时点**的原始持仓成本。而 buyback 买回时如果有 `old_shares > 0`（买回后仍有仓位延续），重算 `matched_original_cost` 时如果继续用 `sell_cost_before` 会导致 cost 锚定在历史值，丢失持仓期间 cost 漂移（如前一天的 T+0 浮亏修正）。

**修复（2026-07-03）**：在 `realized_pnl.py` line 1166-1169 插入判断——
```python
if old_shares > 0:
    effective_cost = float(old_cost)
    sell_cost_before = effective_cost
```
即跨日 carry 用**当前持仓成本 `old_cost`**（已含历史 T+0 修正）而非卖出时的 `sell_cost_before`。

**要点**：
- `old_shares > 0` 是区别条件：当日 cleared（`old_shares == 0`）场景的 buyback 仍然走 T+0 公式，不受影响。
- 该判断只在 `sell_cost_before is not None` 的分支内，不干扰 `from_events` 回退路径。
- `matched_original_cost` 下游用于 `deferred_cost` 计算，所以修正 sink cost 后整个 cost 链都得到正确值。

详见 `references/cross_day_carry_cost_fix.md`。

## 验证清单

- [ ] 核对同一笔交易使用幂等键（`source_trade_id`）避免重复写入。
- [ ] `calc_sell_cost >= calc_trade_fee`（卖出含印花税）。
- [ ] `fetch_pending_carry_rows` 在 `pending_carry` 表不存在时仍能回退读取 `portfolio_capital_events`。
- [ ] `record_trade` 被调用后，持仓成本、现金、已实现盈亏、资金事件字段更新一致。
