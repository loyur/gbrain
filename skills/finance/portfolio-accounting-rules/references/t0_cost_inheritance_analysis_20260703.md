# T+0 日内回转成本继承链路分析 (2026-07-03)

> 高测股份 688556.SH — 系统成本 12.728 vs 主公确认 11.172

---

## 完整链路

```
record_trade.py (入口)
  └─ realized_pnl.record_trade(...)
       ├─ 读持仓 → old_shares, old_cost (line 909-925)
       ├─ 算加权平均 new_avg_cost (line 956-960)
       ├─ 写 trade 流水 + operation_log (line 964-1020)
       ├─ 更新持仓为 new_avg_cost (line 1022-1044)
       ├─ _is_before_t0_deadline? (line 1047)
       ├─ 加载 pending_carry (line 1048-1097)
       │    old_shares=0 → 全部 pending（无日期过滤）
       │    old_shares>0 → 同日期 pending (line 1088-1094)
       ├─ 加载 capital_events（无条件，line 1099-1113）★次级bug
       ├─ 追加 capital_events 到 pending_rows (line 1116-1132) ★
       ├─ 消耗 carry 循环 (line 1139-1193)
       └─ 公式选择 → _calculate_t0_buyback_cost / 加权平均 (line 1208-1237)
```

## 反算验证

### 今日交易数据

- 卖 3 笔：12,618@12.65 + 41,049@12.612 + 11,333@12.600 = **65,000 股**
- 买入：71,000@12.648（融资买入）
- 卖出净收入合计 ≈ 819,602.70 元

### 反向推导

| 场景 | 推导开市前成本 | 最终成本 |
|---|---|---|
| 系统产出 | ~12.70 | **12.728** |
| 主公确认 | ~11.00 | **11.172** |
| 偏差量 | +1.70/股 | +1.556/股 |

开市前成本 ~11.00 时：卖出盈利 ~104,800 元 → `deferred_cost = -104,800` → 新成本 = (0 + 898,008 - 104,800)/71,000 = **11.172** ✓  
开市前成本 ~12.70 时：卖出亏损 ~13,400 元 → `deferred_cost = +13,400` → 新成本 = (0 + 898,008 + 13,400)/71,000 = **12.84**（≈12.728）  

### 结论

**根因不在今天。** 今日的 T+0 公式选择正确，但继承的起点成本已经偏差了 ~1.70/股。成本漂移来自之前某次 T+0 未正确继承。

---

## 根因定位（2026-07-03 回溯查明）

### 首次偏差交易日：2026-06-24

| 项目 | 值 |
|---|---|
| 6-23 收盘持仓 cost（operation_log 最后笔 buy 的 cost_after） | **11.9791** |
| 6-24 第一笔 sell 76,226@11.66 的 cost_before | **12.2526** |
| **首次偏差** | **+0.2735/股** |
| 6-24 开盘仓位 128,200 股偏差总额 | **35,062.70 元** |

### 触发交易

融资平仓 76,226 股 @ 11.66（`stock_trades.id=16516`, `stock_operation_log.id=1768`）

### 代码级根因

**位置**：`realized_pnl.py` line 1081 + 1163-1166

**SELECT 语句（line 1076-1092）**：
```sql
SELECT
    pc.id, pc.carry_shares, pc.carry_amount,
    sol.shares_before AS sell_shares_before,
    sol.cost_before AS sell_cost_before,     -- ← 问题来源！
    sol.price AS sell_price,
    sol.net_proceeds AS sell_net_proceeds,
    sol.shares AS original_carry_shares
FROM public.pending_carry pc
LEFT JOIN public.stock_operation_log sol
  ON sol.source_trade_id = pc.source_trade_id
WHERE pc.ts_code=%s
  AND pc.status='pending'
  AND DATE(COALESCE(pc.sell_trade_time, pc.created_at))=%s  -- 同日期过滤
```

**消耗循环（line 1163-1166）**：
```python
sell_cost_before = pr.get('sell_cost_before')
# ...
if sell_cost_before is not None and sell_price is not None:
    matched_original_cost += Decimal(str(sell_cost_before)) * Decimal(str(match_s))
```

**根因机制**：

1. `pending_carry` JOIN `stock_operation_log` 读取的 `sol.cost_before` 是**卖出时点**的持仓成本
2. 6-23 卖出时，持仓成本为 **12.2526**（6-22 建仓成本）
3. 6-23 后续的 T+0 买回将成本修正为 **11.9791**（T+0 公式 + 手动修正）
4. `stock_operation_log` 中 sell 记录的 `cost_before` 是**写入即冻结**的，不会随后续 T+0 调整而更新
5. 6-24 消费 6-23 的 `pending_carry` 时，代码从 `sol.cost_before` 读到 **12.2526**，而非正确的 **11.9791**
6. `matched_original_cost` 被高估 → `deferred_cost` 错误 → T+0 公式输出成本偏高 **0.2735/股**

### 偏差放大路径

```
6-24 首次偏差 +0.2735/股
  → T+0 公式继承，偏差在 6-24 多笔 T+0 buyback 中被放大
    → 6-25 主公手动修正（11.4962→9.462），但修正不彻底
      → 6-26 T+0 继承残留偏差（10.7651→9.9680）
        → 6-29 T+0 继续继承（9.9680→cost 偏 ~10.3270）
          → 6-30 T+0 继续（10.1560→...）
            → 7-02 加权买入继承 12.6968（含偏差 ~+1.70/股）
              → 7-03 系统 12.728 vs 主公 11.172 = **+1.556/股**
```

### 对比：如果成本正确（无偏差）的 7-03 结果

正确开市前成本 ~11.00 → 卖出盈利 ~104,800 元 → `deferred_cost = -104,800`
→ 新成本 = (0 + 898,008 - 104,800) / 71,000 = **11.172** ✓

---

## 发现的次级 Bug

### capital_events + pending_carry 双重消耗

**位置**：`realized_pnl.py` line 1099-1132

**状态**：`portfolio_capital_events` 查询无条件执行，结果追加到 `pending_rows`。当 pending_carry 已经覆盖同批卖出时，capital_events 的条目造成重复消耗。

**触发**：`pending_carry.carry_shares` 总和 < `buy_shares`。

**修复建议**：
```python
if old_shares == 0 or not pending_rows:
    carry_rows = _query_capital_events(...)
else:
    carry_rows = []
```

---

## 历史修复验证（全部在位有效）

| Commit | 修复内容 | 状态 |
|---|---|---|
| 79565587 | partial sell+buyback 走 T+0 公式（matched_original_cost>0） | ✅ line 1208 |
| dc85d536 | original_carry_shares 分母 + 时间过滤 ≤ | ✅ line 1084/1166 |
| e36a9a44 | 移除时间过滤 + fallback 回退分支 | ✅ line 1090/1217 |
| 43b6e39e | remaining_cost 用 removed_cost 非 net_proceeds | ✅ line 1307 |
| a4f5190d | ≤15:00 判定 | ✅ line 341 |
