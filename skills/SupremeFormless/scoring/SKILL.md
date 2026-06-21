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
- PnL 评分：`skills/SupremeFormless/scoring/pnl/pnl_score.py`
- 三评分调池：`skills/SupremeFormless/scoring/pool/batch_score_promote.py`
- 调池规则：`skills/SupremeFormless/scoring/pool_rules.py`
- 回望反馈：`skills/SupremeFormless/scoring/backtest_feedback.py`

## 调度边界

- Cron 名称：`supremeformless-score-rebalance`
- Cron 入口：`skills/SupremeFormless/scripts/run_score_cron_wrapper.sh`
- Cron 应使用 `exec:` 直跑 wrapper，避免 agent 自行执行时被短 timeout 中断。
- Wrapper 不跑 Tushare 日更；评分调池只读数据库。评分所需行情、资金流、扩展表应由 18:05 `run_tushare_group.sh core_daily_all` 提前写入数据库。
- SupremeFormless venv 中 `requests` 依赖 `chardet>=3,<6`；若测试出现 `RequestsDependencyWarning`，优先确认 `chardet` 没有漂移到 6.x/7.x。当前 Crawl4AI 主链路依赖 `lxml~=5.3`，不要为满足 scrapling 的 `lxml>=6` 约束而直接升级破坏 Crawl4AI。


## 三维评分引擎（parallel_score.py）

三维量化评分器，由 `batch_scoring.py` 通过 `_load_scoring_submodule('parallel_score')` 动态加载。基础三维分使用量价、资金、估值流动性和财务质量；近期新闻消息面通过统一 LLM 调用链动态加减分。

单票查询、批量评分、调池任务必须共用同一评分入口和同一数据库口径：

- 三维评分：单票和批量均使用 `quick_score(..., use_realtime=False)` 的历史库口径；实时行情只用于交易计划/盘中辅助，不写入日终评分口径。
- 趋势评分：最终展示/调池分来自 `stock_pattern_score_daily.pattern_score`，并同步到 `stock_score.trending_score`；批量入库路径必须与 `score_one_stock()` 的纯趋势分一致，不叠加启动形态硬门槛或牛股样本加成。
- PnL 评分：最终展示/调池分来自 `stock_pnl_score_daily.score`，单票和批量均调用 `calc_pnl_score()`；`stock_pnl_factor_daily` 只作为 PnL 评分内部因子来源，不作为最终评分展示源。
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
