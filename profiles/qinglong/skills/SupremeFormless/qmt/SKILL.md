---
name: supremeformless-qmt
description: 当需要处理 SupremeFormless 的 QMT 模拟交易系统（模拟盘持仓、模拟委托、自动交易、盘中止盈止损、持仓报送）时使用。
---

# QMT 模拟交易系统

> 纯本地模拟盘系统，不连接任何外部交易系统。仅操作 `sf.live_trading_pool` + `sf.trade_records`。
> 初始模拟资金 100 万（`SF_SIM_INITIAL_CASH`），现金从 `sf.trade_records` 买卖流水汇总计算。

## 系统架构

```
交易日 9:30 ── sim_morning_trade.py ──→ 实时行情 → 三大策略 → 模拟买入 → sf schema
交易日盘中  ── sim_stop_check.py ──────→ 实时行情 → 止盈止损 → 模拟卖出 → sf schema
交易日 11:31 / 15:01 ── 模拟盘持仓报送 → 飞书推送
```

## 核心模块

| 模块 | 路径 | 职责 |
|---|---|---|
| QMTSimTrader | `qmt/sim_trader.py` | 模拟交易执行器（buy/sell/query_positions/query_cash/check_risk） |
| 买入策略 | `qmt/strategies/buy_strategy.py` | 纯计算：选股、双门槛过滤、市场环境判断 |
| 资金管理 | `qmt/strategies/capital_management.py` | 纯计算：仓位分配、多层风险管理 |
| 止盈止损 | `qmt/strategies/stop_loss_profit.py` | 纯计算：MA/BIAS/追踪止盈/ATR 止损 |
| 实时行情 | `core/realtime_quote.py` | 通达信 TCP + 腾讯 HTTP fallback |

## 入口脚本

| 脚本 | 时间 | 说明 |
|---|---|---|
| `qmt/scripts/sim_morning_trade.py` | 交易日 9:30 | 自动模拟买入，支持 `--dry-run`、`--candidates` |
| `qmt/scripts/sim_stop_check.py` | 交易日盘中（每 10 分钟） | 止盈止损检查，支持 `--dry-run` |
| `qmt/scripts/midday_plan.py` | 手动 | 午盘计划 |
| `qmt/scripts/daily_market_review.py` | 手动 | 盘后复盘 |

## 旧模块（保留但不再主用）

| 模块 | 路径 | 状态 |
|---|---|---|
| QMTTrader | `qmt/qmt_trader.py` | 保留，dry_run 模式参考用 |
| 模拟持仓 | `qmt/qmt_position_source.py` | 保留，持仓查询参考用 |
| 模拟快照 | `qmt/qmt_snapshot.py` | 保留，建表/schema 管理用 |

## 账户边界

| 对象 | 数据源 | 边界 |
|---|---|---|
| **模拟盘** | `sf.live_trading_pool` + `sf.trade_records` | 仅本地模拟，不对外发单 |
| 主公持仓账户 | `public.portfolio_holding` + `public.stock_trades` | 只由 `portfolio_pool` 管理，模拟盘禁止触碰 |

## 数据边界（铁律）

- ✅ 只读写 `sf.live_trading_pool` + `sf.trade_records`
- ❌ 禁止碰 `public.portfolio_holding`、`public.stock_trades`
- ❌ 禁止碰 `sf.trading_pool_cash_balance`（已移除）
- 现金计算：`SF_SIM_INITIAL_CASH`（默认 100 万）+ `sf.trade_records` 流水汇总

## Cron 任务

| 任务 | 时间 | 说明 |
|---|---|---|
| 模拟买入 | `30 9 * * 1-5` | 每交易日 9:30 自动执行 |
| 止盈止损 | `*/10 9-14 * * 1-5` | 盘中每 10 分钟检查 |
| 持仓报送（午间） | `31 11 * * 1-5` | 11:31 推送模拟盘持仓和交易记录 |
| 持仓报送（收盘） | `1 15 * * 1-5` | 15:01 推送模拟盘持仓和交易记录 |

## 运行约束

- 模拟盘仅在本地运行，不连接外部交易系统。
- A 股委托数量必须满足 100 股一手约束。
- 当日买入股票受 T+1 限制，当日可卖量可能为 0。
- 模拟委托、风控阈值仍属敏感动作，未确认不得改。
- 非交易日脚本自动退出（exit 0）。

## Check

- [x] 已确认这是模拟盘任务，不涉及外部实盘发单。
- [x] QMT 实盘 cron 已删除。
- [x] 数据边界：仅 sf schema，不碰 public。
- [ ] 模拟委托前确认价格、数量、可用资金和风控限制。
- [ ] 不泄露 QMT SSH 或 API Key 等敏感信息。

## 输入

- 模拟盘参数：目标股票、计划方向、数量、价格约束
- 候选股来源：评分体系、策略信号、手动指定

## 输出

- `sf.live_trading_pool` 持仓记录
- `sf.trade_records` 成交记录
- 持仓报送：飞书推送（午间 + 收盘）
- 风险提示与可执行计划

## 禁止事项

- 不把模拟盘仓位替代 `public.portfolio_holding`。
- 不碰 `public` schema 的任何表。
- 不连接外部交易系统。
- 不打印或持久化旧 QMT SSH/交易明文凭据。

## 验证清单

- [ ] 先确认交易日与风控状态，再进入执行分支。
- [ ] 模拟盘持仓和资金保持本地一致性。
- [ ] 模拟委托前有 `dry_run` 显式判断。
- [ ] 持仓报送格式清晰：持仓列表、当日交易记录、盈亏摘要。
