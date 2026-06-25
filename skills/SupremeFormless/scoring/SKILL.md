---
name: supremeformless-scoring
description: 当需要运行或审查 SupremeFormless 三维评分、趋势评分、PnL 评分、三评分联动调池、单票评分查询或评分回望反馈时使用。
---

# Scoring 评分模块

`scoring` 负责三维评分、趋势评分、PnL 评分和调池决策。评分结果可进入推荐/备选/观察流程，但不得直接触发实盘委托。

## 入口

- 模块入口：`python -m skills.SupremeFormless.scoring --pool all`
- 三维评分：`skills/SupremeFormless/scoring/three_dimension/batch_scoring.py`
- 趋势评分：`skills/SupremeFormless/scoring/trending/trending_score.py`
- PnL 评分引擎：`skills/SupremeFormless/scoring/pnl/pnl_score.py` (calc_pnl_score)
- PnL 校准反馈：`skills/SupremeFormless/scoring/pnl/calibration_feedback.py` (交易日 17:00 cron)
- PnL 因子批量：`skills/SupremeFormless/scoring/pnl/compute_pnl_factor_daily.py`
- 三评分调池：`skills/SupremeFormless/scoring/pool/batch_score_promote.py`
- 调池规则：`skills/SupremeFormless/scoring/pool_rules.py`
- 回望反馈 IC/分档验证：`skills/SupremeFormless/scoring/backtest_feedback.py`
- 评分回望统一入口：`skills/SupremeFormless/backtest/feedback_loop.py` (run_full_feedback)

## 调度边界

### 评分 cron

| cron | 时间 | 用途 | 模式 |
|------|------|------|------|
| `supremeformless-score-rebalance` | 按配置 | 三评分调池入口（wrapper 直跑） | wrapper |
| `pnl-calibration-feedback` | 交易日 17:00 | PnL 校准回填 + 评分 IC/分档验证 + verified_score 批量计算 | no_agent |
| `hindsight-s73-auto-close-loop-1630` | 交易日 16:30 | S7→S3 反思任务处理 | no_agent |

### 调度约束

- Wrapper 不跑 Tushare 日更；评分调池只读数据库。评分所需行情、资金流、扩展表应由 18:05 `run_tushare_group.sh core_daily_all` 提前写入数据库。
- SupremeFormless venv 中 `requests` 依赖 `chardet>=3,<6`；若测试出现 `RequestsDependencyWarning`，优先确认 `chardet` 没有漂移到 6.x/7.x。当前 Crawl4AI 主链路依赖 `lxml~=5.3`，不要为满足 scrapling 的 `lxml>=6` 约束而直接升级破坏 Crawl4AI。


## 三维评分引擎（parallel_score.py）

三维量化评分器，由 `batch_scoring.py` 通过 `_load_scoring_submodule('parallel_score')` 动态加载。基础三维分使用量价、资金、估值流动性和财务质量；近期新闻消息面通过统一 LLM 调用链动态加减分。

单票查询、批量评分、调池任务必须共用同一评分入口和同一数据库口径：

- 三维评分：单票和批量均使用 `quick_score(..., use_realtime=False)` 的历史库口径；实时行情只用于交易计划/盘中辅助，不写入日终评分口径。
- 趋势评分：最终展示/调池分来自 `stock_pattern_score_daily.pattern_score`，并同步到 `stock_score.trending_score`；批量入库路径必须与 `score_one_stock()` 的纯趋势分一致，不叠加启动形态硬门槛或牛股样本加成。
- PnL 评分：最终展示/调池分来自 `stock_pnl_score_daily.score`，单票和批量均调用 `calc_pnl_score()`；`stock_pnl_factor_daily` 只作为 PnL 评分内部因子来源，不作为最终评分展示源。
- **PnL 分数据源（重要）**：PnL 评分**不是**持续读取 `stock_trades` 交易数据得出的。详见下方 [PnL 评分数据源详解] 一节。
- 融合报告、三维报告和 QMT 盘后复盘读取三评分时应使用严格数据库读取；缺少分数应报错并重跑对应评分任务，不使用 50 分或旧表 fallback。

### 基准权重

| 维度 | 权重 | 数据来源 |
|------|------|----------|
| tech | 0.20 | `stock_daily`（动量/均线/量价/回撤）|
| fund | 0.25 | `stock_moneyflow`（主力资金）+ `stock_daily`（成交额）|
| data | 0.35 | `daily_basic`（估值/流动性）+ `income`/`stock_fina_indicator`/`balancesheet`/`cashflow`（财务质量）|
| factor | 0.20 | Alpha Zoo 因子分；仅在实际传入 `factor_score` 时生效，缺失时不再用中性 50 拖拽总分 |

基准公式：`base_score = normalize(tech*0.20 + fund*0.25 + data*0.35 [+ factor*0.20])`

### 消息分策略
- `news_score` 仍记录雪球/社媒情绪诊断：bullish/bearish 比例推导，低样本向 50 收缩，无数据返回 50。
- 近期新闻不再作为固定权重维度进入基准总分。
- `news_bonus` 由 LLM 基于 `public.news_data` 近期新闻动态给出 -40~+40 加减分；若近期新闻已有 L1/L2 情绪且全部为中性（45-55），直接返回 0 分，避免批量评分阶段对中性新闻重复调用 LLM。
- 最终公式：`total_score = clamp(base_score + news_bonus.score, 0, 100)`；`data_score = 45%估值流动性 + 55%财务质量`，财务质量缺失时回退估值流动性。

### 异常处理
- 每个量化维度独立 fallback 到 50；消息加减分异常 fallback 到 0
- NULL/停牌/不存在的股票均有覆盖

### 接口

```python
from scoring.three_dimension.parallel_score import ParallelStockScoring
scorer = ParallelStockScoring(db_conn_str)
result = scorer.calculate_total_score('600198.SH', 50.0)
# → {'tech_score': 70.58, 'news_score': 25.0, 'data_score': 35.28, 
#    'fund_score': 43.78, 'news_bonus': {'score': -5.0, ...},
#    'total_score': 50.2, 'used_tushare_fallback': False}
```

### 已知限制
- 单边信号（如 bullish=5/bearish=0）封顶为 directional_total=2，样本量大时区分度不足
- `sentiment_score` fallback 仅通过"是否为负"判断量纲，非负值混合格式时可能量纲错位（概率低）

## PnL 评分数据源详解

PnL 评分是 **K线形态相似度打分**，不是持仓盈亏的持续跟踪，也不是 `stock_trades` 交易数据的实时形态提取。

### 每日评分运行时（calc_pnl_score()）—— 完全不读 stock_trades

每条评分的数据流（v3 模型，15 维特征）：

```
calc_pnl_score('600198.SH')
  ├─ _fetch_component_factors → ①读 stock_pnl_factor_daily (缓存) → ②无则 compute_pnl_factor()
  │                              (stock_daily 7字段 + stock_daily_basic 2字段 + stock_score)
  ├─ _fetch_window_factors     → stock_daily K线 (20日窗口)
  │     ├─ get_pattern          → 涨跌幅/振幅/斜率⇒7类形态（趋势上涨/震荡/横盘等）
  │     ├─ get_sector_heat      → 持有期平均涨跌幅（个股自身 pct_chg 均值）
  │     └─ get_volume_profile   → 缩量/放量判定（尾3日均量 vs 全窗口均量）
  ├─ _fetch_buy_point_technical_features → stock_daily 80日K线
  │     └─ close_ma20_ratio/RSI/量价比/20日高低位/动量等 8 个技术特征
  ├─ _build_feature_vector      → (trend_score + crowding + market + quality + sector_heat
  │                                + 8技术特征) 13连续 + one-hot离散
  └─ _prototype_interval_scores → 与3个缓存原型 centroid 做欧氏距离→映射到0-100分
```

**核心数据表清单**（运行时）：

| 表 | 字段 | 用途 |
|---|---|---|
| `stock_daily` | close/vol/open/high/low/pct_chg | K线均线/MACD/RSI/量价比/振幅/涨跌幅 |
| `stock_daily_basic` | turnover_rate, volume_ratio | 换手率、量比 |
| `stock_score` | tech_score, total_score | 三维评分→quality_bonus 因子 |
| `stock_index_daily` | pct_chg (000300.SH, 399006.SZ) | 大盘/创业板→market_penalty 因子 |

### prototype 原型模型——stock_trades 的唯一使用点

| 步骤 | 代码 | stock_trades 使用 |
|---|---|---|
| 模型构建（初始） | `_iter_historical_cycles()` → `_build_prototype_model()` | 遍历所有卖出日→FIFO 配对为 `stock_position_cycles`（当前 1226 笔）→ 分 profit/swing/loss 三组建 centroid |
| 模型增量更新 | `_incremental_update_prototype()` via Welford 在线算法 | 新 cycle 持久化后增量更新 centroid + max_distance，无需重建 |
| 全量重建阈值 | `_build_prototype_model()` line 920 | 增量累计达 **20 笔**触发全量重建（从 `stock_position_cycles` 读，<1s 完成） |
| 模型缓存 | `prototype_model.json`（~22KB） | key 含 `(version, sell_trade_count, max_sell_trade_date)` |
| 缓存版本 | v3（2026-06-25 升级） | 特征 v2:13 维 → v3:15 维（+hold_days, buy_amount_ratio） |
| 缓存失效检查 | `_prototype_model_cache_key()` | 读取 stock_trades 的 `COUNT(*)+MAX(trade_date)` 判断是否需要重建 |
| 每日批量**范围过滤** | `compute_pnl_factor_daily.py` | 用 stock_trades 过滤当日有交易的股票，但这**不影响评分值** |

### 容易误解的点（pitfall）

- ❌ 以为 PnL 分持续从 stock_trades 读取持仓盈亏 → ✅ 实际是当前 K线 vs 历史 K线形态的相似度
- ❌ 以为 PnL 分反映持仓浮盈浮亏 → ✅ 不感知持仓状态，只感知 stock_daily K线形态
- ❌ 以为新建交易后 PnL 分会自动变化 → ✅ 只有卖出交易数量变化触发原型模型重建时才会影响，且影响的是 centroid 位置而非个股特征
- ❌ 三区间分展示（盈利XX/震荡XX/亏损XX）容易误解为三个独立分数
- ✅ 正确解释：三个分数是**三个假设性问题**——"如果归入盈利组打几分？如果归入震荡组打几分？如果归入亏损组打几分？"——最终归属由**绝对欧氏距离最小**决定，只取归属组的分数
- ⚠️ 原型模型只依赖 stock_trades 中的**卖出记录**判断缓存过期（检查卖出笔数+最近卖出日），买入记录不影响
- ⚠️ 分组分布严重偏斜：实际运行中 profit(59笔)/loss(45笔) vs swing(1122笔)，这是 T+0 频繁交易者的正常分布（大部分盈亏在±10%内）。profit/loss centroid 样本少可能导致区分度不足

### PnL 校准反馈闭环

交易日 17:00 自动运行的 `pnl-calibration-feedback` cron（no_agent, 0 LLM token）执行三个步骤：

**步骤 1：PnL 校准回填**
- 文件: `scoring/pnl/calibration_feedback.py` 的 `run_calibration_feedback()`
- 读 `stock_pnl_score_calibration` 表 `actual_pnl_pct IS NULL` 的记录
- 优先从 `stock_position_cycles` 匹配已闭仓实际盈亏
- 未闭仓则从 `stock_daily` 计算前向 20 日收益率作为 fallback
- 更新校准表并统计汇总

**步骤 2：评分 IC/分档验证**
- 入口: `backtest/feedback_loop.py` 的 `run_full_feedback()`
- 自动验证 5 个模块：三维评分(horizon=20d)、趋势评分(horizon=10d)、PnL 评分(horizon=20d)、调池规则、形态选股
- 各模块调用 `backtest_feedback.py`:
  - `validate_score_ic()` — 评分 vs 后市收益率的信息系数
  - `validate_score_quantile()` — 高分档 vs 低分档的胜率区分度
  - `get_score_optimization_suggestions()` — 基于 IC/胜率生成调参建议

**步骤 3：verified_score 批量计算**
- 文件: `analysis/hindsight/score_calculator.py` 的 `batch_calculate_scores()`
- 基于 `hindsight.hindsight_validation` 表中的验证记录
- 计算 deviation(40%) + attribution(30%) + trade_success(30%) → 0-10 verified_score

**自动调参策略**: 只输出报告和 validation 记录，不自动修改参数。验证结果写入 `hindsight.hindsight_validation`（类型 `score_*_suggestion`），主公通过回望日报审阅后手动调参。详见 `backtest/feedback_loop.py` 的 `apply_suggestions()`。

### 如果要使 PnL 分感知持仓动态

需在特征向量中增加交易特征维度（如持仓天数、仓位占比、浮盈浮亏状态、T+0 频率等），修改 `pnl_score.py` 的 `_build_feature_vector()` 和 `_build_prototype_model()`。当前版本不包含这些维度。

## 调池口径

- Promote：三评分中至少 2 个高于阈值，默认阈值 80。
- Demote：三评分中至少 2 个低于阈值。
- Remove：总分过低或 PnL 分过低。
- Watch：仅 1 个评分不满足阈值，或趋势分出现异常跃升。

具体阈值以 `skills/SupremeFormless/scoring/pool/constants.py` 和当前代码为准，不在会话中临时杜撰。

## 输入

- 股票池范围（recommend/candidate/portfolio/live/all）、交易日、样本窗口
- 股票列表、实时行情、新闻/情绪上下文
- 调池常量：阈值、触发次数、权重配置

## 输出

- 每股三维明细（`tech` / `fund` / `data` / `news_bonus` / `total_score`）
- 调池动作与原因（Promote / Demote / Remove / Watch）
- 回看报告输入：`scoring` -> `backtest` 的可复核中间产物

## 禁止事项

- 不在 `scoring` 内直接执行买卖或改写持仓。
- 不把 `news_bonus` 当作唯一决策来源；缺口时必须降级。
- 不临时改写阈值或权重，需同步更新配置与版本记录。

## 验证清单

- [ ] 评分前已确认行情与新闻新鲜度。
- [ ] 输入参数（池子、日期、阈值）与实际执行一致。
- [ ] 每条调池动作均有可追溯来源与置信度说明。

## Check

- [ ] 已确认股票池范围：recommend / candidate / portfolio / live / all。
- [ ] 评分前已确认行情和新闻数据新鲜度。
- [ ] 输出区分评分建议和交易建议。
- [ ] 调池写入前已说明 promote / demote / remove / watch 的原因。

> **2026-05-28 变更**：单票个股分析入口统一到 `analysis/stock_analysis`（参考 vibe-trading `report-generate` 的个股投研报告模块）。`scoring/` 只做批量评分（调池/日终），单次个股分析请走 `cd skills/SupremeFormless && python3 analysis/stock_analysis/cli.py <CODE>`。
