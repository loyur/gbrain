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

**全清后买回（正确的 T+0 公式）：**
```
当日净投入 = Σ(买入金额) - Σ(卖出金额)
新总成本 = 旧持仓总成本 + 当日净投入
新成本单价 = 新总成本 / 新股数
```

**核心原则：** 日内买回应继承原成本（包含当天已锁定盈亏），不是简单的买入均价。

## 手工成本修正工作流

当 `record_trade.py` 的 T+0 cost 继承有 bug（Pitfall 7），主公发现成本不对时：

1. **查当前持仓**：`SELECT shares, cost_price, status FROM portfolio_holding WHERE ts_code='<CODE>' AND status='active'`
2. **追踪 T+0 链条**：拉完整 `stock_trades` 流水，计算每轮 T+0 的旧总成本 + 当日净投入
3. **计算正确成本**：按上述 T+0 公式算出正确单价
4. **更新持仓**：`UPDATE portfolio_holding SET cost_price = <正确值> WHERE ts_code = '<CODE>' AND status = 'active'`
5. **记录日志**：`INSERT INTO stock_operation_log (ts_code, name, operation_type, shares, notes, trade_time) VALUES (...)`

**边界：**
- 只改 `portfolio_holding.cost_price`，不改 `stock_trades`
- 成本变动不影响 `portfolio_cash_balance`（总资产=现金+持仓市值，不依赖成本价）
- 操作日志必须写

## 相关参考

- `supremeformless-portfolio-pool` skill 的 Pitfall 7 记录完整 T+0 bug 根因
