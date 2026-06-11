# QMT 交易模块 — 派工上下文种子

## 关键路径
- Skill：`skills/dayinxisheng/SKILL.md`
- 交易规则：`skills/dayinxisheng/modules/pre_trade_checks.py`
- 交易记录：`skills/dayinxisheng/scripts/record_trade.py`
- 新版 QMT 交易模块：`skills/dayinxisheng/modules/qmt/qmt_trader.py`
- 旧版 QMT 交易模块：`skills/dayinxisheng/modules/qmt_trader.py`（保留兼容，新开发请用新版）

## 数据库
- 实盘股票池表：`dayinxisheng.live_trading_pool`（status 字段区分 pending/holding/sold）
- 交易记录表：`public.stock_trades`
- 持仓成本/盈亏口径以 `skills/dayinxisheng/SKILL.md` 为准

## ⚠️ 两套股票体系严禁混淆
- **持仓股票池**：`public.portfolio_holding`（持仓数据）+ `public.stock_trades`（交易记录）
- **实盘股票池**：`dayinxisheng.live_trading_pool`（持仓数据）+ `record_trade.py`（交易记录）
- 涉及持仓/资金/股票池操作，**必须先确认体系再读写**

## 风控红线
- 止损幅度变动超过 ±50% 须先确认
- 不自行决定仓位管理变更
- 买卖操作必须通过 `record_trade.py` 记录

## 核心模块索引
| 模块 | 路径 | 用途 |
|------|------|------|
| `debate_advisor.py` | `modules/debate_advisor.py` | 辩论顾问：持仓/候选股辩论分析 |
| `pre_trade_checks.py` | `modules/pre_trade_checks.py` | 盘前校验：交易前条件检查 |
| `trade_plan_backtest.py` | `modules/trade_plan_backtest.py` | 交易计划回测：策略历史验证 |
| `qmt_trader.py`（新） | `modules/qmt/qmt_trader.py` | 新版 QMT 交易模块，当前主用 |
| `qmt_trader.py`（旧） | `modules/qmt_trader.py` | 旧版 QMT 交易模块，保留兼容 |

## 验收标准
- 交易记录已通过 `record_trade.py` 入库
- 盈亏计算口径与 SKILL.md 一致
