# 跨日 carry 消耗使用历史 sell_cost_before 而非当前持仓成本

## 发现场景

跨日 T+0 模式：T-1 日卖出 128200 股（cost=12.2526），T 日买回 130760 股。

T 日消费 `pending_carry` 时，`sell_cost_before` 字段记录了卖出时点（T-1）的原始持仓成本 12.2526。
由于 T-1 的卖出产生了 T+0 浮亏且已通过 `carry_amount` 记录在 `pending_carry` 中，
但 `matched_original_cost = sell_cost_before × match_s` 会使用**历史 sell_cost_before** 而非**当前持仓成本 old_cost**。

当 `old_shares > 0`（买回后仓位延续，即跨日场景），`sell_cost_before` 已不代表当前真实成本。

## 修复前行为

```python
# 总是使用 pending_carry 中的 sell_cost_before（历史卖出时点成本）
matched_original_cost += Decimal(str(sell_cost_before)) * Decimal(str(match_s))
```

后果：`matched_original_cost` 锚定在历史值，`deferred_cost` 计算失准，最终 cost 偏离预期。

## 修复后行为

```python
# 跨日 carry（old_shares > 0）：用当前持仓成本替代历史 sell_cost_before
if old_shares > 0:
    effective_cost = float(old_cost)
    sell_cost_before = effective_cost
matched_original_cost += Decimal(str(sell_cost_before)) * Decimal(str(match_s))
```

**关键逻辑**：`old_cost` 是当前 `portfolio_holding` 中的 `cost_price`，已含历史 T+0 修正、日内浮动盈亏等继承。用 `old_cost` 替代 `sell_cost_before` 后，`matched_original_cost` 反应真实持仓成本，`deferred_cost` 链得到正确值。

## 边界

| 条件 | 行为 | 说明 |
|---|---|---|
| `old_shares == 0` | 不改 `sell_cost_before` | 当日 cleared buyback，走 `_calculate_t0_buyback_cost` 独立公式 |
| `old_shares > 0` | 覆盖 `sell_cost_before` = `old_cost` | 跨日 carry，需继承持仓期间 cost 漂移 |
| `from_events` && 无 `sell_cost_before` | 不改 | 走 else 分支的回退逻辑，不受影响 |

## 文件位置

- 修复代码：`modules/pnl/realized_pnl.py` line 1166-1169
- commit：`fix(portfolio): use current holding cost instead of historical sell_cost_before for cross-day T+0 carry` (bbd68878)
- 测试：`tests/test_realized_pnl_t0_cost.py`（6 cases all pass, incl. `test_intraday_t0_cost_with_multi_day_carry`）
