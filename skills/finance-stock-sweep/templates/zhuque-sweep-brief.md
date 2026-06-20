# 任务：<X> sweep 方案设计（朱雀 L4 只给方案不执行）

## 背景
- 数据范围：[交易记录起止日期] ~ [结束日期]
- 标的数：[distinct ts_code 数]
- 涉及 trade_type 类型：[列出]
- 当前生命周期状态：[active / closed / pending_close 数量]
- QMT 实盘状态：[已下线/运行中]
- 本地 sf schema 状态：[在线/离线]

## 真相源（必须用）
- public.portfolio_holding（status='active','closed','pending_close'）
- public.stock_trades（trade_type IN 列表）
- skills.SupremeFormless.core.realtime_quote.get_realtime_quotes（现价）
- skills.SupremeFormless.backtest.core.data_fetcher（历史日线）
- public.stock_daily + public.stock_adj_factor（前复权）

## 必须输出（朱雀方案文档 §1-§6）

### §1. 参数网格
- **主网格**：<e.g. [0.03, 0.04, ..., 0.20] step 1%，步长理由>
- **辅助网格**（如 ATR）：<e.g. [1.0, 1.5, 2.0, 2.5, 3.0, 3.5] × ATR(14)>
- 选择依据（敏感区密集、对照组宽步长、避免过拟合）

### §2. 对比指标（必含 8 项）
1. 年化收益
2. 最大回撤
3. 夏普比率
4. 胜率（盈利交易占比）
5. 盈亏比（avg_win / |avg_loss|）
6. profit_factor
7. 平均持仓天数
8. 平均止损触发距买入天数
9. 止损触发率

### §3. 样本分组维度（必含 4 项）
1. **holding_bucket**：短线 <5d / 中线 5-20d / 长线 >20d
2. **vol_bucket**：按 ATR14/price 三等分（low/mid/high）
3. **actual_pnl_bucket**：事后诊断（actual_loser / actual_winner）—— 仅诊断用
4. **year**：按年分组（2022/2023/2024/2025/2026）

### §4. 回测口径（必含 5 项）
- **成本**：fee=0.000135 (买卖各), stamp=0.0005 (卖方印花税), slippage=0.0005 (主 5bp)
- **触发后动作**：全卖（主口径）；50% 部分减仓（可选）
- **T+0 carry**：止损触发后**不**同日买回继承；如需 allow_same_day_rebuy=True 作为敏感性
- **复权**：前复权 OHLC 做触发判断；真实成交 PnL 用 stock_trades.price 原始价
- **触发价格**：close_next_open（主口径）；low_touch（敏感性）

### §5. 报告输出位置
- 人读：`~/.hermes/skills/SupremeFormless/backtest/reports/<sweep>_<YYYYMMDD>.md`
- 机读：`<...>.json`
- 逐 lot：`<...>_trades.csv`（用于主公追问时大象直接 pandas）

### §6. 关键数据预处理（必含 3 项）
1. **每笔买入需要持仓区间内日线**：
   - open/high/low/close + adj_factor + volume
   - 范围：`min(entry_date) - 30 trading days` ~ `max(exit_or_cutoff_date) + 1 trading day`
2. **止损基准**：
   - 主基准 fixed：`stop_line = adjusted_entry_price * (1 - hard_stop_pct)`
   - 对照 trailing：`stop_line = max_close_since_entry * (1 - trailing_stop_pct)`
3. **真实卖出 vs 模拟止损时间优先**：
   - 谁先发生谁生效
   - 同日无法排序 → 真实卖出优先（保守处理）

## 回测脚本骨架（朱雀设计）
- 每轮独立 brief：baseline 命令 / candidate 输出 / quick_validate+grader+comparator 规则
- 参考：`references/sweep-engine-skeleton.py`（如已附）

## 边界（严格按 auto-evolution skill）
- 不动 excluded 高后果（provider/keys/permissions/live trading/cron/restart/migration）
- 不动实盘账务
- source / core_md 走 review_gate + auto_commit
- wiki / memory / runtime no-git，不进 review_gate 路径
- 5 轮跑完前不写 wiki entry（commit hash sequencing）

## 完成后回报
1. 方案文档绝对路径
2. 关键决策依据（参数为什么选这组、为什么这样分组、口径为什么这么定）
3. 回测阶段青龙/青蛇需执行的步骤清单（每轮独立 brief 草稿）
4. 是否需要更多数据/前置条件（如 27B 不可用 / 数据不全）
5. Risk tier 评估（per-round + cumulative）

## 不变量
- 朱雀不改文件 / 不 commit / 不派执行
- 朱雀方案默认按 rules/routing.md 落地（主公 2026-06-15 选 A）
- 输出用 Markdown 写到指定路径，末行 `PLAN_READY` 标志