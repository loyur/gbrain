---
name: supremeformless-portfolio-pool
description: 当需要处理 SupremeFormless 主公持仓账户、人工买卖记录、持仓股票池、现金余额、成本、carry 状态机、已了结盈亏或账务回填时使用。
---

# 主公持仓账户模块

`portfolio_pool` 管理主公指令驱动的持仓账户。QMT 实盘已下线（2026-05-21），旧模拟盘使用本地 `sf` schema。

## 职责

- 按主公明确指令记录买入、卖出、清仓、回填。
- 维护 `public.portfolio_holding`、`public.stock_trades`、`public.portfolio_cash_balance`。
- 处理交易成本、日内买回 carry、已了结盈亏和现金变动。
- 提供持仓股票池只读查询和账务完整性检查。

## Canonical 数据源

| 表 | 用途 |
|---|---|
| `public.portfolio_holding` | 股票持仓结构，含股数、成本、现价、浮盈 |
| `public.portfolio_cash_balance` | 现金余额，固定 `ts_code='FUND_CASH'` |
| `public.stock_trades` | 买卖流水，append-only |
| `public.stock_operation_log` | 操作日志，由 canonical 脚本维护 |
| `public.portfolio_capital_events` | 已了结盈亏、提取盈利等资金事件 |

Database：`supremeformless`。不得再引用旧版技能名作为入口。

## T+0 成本逻辑

同一天同只股票先卖后买（或先买后卖），成本计算方式：

```
旧持仓总成本 = 旧股数 × 旧成本单价
当日净投入 = Σ(买入金额) - Σ(卖出金额)
新总成本 = 旧持仓总成本 + 当日净投入
新成本单价 = 新总成本 / 新股数
```

核心原则：**日内买回继承卖出时的浮亏/浮盈**，新成本不是简单的买入均价，而是包含当天已锁定盈亏后的综合成本。`scripts/record_trade.py` 已内置此逻辑，无需手动计算。

## 写入入口

人工账务写入必须通过：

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

禁止在会话、临时脚本、psql 中直接 `INSERT` / `UPDATE` / `DELETE` 账务表。

## 核心规则

- 交易费率、印花税、carry 规则以 `references/accounting_rules.md` 为准。
- 15:00 前卖出后买回同股，优先消耗 pending carry，不立即确认 realized pnl。
- 15:00 后仍空仓，carry 才转为已了结盈亏事件。
- `stock_trades` 只增不减；回填只能走明确允许的 backfill 脚本。
- Agent 不得自行推断买卖、修改股数、成本或现金。

## 核验清单

- [ ] 已确认任务属于主公持仓账户，而非模拟盘。
- [ ] 股票代码带 `.SH` / `.SZ` / `.BJ` 后缀。
- [ ] 买卖方向、股数、价格、时间来自主公明确指令。
- [ ] 账务写入走 `scripts/record_trade.py`，没有手写 raw SQL。
- [ ] 涉及成本/carry/已了结盈亏时已读取 `references/accounting_rules.md`。

## 输入

- 指令与核对参数：`ts_code`、买卖方向、股数、价格、时间
- 账务上下文：现有 `public.portfolio_holding`、`public.stock_trades`、`public.portfolio_cash_balance`
- 交易回填：历史成交、已了结盈亏、pending carry 条件与时间
- 风控约束：账户现金与仓位限制

## 输出

- 记账结果：交易流水 `public.stock_trades`（append-only）
- 持仓更新：`public.portfolio_holding`、`public.portfolio_capital_events`
- 资金与归因：`public.portfolio_cash_balance`、`public.stock_operation_log`

## 禁止事项

- 禁止临时手工改库（不允许直接 `INSERT` / `UPDATE` / `DELETE`）
- 禁止跳过 `record_trade.py` 做账务回填
- 禁止将主公持仓口径用于模拟盘链路

## 核验清单（高优先）

- [ ] 指令路径是 `scripts/record_trade.py`，且记录了 source trade id / 幂等信息。
- [ ] 成本、carry、买回规则有对应 accounting 规则来源。
- [ ] 同一笔交易在重试情况下不会重复记账。
