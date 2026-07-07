---
name: portfolio-accounting-rules
description: SupremeFormless 持仓账务核算规则 — 总资产公式、T+0 成本修正、账务调整工作流
---

# 持仓账务核算规则

## 总资产公式（主公 2026-06-25 确认）

```
总资产 = 现金 + Σ(持仓市值)    // 持仓市值按市价非成本价
可用保证金 = 可用融资负债额度
可用保证金 : 可用资金 = 1 : 1
```

无 active 持仓时：`总资产 = 现金`。

`portfolio_cash_balance` 的 `total_assets` / `net_assets` 由脚本维护；主公指定修正时：
```sql
UPDATE public.portfolio_cash_balance
SET total_assets = <value>, net_assets = <value>
WHERE ts_code = 'FUND_CASH';
-- 同时写 stock_operation_log
```

## T+0 成本继承公式

**正确的 T+0 公式（`_calculate_t0_buyback_cost`，`realized_pnl.py` line 558-576）：**
```
deferred_cost = matched_original_cost - matched_sell_amount
adjusted_total = existing_total_cost + buy_gross_amount + deferred_cost
cost = adjusted_total / buy_shares
```

其中 `deferred_cost` 是卖出时被锁定的浮亏/浮盈。当卖价 > 成本时 `deferred_cost` 为负（降低买回成本），卖价 < 成本时 `deferred_cost` 为正（升高买回成本）。

**核心原则：** 日内买回应继承原成本（包含当天已锁定盈亏），不是简单的买入均价。

### 公式选择逻辑（realized_pnl.py line 1208-1237）

代码根据持仓和 carry 信息选择路径：

| 条件 | 公式 | 场景 |
|---|---|---|
| carry_consumed AND (old_shares==0 OR matched_original_cost>0) | T+0 公式（含 deferred_cost） | 全清+buyback、partial buyback 含成本信息 |
| carry_consumed AND old_shares>0 AND matched_original_cost==0 | T+0 公式（用 fallback_carry_amount） | pending_carry 无 cost_before |
| carry_consumed AND old_shares>0 | 加权平均 (old_total + buy) / new | 信息不足的回退 |
| 无 carry | 保持 new_avg_cost | 普通加仓 |

### 历史修复验证（2026-07-03 全量审计结论：全部在位）

| Commit | 修复 | 影响行 |
|---|---|---|
| 79565587 (6-23) | partial sell+buyback 从 `old_shares>0` 改为 `matched_original_cost>0` 走 T+0 | line 1208 |
| dc85d536 (6-24) | 净收入比例用 `original_carry_shares`（`sol.shares`）而非递减后的 `carry_shares` | line 1084/1166 |
| e36a9a44 (6-29) | 移除时间过滤 + `matched_original_cost==0` 回退分支 | line 1090-1091/1217-1230 |
| 43b6e39e (6-26) | partial sell 剩余成本用 `removed_cost` 而非 `net_proceeds` | line 1307 |
| a4f5190d (7-01) | `_is_before_t0_deadline` 从 `<` 改为 `<=` | line 341 |

### Pitfall: 跨日 carry 消耗使用历史 sell_cost_before（2026-07-03 深度定位）

**首次偏差交易日**：2026-06-24（高测股份 688556.SH）

**位置**：`realized_pnl.py` line 1081（SELECT）+ line 1163-1166（使用）

**问题描述**：跨日 T+0 场景下，当 `pending_carry` 在**次日**被消费时，代码 JOIN `stock_operation_log` 读取 `sol.cost_before AS sell_cost_before`（line 1081）。这个值是**卖出时点的**历史持仓成本，后续该股票当日的 T+0 调整（买回、加权修正、手动修正）**不会**同步更新 `stock_operation_log` 中 sell 记录的 `cost_before`。

**触发条件**：
- 当天 T+0 卖出 + 买回（成本被修正）
- 新的买回形成跨日持仓到次日
- 次日再次卖出时，消费前一天的 `pending_carry`
- 循环读取 `sell_cost_before` 导致偏差持续传递

**偏差传递**：
```
6-22收盘 cost=12.2526  →  6-23 T+0 修正为 11.9791
→ 6-24 consume carry 时读到 sell_cost_before=12.2526（脏数据！）
→ matched_original_cost 被高估 0.2735/股
→ T+0 公式输出 cost 错 → 后续逐日叠加放大
```

**修法方向**：在 carry 消耗循环（line 1162-1166）中，跨日 carry 不应使用 `sell_cost_before`，而应使用当前持仓 `old_cost`（entry 时从 `portfolio_holding` 读取的 `cost_price`）：

```python
# 在 line 1162-1165 之间插入跨日修正
if old_shares > 0 and pr.get('sell_cost_before') is not None:
    # 跨日 carry：sell_cost_before 是卖出的历史成本，已过期
    # 应使用当前持仓成本 old_cost 计算 matched_original_cost
    effective_cost = float(old_cost) if old_cost else float(sell_cost_before)
    # 仍使用 sell_net_proceeds 作为 matched_sell_amount
    # matched_original_cost 基于当前持仓成本而非历史成本
else:
    effective_cost = float(sell_cost_before)
```

**验证方法**：检查 `pending_carry.sell_trade_time` 是否早于当前 `trade_time` 的同日清晨。如果不同天，则 `sell_cost_before` 一定过期。

---

### Pitfall: capital_events + pending_carry 双重消耗（2026-07-03 发现+修复）

**位置**：`realized_pnl.py` line 1099-1132

**问题描述**：`portfolio_capital_events` 查询**无条件执行**且结果追加到 `pending_rows`。当 `pending_carry` 和 `capital_events` 同时记录同一批卖出时，carry 消耗循环重复处理。

**触发条件**：`pending_carry.carry_shares` 总和 < `buy_shares` 时，剩余买量从 `capital_events` 的重复条目中再次消耗。

**修复方案**（commit `707dd610`）：
```python
# 只在 pending_carry 未覆盖时从 capital_events 补充
if old_shares == 0 or not pending_rows:
    carry_rows = _query_capital_events(...)
else:
    carry_rows = []
```

## 手工成本修正工作流

当 `record_trade.py` 的 T+0 cost 继承有偏差，主公发现成本不对时：

1. **查当前持仓**：`SELECT shares, cost_price, status FROM portfolio_holding WHERE ts_code='<CODE>' AND status='active'`
2. **确定是否当天 T+0**：查询 `stock_operation_log` 看是否有同一天的双向操作
3. **计算正确成本**：用 T+0 公式反推正确的开市前成本
   - 从系统给出的 wrong cost 反推开市前成本（用 `new_cost * new_shares - buy_gross + total_sell_net` 反算 `old_cost * old_shares`）
   - 确认主公给出的正确成本对应的开市前成本
   - 差异即是之前某次 T+0 未正确继承的累积
4. **更新持仓**：走 Master 成本修正流程（直接 UPDATE `portfolio_holding.cost_price` + 写 `stock_operation_log`）
5. **追踪真正的根因**：如果偏差来自累积而非今天，需要回溯多日的 `stock_operation_log` 逐笔验证每个 T+0 公式的选择和计算

**边界：**
- 只改 `portfolio_holding.cost_price`，不改 `stock_trades`
- 成本变动不影响 `portfolio_cash_balance`（总资产=现金+持仓市值，不依赖成本价）
- 操作日志必须写
- **已知模式**（2026-07-03 高测）：今日 T+0 公式可能正确，但继承的起点成本已偏差。需回溯到第一次偏差的交易日，而不是修正今日就完事。

## 修复已清仓记录的数据遗留（`status='closed'` 但 `shares>0` 的记录清零）

当 `portfolio_holding` 表中存在 `status='closed'` 但 `shares` 字段仍为正值的记录时，这些记录会干扰持仓查询（通过 `shares>0` 筛选时误判为当前持仓）。

### 允许直接 SQL UPDATE 的例外

与「交易录入禁止手工改库」不同，**修复已清仓记录的数据残留**不属于交易操作——不修改 active 持仓、不修改现金、不影响 T+0 逻辑。因此：

- ✅ **允许直接 SQL UPDATE** `SET shares=0`（不影响 `cost_price`、`status` 等其他字段）
- ✅ 无需经过 `record_trade.py`
- ⚠️ **必须写 `stock_operation_log` 留审计记录**（`operation_type='data_repair'`，备注描述修复内容）

### 执行流程

1. **先查**要修复的记录：
   ```sql
   SELECT id, ts_code, name, shares, cost_price, status
   FROM public.portfolio_holding
   WHERE ts_code = '<TS_CODE>' AND status = 'closed' AND COALESCE(shares, 0) > 0;
   ```

2. **确认**这些记录的 `status='closed'` 是预期的（已清仓），shares 为正数是历史遗留问题。

3. **执行修复**（shares 清零，保留其他字段不变）：
   ```sql
   UPDATE public.portfolio_holding
   SET shares = 0, update_time = NOW()
   WHERE ts_code = '<TS_CODE>' AND id IN (<id_list>) AND status = 'closed';
   ```

4. **写操作日志留审计**：
   ```sql
   INSERT INTO public.stock_operation_log
   (ts_code, operation_type, price, shares, trade_fee, trade_time, notes)
   VALUES ('<TS_CODE>', 'data_repair', 0, 0, 0, NOW(),
           '数据遗留修复: closed 记录 shares 清零 (ids: <id_list>)');
   ```

5. **核验无残留**：
   ```sql
   SELECT count(*) FROM public.portfolio_holding
   WHERE ts_code = '<TS_CODE>' AND status = 'closed' AND COALESCE(shares, 0) > 0;
   -- 期望: 0
   ```

### 与「禁止手工改库」Red Line 的关系

详见 `supremeformless-portfolio-pool` skill 的「边界：与 Pitfall 2（禁止手工改库）的关系」表。本修复场景在此表中列为允许直接 SQL UPDATE 的特例。

## 相关参考

- `supremeformless-modules-pnl` skill 的 T+0 成本公式章节（代码级实现位置与公式选择）
- `supremeformless-portfolio-pool` skill 的 Pitfall 7（原 6-23 bug 记录）
- `references/t0_cost_inheritance_analysis_20260703.md`（完整 7-03 追踪报告）
- `references/t0-correction-case-2026-06-25.md`（6-25 手工修正案例）
- `references/data-repair-closed-shares-2026-07-07.md`（7-07 已清仓记录 shares 清零实战案例）