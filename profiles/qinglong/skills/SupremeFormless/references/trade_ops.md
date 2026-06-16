# record_trade.py 用法与禁止 Raw SQL 规则

## 强制使用 record_trade.py

**所有对 `public.stock_trades` / `public.stock_operation_log` / `public.portfolio_holding` / `public.portfolio_cash_balance` / `public.portfolio_capital_events` 的账务写入，必须通过脚本执行；禁止在会话、临时脚本、psql 中手写 raw SQL。**

> 模块内部实现可以使用 SQL，但**人工操作入口**不得绕过 `record_trade.py` / 指定 backfill 脚本直接改账。

## 基本用法

```bash
cd /Users/loyuruan/.hermes/workspace/skills/SupremeFormless
./venv/bin/python scripts/record_trade.py \
    --ts-code 300474.SZ \
    --name 景嘉微 \
    --action sell \
    --shares 9200 \
    --price 60.577 \
    --trade-time "2026-03-25 09:39:00"
```

## 参数说明

| 参数 | 必填 | 说明 |
|------|------|------|
| `--ts-code` | ✅ | 股票代码，必须带交易所后缀（`.SH` / `.SZ` / `.BJ` 等） |
| `--name` | ✅ | 股票名称 |
| `--action` | ✅ | `buy` 或 `sell` |
| `--shares` | ✅ | 股数（正整数） |
| `--price` | ✅ | 成交价格（浮点数） |
| `--trade-time` | ❌ | 交易时间，格式 `YYYY-MM-DD HH:MM:SS`，默认当前时间 |
| `--force-clear` | ❌ | 强制清仓标志，**仅 `--action sell` 时可用** |
| `--trailing-stop` | ❌ | sell 预检时启用追踪止损提示，自动读取持仓 `peak_price` / `trailing_stop_price` |
| `--peak-price` | ❌ | sell 时可显式传入峰值价；未传则优先读取持仓记录 |
| `--trailing-stop-price` | ❌ | sell 时可显式传入当前追踪止损线；未传则按峰值自动计算 |
| `--no-chase-clear` | ❌ | sell 时触发 no_chase commit 写入 |
| `--no-chase-threshold` | ❌ | no_chase 阈值（默认 5.0） |
| `--attribution-price-move` | ❌ | 归因权重：价格波动 |
| `--attribution-news-sentiment` | ❌ | 归因权重：新闻情绪 |
| `--attribution-fund-flow` | ❌ | 归因权重：资金流向 |

## 内置能力

`record_trade.py` 内部调用 `skills.SupremeFormless.modules.pnl.realized_pnl.record_trade()`，已内置：

1. **日内 T / carry 状态机**：15:00 前卖出同一股票当天又买回时，自动消耗 pending carry 并并入回补仓成本
2. **待回补 carry 截止**：过了 15:00 未回补的 carry，若仍有持仓则并入持仓成本，若已无持仓则转为 realized event
3. **幂等写入**：`ON CONFLICT DO NOTHING`，重复执行不重复落账
4. **完整账务更新**：同时写 `public.stock_trades` + `public.stock_operation_log` + `public.portfolio_holding` + `public.portfolio_cash_balance`

## 输出摘要示例
```
买入: 景嘉微 500股 @ 26.28, 现金 65068.16 → 51928.03, realized_pnl: None
卖出: 景嘉微 9200股 @ 60.577, realized_pnl: -70983.57, fully_cleared: True
```

## 禁止 Raw SQL 规则（铁律）

- ❌ `conn.execute("INSERT INTO public.stock_operation_log ...")` —— 禁止
- ❌ `cur.execute("DELETE FROM public.portfolio_holding ...")` —— 禁止（清仓用 `--action sell`）
- ❌ 手算 realized_pnl 后直接写入 `public.portfolio_capital_events` —— 禁止
- ❌ 为了回填手写 `DELETE FROM public.stock_operation_log` —— 禁止
- ✅ `./scripts/record_trade.py --action sell --shares N --price X ...` —— 唯一正确方式
- ✅ `./venv/bin/python scripts/backfill_stock_operation_log.py ...` —— 允许的回填入口

## 回填规则
- 回填只能通过 `scripts/backfill_stock_operation_log.py` 执行
- 脚本内部完成"清空旧数据 + 全量重放"
- 调用方不得手写 `DELETE FROM public.stock_operation_log`
- 重放时用 `normalize_ts_code()` 统一代码格式
- 每次 backfill 必须有 `conn.commit()`，不得在事务中途中断

## 追踪止损逻辑

- **固定分批止盈已废弃**
- **追踪止损激活条件**：股价相对成本价 **+5%** 起，开始记录峰值价 `peak_price`
- **止损线计算**：`trailing_stop_price = max(peak_price × 0.98, 成本价)`，即峰值回撤 2% 止盈，且止损线永远不低于成本价
- **峰值更新**：只要 `current_price > peak_price`，就更新峰值并抬高止损线
- **触发**：`current_price <= trailing_stop_price` → 立即卖出

## 下午自动交易规则

**铁律：下午（12:00-15:00）不执行新买入/卖出，只调整止损参数。**

- 午盘计划（midday_plan）：只更新 `trailing_stop_price` / `peak_price` 等 DB 字段，不触发 QMT 买卖
- 旧实盘追踪止损监控已删除；模拟盘不再通过轮询入口自动卖出
- `下午自动执行(13:00)` cron 保持 disabled，不得启用

触发条件：任何下午新建的自动执行逻辑，必须经主公确认。
