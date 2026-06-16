---
name: supremeformless-modules
description: 当需要在模块化原子能力上复用共用逻辑（新闻分值、盈亏/成本、持仓运维、策略算子）时使用；不做跨模块总控。
---

# Modules 聚合层

`modules` 提供可复用的原子能力模块，供评分、QMT、监控等上层流程直接调用。

## 输入

- 上游领域上下文：评分结果、仓位快照、市场窗口、新闻特征
- 账务与风险上下文：仓位状态、交易成本口径、风控参数
- 运行参数：模块名、symbol 清单、输入 schema 与执行粒度

## 输出

- 结构化算子能力：新闻评分、P&L/成本、仓位管理、策略信号建议
- 可复用接口：供 `scoring`、`qmt`、`portfolio`、`monitor` 直接 import
- 副作用最小化：默认无数据库写入，必要写入通过上层脚本或持仓模块

## 分区职责

### modules/news

- `news/NewsAIScorer`：对新闻文本做结构化打分与特征提取，返回可复用的评分信息。
- 典型用途：与仓位/技术信号结合进行关注排序与筛选。

### modules/pnl

- `pnl/`：持仓盈亏与交易成本计算（`realized_pnl`、`calc_sell_cost`、`calc_trade_fee`）。
- 入口说明：`[modules/pnl/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/pnl/SKILL.md)`。
- 典型用途：回测/报告/策略估值链的结果校正与分桶评分。

### modules/operations

- `operations/`：持仓生命周期、仓位管理、交易前检查、风控参数、邮件/通知与报告辅助。
- 入口说明：`[modules/operations/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/operations/SKILL.md)`。
- 典型用途：策略执行前提下的复用动作与检查，不作为交易决策层。

### modules/strategies

- `strategies/`：三大策略算子（买入、资金管理、止盈止损），以纯计算方式返回参数和信号建议。
- 入口说明：`[modules/strategies/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/strategies/SKILL.md)`。
- 典型用途：回测与运行时策略参数生成，不直接执行委托。

### modules/xingxuan

- 信息源专项：星选分析。
- 入口与运行说明见 [modules/xingxuan/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/xingxuan/SKILL.md)。

## 入口

- 统一入口：`modules` 包含上述能力的导出；按能力优先引用子路径。
- 星选专项入口：`modules/xingxuan/xingxuan_analyzer.py`。
- `scripts/intraday_kuaixun_monitor.py` 等监控入口可直接复用 `modules.news`、`modules.operations` 的通用能力。

## 与上层关系

- `scoring`：`news`、`pnl`、`strategies` 的算子输入与归因组件
- `portfolio` / `portfolio_pool`：`operations` 与 `pnl` 辅助读写与状态评估
- `qmt`：`strategies`/`operations` 提供计划、仓位和风险规则建议
- `monitor`：`news`、`operations` 提供事件打分与告警条件

## 子模块映射（最短路径）

- `modules/news` -> [modules/news/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/news/SKILL.md)；任务归因主要由 `news/news_ai_scorer.py` 提供。
- `modules/pnl` -> 计算入口见 `[modules/pnl/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/pnl/SKILL.md)` 和 `pnl/__init__.py`；
  主体函数：`realized_pnl.py`、`trade_costs.py`。
- `modules/operations` -> 运维/规则入口见 `[modules/operations/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/operations/SKILL.md)`；
  常用路径：`operations/db.py`、`position_manager.py`、`position_lifecycle.py`、`trading_rules.py`、`pre_trade_checks.py`。
- `modules/strategies` -> 策略算子入口见 `[modules/strategies/SKILL.md](/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/strategies/SKILL.md)`；
  常用路径：`strategies/buy_strategy.py`、`capital_management.py`、`stop_loss_profit.py`。
- `modules/xingxuan` -> 专项说明见 `modules/xingxuan/SKILL.md`，执行脚本为 `modules/xingxuan/xingxuan_analyzer.py`。

## 模块树（便于导航）

```
modules/
  |-- news/
  |-- pnl/
  |-- operations/
  |-- strategies/
  `-- xingxuan/
```

## 禁止事项

- 本层不承担任务调度、Cron 管理、报表格式拼装与实盘委托动作。
- 避免在此层实现数据库连接与数据源编排逻辑；复用 `core/data/scoring/qmt` 的现有入口。

## 验证清单

- [ ] 关键调用走子模块公开入口，不越权访问内部私有变量。
- [ ] 模块能力输出有明确输入输出边界（输入字段、返回字段、异常/降级）。
- [ ] 风险/交易参数建议不直接触发实盘动作，仅提供可执行建议。
