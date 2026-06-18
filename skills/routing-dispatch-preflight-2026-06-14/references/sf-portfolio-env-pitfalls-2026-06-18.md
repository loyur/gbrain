# SupremeFormless 持仓操作 SF 环境实测坑（2026-06-18 实战）

> **背景**：大象用 `record_trade.py` + `log_capital_event` 处理主公"持仓操作："指令时实测踩坑。supremeformless-portfolio-pool SKILL.md 因 cross_profile guard 限制**大象 session 内不可 patch**，本 reference 文档作为速查备份。
>
> **触发场景**：大象接到"持仓操作：日期 + 价格 + 动作 + 股数"指令后，**路径抽查 / 写入 / 对账**任一步骤前必看本文件。

## 坑 1: `portfolio_cash_balance` 表**没有 `balance` 列**（schema 漂移）

**实际字段**（按 `information_schema.columns` 实测，2026-06-18）：

| 列 | 类型 | 含义 |
|---|---|---|
| `id` | bigint | 主键 |
| `ts_code` | varchar | 固定 `'FUND_CASH'` |
| `balance` | **不存在** ⚠️ | — |
| `net_flow` | numeric | 累计净流入（= -融资负债） |
| `margin_debt` | numeric | 融资负债（正数 = 欠券商的钱） |
| `realized_pnl` | numeric | 累计已实现盈亏 |
| `update_time` / `created_at` | timestamp | — |

**实战**：
```sql
-- ❌ 错：SELECT balance, net_flow FROM portfolio_cash_balance
-- ✅ 对：SELECT net_flow, margin_debt, realized_pnl FROM portfolio_cash_balance WHERE ts_code='FUND_CASH'
```

## 坑 2: `log_capital_event` import 路径需要 `PYTHONPATH`

`portfolio/attribution/events.py` line 7 用 `from skills.SupremeFormless.core.settings import get_db_url` —— **包级** import 依赖 `skills` 在 sys.path。

**直接执行**会报 `ModuleNotFoundError: No module named 'skills'`：

```bash
# ❌ 错
cd /Users/loyuruan/.hermes/skills/SupremeFormless
./venv/bin/python -c "from portfolio.attribution.events import log_capital_event"
# ModuleNotFoundError: No module named 'skills'

# ✅ 对（两种方式）
PYTHONPATH=/Users/loyuruan/.hermes/skills:/Users/loyuruan/.hermes \
  ./venv/bin/python -c "from SupremeFormless.portfolio.attribution.events import log_capital_event"
# 或
cd /Users/loyuruan/.hermes && ./skills/SupremeFormless/venv/bin/python -c "from skills.SupremeFormless.portfolio.attribution.events import log_capital_event"
```

## 坑 3: 100 股小零头 cost 真实算法（用**净入账**，不是毛收入）

Pitfall 1 段给的粗略公式 `(旧总成本 − 卖出入账) / 剩余股数` 是简版，**实际 record_trade.py 用扣费后净入账**（notes 字段的 `margin_repaid` 已含）：

```
旧总成本 = 旧 shares × 旧 cost_price
净入账   = 卖 shares × 卖价 × (1 - 费率) - 印花税 - 过户费  ← 不是 卖 shares × 卖价
100 股新 cost = (旧总成本 - 净入账) / 100
```

**实战**（2026-06-18 捷佳伟创 300724.SZ）：

| 项 | 值 |
|---|---|
| 旧持仓 | 27800 股 @ 75.9578 = 旧总成本 2,111,627.84 |
| 卖出 | 27700 股 @ 73.33 = 毛收入 2,031,241.00 |
| 净入账 | **2,029,951.16**（含 `margin_repaid=2029951.16`，自动扣费） |
| carry | -74,079.90（实际承担浮亏） |
| 100 股新 cost | **(2,111,627.84 - 2,029,951.16) / 100 = 816.7568 元/股**（实测） |

**大象估算时不要用 27700×73.33 简单相乘** —— 一定要看 `stock_trades.notes` 的 `margin_repaid` / `fee` 字段拿实际净入账。

## 坑 4: `profit_extraction` amount 符号语义

主公说"已提取利润增加 X"——按字段语义实际是 `amount=-X`（**负数 = 持仓账户资金流出**）。

**字段语义**：
- `amount` 正数 = 资金流入持仓账户
- `amount` 负数 = 资金从持仓账户流出（提取 / 转出 / 还款等）
- `affects_available_cash` 自动判定：`event_type in {'realized_profit','realized_loss'}` → False；其他 → True
- 累计已提取盈利 = `SUM(amount) WHERE event_type='profit_extraction'`（**累加负数 = 累计提取金额**）

**主公触发器话术与字段语义对照**：

| 主公原话 | event_type | amount 符号 | note 模板 |
|---|---|---|---|
| "转出资金 X" + "已提取利润增加 X" | `profit_extraction` | `-X`（负数） | "已提取利润增加 X（资金转出），[上下文]" |
| "转入资金 X" | `fund_injection` | `+X`（正数） | "资金注入 X，[上下文]" |
| "还款 X"（融资） | `margin_repay` | `-X`（负数） | "融资还款 X，[上下文]" |

**2026-06-18 实战**：event_id=303, amount=-11478.56, note 含"已提取利润增加 11478.56（资金转出），捷佳伟创 27700股@73.33 卖出后提取"。

## 坑 5: `record_trade.py --trade-time` 默认值

主公指令"日期 + 价格 + 动作 + 股数"通常**不给具体时分秒**。

- **不传 `--trade-time`**：line 162 `datetime.now()` —— 当前时刻
- **建议默认**：未明确时给 "2026-06-18 09:30:00"（今日开盘时刻），语义清晰
- **回填历史成交**：给实际成交时分秒

## 坑 6: `stock_trades` 表**没有 `action` 列**（schema 漂移）

实际字段（2026-06-18 实测）：

| 列 | 类型 | 含义 |
|---|---|---|
| `id` | bigint | 主键 |
| `code` | varchar | 6 位纯代码（**无后缀**！） |
| `name` | varchar | 股票名 |
| `trade_type` | varchar | `'买入'` / `'卖出'` / `'融资买入'`（中文字符串） |
| `quantity` | integer | 股数 |
| `price` | numeric | 成交价 |
| `trade_date` | timestamp | 成交时间 |
| `notes` | text | 备注（含 `fund_source=auto;margin_repaid=X` 等） |
| `idempotency_key` | varchar | 幂等键（避免重复记账） |
| `ts_code` | varchar | 完整代码（`XXXXXX.SH/SZ`） |

**实战查询**：
```sql
-- ❌ 错：SELECT action, shares FROM stock_trades
-- ✅ 对：SELECT trade_type, quantity FROM stock_trades WHERE ts_code='300724.SZ'
```

注意 `code` 列只存 6 位纯代码（无后缀），但 `ts_code` 存完整后缀 —— 两列并存，查询时用 `ts_code` 更安全。

## 大象 2 件套验收速查（持仓操作特化）

主公触发"持仓操作："指令后，大象验收必须包含 4 项对账：

1. **portfolio_holding active 状态**：shares/cost_price 是否符合预期
2. **stock_trades 新增**：id + trade_type + quantity + price + trade_date + notes
3. **portfolio_capital_events 新增**：event_type + amount + note
4. **portfolio_cash_balance 更新**：net_flow / margin_debt / realized_pnl

参考路径：
- 持仓查询 SQL：`SELECT * FROM public.portfolio_holding WHERE ts_code='XXXXXX.SZ' AND status='active'`
- 交易流水：`SELECT * FROM public.stock_trades WHERE ts_code='XXXXXX.SZ' ORDER BY id DESC LIMIT 5`
- 资金事件：`SELECT * FROM public.portfolio_capital_events WHERE event_type IN ('profit_extraction','fund_injection','margin_repay') ORDER BY id DESC LIMIT 5`

## 跨 profile 限制说明

`supremeformless-portfolio-pool` SKILL.md 在 SupremeFormless sub-profile 下，**default session 内 skill_manage 无法 patch/edit**（cross_profile guard 拒绝）。本 reference 文档作为 default session 大象的速查备份。

主公如需正式更新 `supremeformless-portfolio-pool` SKILL.md，请：
1. 切到 SupremeFormless profile 后手动编辑 `/Users/loyuruan/.hermes/skills/SupremeFormless/portfolio_pool/SKILL.md`
2. 或授权大象用 `cross_profile=true` 显式覆盖（默认拒绝）
