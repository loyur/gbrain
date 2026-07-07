# 数据遗留修复：已清仓记录 shares 清零（2026-07-07 实战）

## 背景

`portfolio_holding` 表中 `002600.SZ` 领益智造存在以下记录 `status='closed'` 但 `shares` 不为 0：

| id | shares | cost_price | status |
|---|---|---|---|
| 275 | 113,000 | 16.192 | closed |
| 276 | 113,600 | 16.095 | closed |

这些股票实际早已清仓（status=closed），但 shares 字段残留正值，导致按 `shares > 0` 筛选的持仓查询误判为当前持仓。

## 修复命令

```sql
UPDATE public.portfolio_holding
SET shares = 0, update_time = NOW()
WHERE ts_code = '002600.SZ' AND id IN (275, 276) AND status = 'closed';
```

注意：`cost_price` 和 `status` 字段**保留不变**，只清零 `shares`。

## 核验

```sql
SELECT id, ts_code, name, shares, cost_price, status
FROM public.portfolio_holding
WHERE ts_code = '002600.SZ' AND id IN (275, 276);
```

核验结果：

| id | shares | cost_price | status |
|---|---|---|---|
| 275 | **0** | 16.192 | closed |
| 276 | **0** | 16.095 | closed |

```sql
-- 确认无残留异常
SELECT count(*) FROM public.portfolio_holding
WHERE ts_code = '002600.SZ' AND status = 'closed' AND COALESCE(shares, 0) > 0;
-- → 0
```

## 关键要点

- **主公明确指令**：「直接执行 SQL UPDATE」——确认此类修复不属于交易录入，不走 `record_trade.py`
- **保留 cost_price**：成本价是历史记录的一部分，不应被清零
- **不写 stock_operation_log**（本次未写）——建议未来的类似修复写一条 `data_repair` 类型日志，便于审计追踪

## 关联

- 详见 `portfolio-accounting-rules` SKILL.md §「修复已清仓记录的数据遗留」
- 主公确认时间：2026-07-07
