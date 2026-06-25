# PnL 评分数据源验证记录

2026-06-29 大象通过全程代码追溯验证。
2026-06-26 更新：v3 模型全量重建验证（1226 cycles, 15 features, threshold 20）。

## 核心结论

**PnL 评分运行时完全不读 stock_trades。** 核心数据源是 stock_daily（日K线）。stock_trades 只在以
下场景使用：原型模型初始构建（遍历卖出日→FIFO 配对→写 stock_position_cycles）、缓存失效检查
（COUNT+MAX sell_date）、每日批量计算范围过滤（仅指定执行范围，不影响评分值）。

## 模型演进

| 版本 | 日期 | 特征维数 | cycle 数 | 变更 |
|------|------|:--------:|:--------:|------|
| v1 | 初始 | 13 | 444 | 原型相似度打分，一次性构建缓存 |
| v2 | 2026-06 中 | 13 | 444+ | 增量更新框架 + `stock_position_cycles` 持久化 |
| v3 | 2026-06-25 | **15** | **1226** | +hold_days, buy_amount_ratio；Welford 在线算法；threshold 20 |

## 代码追溯路径

### 入口：calc_pnl_score_detail()

File: `scoring/pnl/pnl_score.py` line 809

```python
def calc_pnl_score_detail(ts_code, trade_date=None, lookback=20, conn=None):
```

### 调用链

```
calc_pnl_score_detail()
├─ _resolve_ts_code()          → stock_basic (代码标准化)
├─ _latest_trade_date()        → stock_daily （取最新交易日）
├─ _fetch_component_factors()  → stock_pnl_factor_daily 或 compute_pnl_factor()
│   └─ compute_pnl_factor()    → stock_daily + stock_daily_basic + stock_score + stock_index_daily
│                                (pnl_factor.py line 127-283)
├─ _fetch_window_factors()     → stock_daily (20日窗口)
│   ├─ get_pattern()           → stock_daily K线: close/pct_chg/high/low
│   ├─ get_sector_heat()       → stock_daily K线: pct_chg(个股均值)
│   └─ get_volume_profile()    → stock_daily K线: vol/pct_chg
├─ _fetch_buy_point_technical_features() → stock_daily 80日K线 + stock_adj_factor
│   (pnl_score.py line 324-424, 8个技术特征)
└─ _prototype_interval_scores() → 3个缓存centroid作欧氏距离
```

### stock_trades 的真实使用点（v3）

| 文件 | 用途 | 影响评分值？ |
|------|------|:----------:|
| `pnl_score.py` _iter_historical_cycles() | 初始构建/全量重建：遍历卖出日→FIFO→stock_position_cycles | 是（原型 centroid） |
| `pnl_score.py` _prototype_model_cache_key() | 缓存失效检查：COUNT+MAX(sell_date) | 否（只有是否重建） |
| `pnl_score.py` _incremental_update_prototype() | 增量更新 centroid via Welford | 是（缓慢漂移） |
| `compute_pnl_factor_daily.py` get_active_ts_codes() | 批量计算范围过滤 | 否 |
| `batch_score_promote.py` _fetch_current_trade_ts_codes() | 交易股补算范围过滤 | 否 |
| `position_cycle_analyzer.py` FIFO 配对 | cycle 持久化到 stock_position_cycles | 间接 |
| `calibration_feedback.py` _fill_from_closed_cycles() | 校准回填 actual_pnl_pct | 否（只跟踪） |

### 全量重建触发链

```
stock_trades 新卖出记录
  → position_cycle_analyzer FIFO 配对
  → analyze_cycle() + save_position_cycle() → stock_position_cycles
  → 下次 calc_pnl_score() 调用
    → _build_prototype_model()
      → persistence_cycle_count - model_cycle_count >= 20
        → _full_rebuild_prototype() → 从 stock_position_cycles 秒级重建
        → 新 centroid 写回 prototype_model.json
```

## 三区间分解释（主公 2026-06-25 纠正）

盈利XX分 / 震荡XX分 / 亏损XX分 并排展示时容易误解为三个独立分数。
**正确解释**：它们是三个"假设性答案"：

1. **如果**这只股票归入盈利原型 → 打几分？（区间 70-100）
2. **如果**归入震荡原型 → 打几分？（区间 30-70）
3. **如果**归入亏损原型 → 打几分？（区间 0-30）

最终得分由**绝对欧氏距离最小**的原型决定，只取归属组的分数。

例：盈利86.2 / 震荡47.5 / 亏损**21.0** → 离亏损原型最近 ⇒ 最终分 21.0

## 校准反馈闭环

`stock_pnl_score_calibration` 表每日记录每条评分的预测值，交易日 17:00 cron
回填实际 `actual_pnl_pct`（优先闭仓数据，fallback 前向 20 日收益率），然后跑
`backtest_feedback.py` 的 IC/分档验证。

## 核心认知

PnL 分本质 = K线形态相似度。把当前股票的 stock_daily 特征与 1226 笔历史已了结交易的
profit/swing/loss centroid 比距离。不是交易数据的持续形态提取。持续优化靠：增量
Welford 更新 + 20 笔全量重建阈值 + 校准反馈 cron。
