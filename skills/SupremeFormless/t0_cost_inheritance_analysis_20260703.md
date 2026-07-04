# T+0 日内回转成本继承链路分析报告 (2026-07-03)

> 高测股份 688556.SH — 系统成本 12.728 vs 主公确认 11.172

---

## 1. T+0 成本继承完整流程图

```
record_trade.py (入口)
  │
  ├─ core_action='buy' (第197行→core_record_trade)
  │
  └─ realized_pnl.record_trade(...)
       │
       ├─ 1. 读持仓: _get_holding → old_shares, old_cost (第909-925行)
       │
       ├─ 2. 计算新持仓加权平均 (new_avg_cost) (第956-960行)
       │      new_total_cost = old_cost * old_shares + buy_gross
       │      new_avg_cost = new_total_cost / new_shares_after
       │
       ├─ 3. 写 trade 流水 + operation_log (第964-1020行)
       │
       ├─ 4. 更新持仓: shares/cost_price (第1022-1044行)
       │       此处先用 new_avg_cost 写入（加权平均，不含 T+0 carry）
       │
       ├─ 5. 检查是否 T+0 买回 (_is_before_t0_deadline) (第1047行)
       │
       ├─ 6. 加载 pending_carry (第1048-1097行)
       │      ├─ old_shares == 0: 加载 ALL pending（无日期过滤）
       │      └─ old_shares > 0:  加载同日期 pending（第1088-1094行）
       │
       ├─ 7. 加载 capital_events 同日期 carry（无日期过滤, 第1099-1113行）
       │      ★ 此步骤无条件执行（无论 old_shares==0 或 >0）
       │
       ├─ 8. 将 capital_events 追加到 pending_rows (第1116-1132行)
       │      ★ 如果 pending_carry 已经覆盖了同一批卖出，
       │         capital_events 的条目会重复
       │
       ├─ 9. 消耗 carry 循环 (第1139-1193行)
       │      for pr in pending_rows:
       │          match_s = min(remaining, pr['carry_shares'])
       │          # 计算 matched_original_cost + matched_sell_amount
       │          remaining -= match_s
       │
       ├─ 10. 公式选择 (第1208-1237行)
       │       ├─ carry_consumed AND (old_shares==0 OR matched_orig>0):
       │       │   → T+0 公式: _calculate_t0_buyback_cost
       │       │     deferred = matched_original - matched_sell
       │       │     new_cost = (existing_total + buy_gross + deferred) / buy_shares
       │       │
       │       ├─ carry_consumed AND old_shares>0 AND matched_orig==0:
       │       │   → T+0 公式(回退)：用 total_carry_consumed 代替 deferred
       │       │
       │       ├─ carry_consumed AND old_shares>0:
       │       │   → 加权平均（无 carry）：(old_cost*old_shares + buy_gross) / new_shares
       │       │
       │       └─ else: buyback_cost = None（保持 new_avg_cost）
       │
       └─ 11. 更新持仓 cost_price 为 buyback_cost（如有）(第1241-1257行)
```

---

## 2. Bug 定位

### 根本原因：上一交易日的成本继承错误（不完全/不正确的 cost_price）

经过对今日 (2026-07-03) 高测股份全链路逐步反算，**今日的 T+0 成本继承机制基本正确**，但它继承的是**错误的起点成本**。

#### 数据反算验证

今日交易数据：
- 卖 3 笔：12,618@12.65 + 41,049@12.612 + 11,333@12.600 = **65,000 股**
- 买 1 笔：71,000@12.648（融资买入）
- 卖出净收入 ≈ 819,602.70 元（含费用）

| 场景 | 推导出的今日开市前成本 | 今日最终成本 |
|---|---|---|
| 系统给出 | ~**12.70** | **12.728** |
| 主公确认 | ~**11.00** | **11.172** |
| 差异 | **+1.70/股** | **+1.556/股** |

当开市前成本为 ~11.00 时，卖出的浮盈（~104,800元）通过 T+0 公式以负 deferred_cost 传递到新成本中，拉低成本至 11.172。但当开市前成本为 ~12.70 时，卖出为亏损（deferred_cost > 0），成本反而升高至 12.728。

**结论：成本在今日交易开始前已经错了 ~1.70/股。** 这是之前某次 T+0 操作中成本继承不正确累积的结果。

### 次级 Bug：capital_events + pending_carry 双重消耗（第1099-1132行）

**位置**：`realized_pnl.py` 第1099-1132行（无条件执行 capital_events 查询并追加到 pending_rows）

**问题描述**：
- 第1099-1113行：`portfolio_capital_events` 查询**无条件执行**（不检查 old_shares）
- 第1116-1132行：查询结果**无条件追加到 pending_rows**
- 如果 `pending_carry` 表已有同一天的卖单记录，`capital_events` 中对应的同一条卖单会被重复追加

**当 `pending_carry` 的 `carry_shares` 总计 ≤ `buy_shares` 时 (即 %s 的卖全部被覆盖)**：`capital_events` 的额外条目不会触发（因为 remaining=0 时循环跳出），此时**无害**。

**当 `pending_carry` 的 `carry_shares` 总计 < `buy_shares` 时**：多出来的买股会从 `capital_events` 条目中再次消耗 carry，导致：
- `matched_original_cost` 被高估（有两批 carry 的原始成本）
- `matched_sell_amount` 被高估（有两批卖入金额）
- `deferred_cost` 计算不准确

此 Bug 的典型触发条件：**当日有多笔同类卖单 + pending_carry 的 shares 总和不够覆盖买量时**。

### 上次修复 e36a9a44 评估

**检查结果：EFFECTIVE，未被回滚**

e36a9a44 (2026-06-29) 做了两处修改：
1. **移除 pending_carry 时间过滤**（第1090行已无 `< trade_time` 限制）✅ — 当前代码可见
2. **添加 `matched_original_cost == 0` 的回退分支**（第1217-1230行）✅ — 当前代码可见

后续 commit `a4f5190d` (2026-07-01) 和 `038f8a65` (chore) 均未回滚 e36a9a44 的修改。时间过滤移除 + 回退分支均在位。

### 上次修复 dc85d536 评估

**检查结果：EFFECTIVE，未被回滚**

dc85d536 (2026-06-24) 添加的 `original_carry_shares` 字段（第1084行）和 `orig_ratio` 计算（第1166行）均在位。`original_carry_shares` 从 `sol.shares`（卖单原始股数）获取，不随部分消耗而变化——这修复了之前 `carry_shares` 逐次递减导致的分母膨胀 Bug。

### 上次修复 79565587 评估

**检查结果：EFFECTIVE，未被回滚**

79565587 (2026-06-23) 将条件从 `old_shares > 0` 改为 `matched_original_cost > 0`，使 partial sell+buyback 也能走 T+0 公式。当前代码第1208行的条件 `carry_consumed and (old_shares == 0 or matched_original_cost > 0)` 与此一致。

### 上次修复 43b6e39e 评估

**检查结果：EFFECTIVE，未被回滚**

将 `remaining_cost = old_total_cost - net_proceeds` 修复为 `remaining_cost = old_total_cost - removed_cost`。当前第1307行已使用 `removed_cost`。

---

## 3. 修复方案

### 方案 A（首要）：回溯上一日成本继承 Bug（根因修复）

T+0 模式下每次 buyback 得到的 cost_price 应严格等于 T+0 公式计算结果。需要排查：

1. **打开 `pending_carry` 表**，检查所有 pending 状态下 `ts_code='688556.SH'` 的记录，核实 `carry_shares`、`carry_amount`、`sell_trade_time` 是否与卖出匹配
2. **回放最近几日的交易日志**（`stock_operation_log`），逐笔计算 T+0 公式最终成本，找到第一次成本偏差的交易日
3. 确认是哪个 commit 的行为导致成本偏移

**查找方向**：
- 检查是否有 **多日未消耗的 pending_carry** 累积（`old_shards != 0` 查询只查同日 carry，但 `old_shards == 0` 全清后买回会加载 ALL pending）
- 检查 `finalize_pending_closes` 是否在 15:00 后正确结算了 carry
- 检查 `_calculate_t0_buyback_cost` 中 `existing_total_cost` 是否有进位/舍入错误累积

### 方案 B：修复 capital_events 双重消耗（次级 Bug）

**文件**：`modules/pnl/realized_pnl.py`

**改动位置**：第1099-1113行

**伪代码**：
```python
# 只在 pending_carry 未覆盖所有买量时，才从 capital_events 补充查询
# 或：当旧股>0且已有 pending_carry 行时，跳过 capital_events 查询
if old_shares == 0 or not pending_rows:
    # 查询 capital_events 作为补充
    with conn.cursor(...) as cur:
        cur.execute(/* 现有 capital_events 查询 */)
        carry_rows = [...]
else:
    carry_rows = []  # 已通过 pending_carry 获取，跳过
```

**本质**：`capital_events` 的设计初衷是在 `pending_carry` 不存在时提供回退（如隔日 full clear after 15:00）。当日 pending_carry 存在时不应重复使用。

### 方案 C：修正 today's cost（临时）

已有成本修正脚本（`cost-correction-recipe-2026-07-03.md`），成本已手工修正为 11.172。此方案仅作为主公确认后的追认，不解决根因。

---

## 4. 汇总

| 发现 | 状态 |
|---|---|
| 今日 T+0 成本公式选择正确（走 old_shares>0 + matched_original>0 → T+0 公式） | ✅ |
| 根因：起始成本已错（~12.70 vs ~11.00），来自之前某次 T+0 继承不正确 | ❌ **需要回溯** |
| Capital_events + pending_carry 双重消耗（次级 Bug） | ❌ **需要修复** |
| e36a9a44 （移除时间过滤） | ✅ Effective |
| dc85d536 （original_carry_shares 分母） | ✅ Effective |
| 79565587 （source-aware T+0 公式） | ✅ Effective |
| 43b6e39e （remaining_cost 用 removed_cost） | ✅ Effective |
| 成本已手工修正（11.172） | 📋 已完成 |
