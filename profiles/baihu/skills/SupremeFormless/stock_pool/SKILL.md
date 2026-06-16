---
name: supremeformless-stock-pool
description: 当需要处理 SupremeFormless 推荐池、备选池、观察池、形态选股、股票池展示或股票池调度边界时使用。
---

# Stock Pool 股票池模块

`stock_pool` 处理推荐、备选、观察和形态选股相关任务。它负责候选集合，不负责主公持仓账务或模拟盘委托。

## 输入

- 选股目标与约束：候选池类型、过滤条件、形态参数、风控阈值
- 时间窗口：任务触发日期、回补范围、池更新频率
- 数据依赖：`scoring/pool_rules.py`、`pattern_selector.py` 与评分上下文

## 输出

- 形态与候选池快照（推荐/备选/观察）
- 调池候选列表与变更原因
- 任务日志与错误归因（供 `analysis/backtest` 复核）

## 入口

- 形态选股：`skills/SupremeFormless/stock_pool/pattern_selector.py`
- 调池规则：`skills/SupremeFormless/scoring/pool_rules.py`
- 三评分批处理：`skills/SupremeFormless/scoring/pool/batch_score_promote.py`

## 调度边界

- Cron 名称：`形态选股`
- Cron 脚本：`skills/SupremeFormless/stock_pool/pattern_selector.py`
- Cron 日志：`logs/pattern_selector/cron.log`
- 不写入星选日志目录，避免与 `星选资讯分析` 混淆。

## 边界

- 推荐池/备选池是研究和筛选对象，不等于真实持仓。
- 主公持仓变更走 `portfolio_pool`。
- 模拟盘变更走 `qmt`。

## 禁止事项

- 不在此层直接修改 `public.portfolio_holding` / `public.stock_trades`。
- 不把候选池变更直接转为下单动作。
- 不写入星选日志目录，避免与星选资讯审计口径混淆。

## Check

- [ ] 已确认操作对象是研究股票池，不是持仓账户。
- [ ] 调池原因能追溯到评分、形态、新闻或人工指令。
- [ ] 输出保留代码后缀和池类型。

## 核验清单

- [ ] 选池规则与候选变更有来源文件（`pool_rules.py`）与时间窗口。
- [ ] 新增/剔除记录可审计（时间、原因、触发模块）。
- [ ] 候选池与持仓池边界明确，未混淆执行与研究域。

## 板块题材推荐集成

形态选股任务（`pattern_selector.py`）在全市场形态扫描 + PnL 评分完成后，**自动调用 `sector/` 模块**（`SectorFetcher` + `SectorAnalyzer`）计算板块题材评分：

1. **数据源**：`moneyflow_ind_dc`（东方财富行业/概念/地域资金流，通过 Tushare 采集）
2. **评分权重**：技术面 45% + 资金流 35% + 题材热度 20%
3. **筛选标准**：推荐关注 TOP3（综合分≥70 + 资金流正常），规避 3（综合分≤40或破位+连续流出）
4. **存储**：`public.sector_recommendation_daily` 表（`(trade_date, category, rank)` 联合主键，幂等写入）
5. **消费**：融合晚间报告 Part4 优先从此表读取板块推荐/规避数据

> 板块计算为尽力而为的增强功能，异常时不阻断形态选股主流程。
