---
name: supremeformless-backtest
description: 当需要做 SupremeFormless 回望、回测、评分有效性验证、换股分析、止盈止损参数 sweep、策略对比或调优反馈时使用。
---

# 回望回测模块

`backtest` 是独立回溯反馈框架，负责用历史数据验证评分、交易计划和策略参数。它只提供验证和调优建议，不直接改评分口径、调池结果或实盘仓位。

## 输入

- 回测目标：评分验证、换股验证、止盈止损参数或仓位参数
- 股票池范围：`recommend/candidate/portfolio/live/all`（或显式列表）
- 样本窗口：起止日期、初始资金、交易成本假设、时间戳粒度
- 数据来源：`backtest/core/data_fetcher.py` 对应行情、交易成本和新闻窗口

## 输出

- 回测报告（Markdown / JSON）
- 风险收益曲线与关键指标差异（回报率、胜率、回撤、资金利用率）
- 参数建议：供 `scoring` 或 `modules/strategies` 做下一轮参数演练

## 职责

- 验证三维、趋势、PnL 评分的有效性。
- 对比低分持仓与高分候选的换股效果。
- 回测买入、止盈止损、仓位管理策略。
- 输出 Markdown / JSON 报告和参数建议。

## 禁止事项

- 不在回测内直接改写实盘仓位或执行交易动作
- 不混用实时与历史行情口径，避免偏差误导参数建议
- 不将单次回测结果当作单点真值，需结合 `analysis` 二次复核

## 模块树（最小）

```
backtest/
  |-- core/
  |   |-- backtest_engine.py
  |   `-- data_fetcher.py
  |-- strategies/
  |-- run_all_strategies.py
  |-- run_xingxuan_validate.py
  |-- run_ma_backtest.py
  `-- report/
```

## 入口

- 通用引擎：`skills/SupremeFormless/backtest/core/backtest_engine.py`
- 数据访问：`skills/SupremeFormless/backtest/core/data_fetcher.py`
- 策略目录：`skills/SupremeFormless/backtest/strategies/`
- 批量策略：`skills/SupremeFormless/backtest/run_all_strategies.py`
- 星选验证：`skills/SupremeFormless/backtest/run_xingxuan_validate.py`
- MA 止盈止损：`skills/SupremeFormless/backtest/run_ma_backtest.py`

## 基本调用

```python
from skills.SupremeFormless.backtest import BacktestEngine
from skills.SupremeFormless.backtest.core.data_fetcher import BacktestDataFetcher

engine = BacktestEngine(
    strategy=my_strategy,
    data_fetcher=BacktestDataFetcher(),
    initial_capital=100000,
)
result = engine.run()
```

## 输出

- Markdown 报告：用于人读复盘和决策讨论。
- JSON 报告：用于后续自动化比较。
- 参数建议：必须人工采纳后才能进入实盘策略。

## Check

- [ ] 明确回测目标：评分验证、换股验证、止损参数或仓位参数。
- [ ] 明确数据区间、样本范围、初始资金和交易成本假设。
- [ ] 报告只给建议，不直接修改策略常量或实盘仓位。
- [ ] 若使用真实数据库，已确认数据新鲜度和复权/价格口径。

## 核验清单

- [ ] 回测参数在报告中完整可重复（seed / 采样 / 回测窗口）。
- [ ] 回测与线上口径偏差点（交易成本、滑点、时间戳）已在结尾明确标注。
- [ ] 建议动作有来源链（`scoring`/`monitor`）并避免越权下发。

## 设计原则：参数 sweep 必须输出 per-lot CSV

**核心模式**：sweep 脚本跑参数网格时，**必须**把每笔 lot 在每组参数下的模拟结果写到 CSV（如 `stop_loss_sweep_<date>_trades.csv`），schema 至少含 `stop_pct / lot_id / ts_code / holding_bucket / vol_bucket / net_pnl / exit_reason / holding_days / stop_trigger_days / ...`。

**为什么**：
1. **廉价再分组** —— sweep 跑完一次，后续按 holding_bucket / vol_bucket / actual_pnl_bucket / year 等维度筛选 + 重新聚合指标，只是一行 pandas `df[df['holding_bucket'].isin([...])]`，不重跑 backtest。
2. **廉价再提问** —— 主公问"5%/6%/7% 中短线对比"或"长线 47 笔按 7% 触发分组看后续标的"，per-lot CSV 立即答。
3. **审计与抽样** —— per-lot 行级数据可抽样人工核对（每档 stop_pct 抽 5 笔算 stop_line、触发日、执行价、PnL），发现 sweep 代码 bug 早于报告出锅。

**实战案例**（2026-06-19 止损 sweep）：
- 主 sweep 11 档（3/4/5/.../20%），输出 `stop_loss_sweep_20260619_trades.csv`（6.2MB / 1914 lot × 11 stop_pct = 21054 行）
- 主公问"5%/6%/7% 中短线对比"：30 秒 pandas 切 `holding_bucket IN (short_lt_5d, mid_5_20d) & stop_pct IN (5,6,7%)` 算 PnL/胜率/触发率，无需重跑
- 主公问"6.2% 这个值如何"：原 grid 无 6.2%，**必须**派青龙扩展 sweep 跑 0.1% 步长 26 个新点（5.0%-7.5%）；这次无法复用 per-lot CSV（教训：精细 sweep 应一步到位跑 0.1%，不要先跑 1% 再补）
- 主公后续若问"长线 47 笔按 7% 触发分组看后续标的"——per-lot CSV 立即答

**Pitfall**：sweep 只输出"每参数一个聚合数字"（如 `annualized = 0.04%`）的报告 md/json 看似简洁，但**丢了 per-lot 维度**，后续任意分组、抽样、对账都得重跑——backtest sweep 默认必须双输出（聚合报告 + per-lot CSV）。

**实现要求**：
- per-lot CSV schema 必须含所有 sweep 维度（参数列如 `stop_pct / atr_mult / trigger_mode / slippage_rate`），便于交叉过滤
- 必含分组维度（`holding_bucket / vol_bucket / actual_pnl_bucket / year`）—— sweep 跑完即可分组
- 必含 exit_reason + stop_trigger_days + stop_line_adj —— 支持后续审计/抽样
- 必含价格/cost 字段（`entry_price_raw / exit_price_raw / execution_price`）—— 对账用
- 必含 `ts_code / lot_id / entry_dt / exit_dt` —— 跨表 join 用

**参考实现**：`backtest/scripts/stop_loss_sweep.py`（已落盘，2026-06-19 实战版，per-lot CSV 输出 6.2MB）。
