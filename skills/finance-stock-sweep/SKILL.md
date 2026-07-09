---
name: finance-stock-sweep
description: |
  Stock trading parameter sweep workflow — stop loss / position sizing / take profit 类的多标的、多参数回测。
  覆盖数据勘察 → L4 sweep 派工 → 精细网格迭代 → 分组对比 → 三层结论（严格最优 / 实用最优 / 分水岭）。
  适用：A股 / 港美股持仓池的回测参数选择、策略对比、单参数精细化。
  不适用：个股分析（用 supremeformless/analysis/stock_report 或 stock_analyze.sh）、研报编写、实时行情查询。
triggers:
  - "止损 sweep"
  - "stop loss sweep"
  - "参数 sweep"
  - "stock sweep"
  - "回测 sweep"
  - "最优百分比"
  - "止盈止损 sweep"
  - "仓位 sweep"
  - "持仓池 sweep"
version: 0.1.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [finance, stock, backtest, sweep, sf, supremeformless]
    related_skills:
      - supremeformless-backtest
      - supremeformless-trade-wisdom
      - supremeformless-portfolio-pool
      - supremeformless-analysis/technical_forecast
---

# Finance Stock Sweep — 参数 sweep 完整工作流

> 当主公问"X% / 仓位 / 止盈止损 / 参数 最优多少"或要扫参数网格 → 走本 skill 的标准 5 段流程。
> 已知触发：止损百分比 sweep、仓位管理 sweep、止盈 sweep、参数选择。

## 触发判断（30 秒自检）

1. **主公问"X 最优多少 / 选 X% 还是 Y%"** → 进入本 skill
2. **主公问"扫参数 / 多组对比 / 不同分组下效果"** → 进入本 skill
3. **主公问"分析 X 个股"** → 不进入（用 supremeformless-analysis/stock_report 或 stock_analyze.sh）
4. **主公问"持仓调整 / 仓位建议"** → 部分进入（先用本 skill 出回测证据，再走 trade_wisdom 提炼经验）

## 标准 5 段流程（耗时参考：30-60 min 端到端）

### 段 1：数据勘察（大象直答，~5 min）

```bash
# 1.1 数据真相源
PGPASSWORD=$(grep GLM_API_KEY /Users/loyuruan/.hermes/.env | head -1 | cut -d= -f2)
# 或从 .env 读
psql -h 127.0.0.1 -U postgres -d supremeformless -c "
SELECT 'active' as k, count(*)::text as v FROM public.portfolio_holding WHERE status='active'
UNION ALL SELECT 'closed', count(*)::text FROM public.portfolio_holding WHERE status='closed'
UNION ALL SELECT 'pending_close', count(*)::text FROM public.portfolio_holding WHERE status='pending_close'
UNION ALL SELECT 'stock_trades_total', count(*)::text FROM public.stock_trades
UNION ALL SELECT 'trades_buy', count(*)::text FROM public.stock_trades WHERE trade_type IN ('买入','buy','融资买入')
UNION ALL SELECT 'trades_sell', count(*)::text FROM public.stock_trades WHERE trade_type IN ('卖出','sell','卖出（还款）')
UNION ALL SELECT 'distinct_stocks', count(DISTINCT ts_code)::text FROM public.stock_trades;
"
```

**关键数据点**（必须知道才能设计 sweep）：
- 交易记录时间跨度（start_date / end_date）
- 标的总数（distinct ts_code）
- 涉及 trade_type 类型（中文"买入"/"buy"/"融资买入"/"卖出"/"sell"/"卖出（还款）"）
- 是否有同日同标的的 carry（T+0 处理）
- 现价来源：`skills.SupremeFormless.core.realtime_quote.get_realtime_quotes`
- 行情数据：`public.stock_daily` + `public.stock_adj_factor`（覆盖完整性）

### 段 2：派朱雀设计 sweep 方案（L3 困难，~15-25 min）

**必派朱雀**——sweep 设计涉及研究/方案/技术取舍（参数网格、对比指标、样本分组、回测口径）。按 `hermes-routing-brain` L3 流程。

**brief 模板**（精简版，详细见 `templates/zhuque-sweep-brief.md`）：
```markdown
# 任务：<X> sweep 方案设计（L4，朱雀只给方案不执行）

## 背景
- 数据：[段 1 数据勘察结果]
- 标的数 / 时间跨度 / 现价来源 / 行情库
- QMT 实盘状态 / 本地 sf schema 状态

## 必须输出（朱雀）
1. **参数网格**：<主网格> + <辅助网格>，理由 + 来源
2. **对比指标**：年化收益 / 最大回撤 / 夏普 / 胜率 / 盈亏比 / 平均持仓天数 / 平均止损触发距买入天数 / 止损触发率
3. **样本分组维度**：holding_bucket (短线 <5d / 中线 5-20d / 长线 >20d) + vol_bucket (按 ATR14/price 三等分) + actual_pnl_bucket (事后诊断) + year
4. **回测口径**：
   - 成本：fee=0.000135, stamp=0.0005（参考 skills/SupremeFormless/portfolio_pool/references/accounting_rules.md）
   - 触发后动作：全卖（主口径）vs 部分减仓
   - T+0 carry：止损触发后是否同日买回继承
   - 复权：前复权 OHLC 做触发判断 + 真实成交 PnL 用 stock_trades.price 原始价
   - 触发价格：close_next_open（主口径）vs low_touch（敏感性）
   - 止损基准：fixed stop（主）vs trailing stop（对照）
5. **报告输出位置**：`~/.hermes/skills/SupremeFormless/backtest/reports/<sweep>_<date>.md`
6. **关键数据预处理**：
   - 每笔买入需要持仓区间内的日线最高/最低/收盘价
   - 止损基准：fixed (买入价 vs 当前收盘价) vs trailing (买入后最高收盘价 vs 当前收盘价)
   - 已了结交易真实卖出 vs 模拟止损按时间优先；同日无法排序真实卖出优先
7. **回测脚本骨架**：每轮独立 brief（baseline 命令 / candidate 输出 / quick_validate+grader+comparator 规则）

## 边界（严格按 auto-evolution skill）
- 不动 excluded 高后果（provider/keys/permissions/live trading/cron/restart/migration）
- 不动实盘账务
- source / core_md 走 review_gate + auto_commit
- wiki / memory / runtime no-git，不进 review_gate 路径
- 5 轮跑完前不写 wiki entry（commit hash sequencing）

## 完成后回报
- 方案文档绝对路径
- 关键决策依据（参数为什么选这组、为什么这样分组、口径为什么这么定）
- 列出回测阶段青龙需执行的步骤清单
- 是否需要更多数据/前置条件
```

**参考现有方案**：`/Users/loyuruan/.hermes/skills/SupremeFormless/backtest/reports/2026-06-19/` 下的 stop_loss_sweep_design_*.md（1359 行完整范本）

### 段 3：派青龙/青蛇 27B 跑 sweep（L2 执行，~10-30 min）

按朱雀方案派 27B 执行回测。brief 模板见 `templates/qingshe-sweep-brief.md`。

**5 阶段评估**（auto-evolution skill 标准）：
1. **quick_validate**：patch 只改 allowed files + bash/python syntax OK
2. **grader**：pytest tests/test_auto_evolution_contract.py -q -o 'addopts=' 全过
3. **comparator**：baseline (2 failed) → candidate (0 failed)
4. **review_gate high tier PASS**（~/.hermes/scripts/review_gate.sh）
5. **commit + 报告**（auto_commit 路径 + tier + verdict）

**典型实现模式**：
```python
# scripts/sweep_engine.py 骨架
def build_fifo_lots(trades):
    """FIFO lot 构造（按朱雀方案 §6.2）"""
    open_lots = {}  # ts_code -> list of LotEpisode
    episodes = []
    for row in trades.itertuples():
        if row.side == 'buy':
            lot = LotEpisode(lot_id=f"{ts_code}-{row.id}", entry_dt=row.trade_dt, ...)
            open_lots[ts_code].append(lot)
            episodes.append(lot)
        elif row.side == 'sell':
            # FIFO 消耗 open lots
            ...
    return episodes

def simulate_lot(lot, ohlc_data, hard_stop_pct, ...):
    """lot 级模拟 + fixed stop 检测"""
    # 1. 计算 stop_line = adjusted_entry_price * (1 - hard_stop_pct)
    # 2. 持仓区间内逐交易日检测 close <= stop_line
    # 3. 触发 → next_open execution; 不触发 → 真实卖出/截止估值
    # 4. 时间优先：真实卖出 vs 模拟止损谁先发生
    ...

def aggregate_metrics(results, group_keys):
    """按分组聚合指标（年化、回撤、夏普、胜率等）"""
    ...
```

### 段 4：精细网格迭代（大象直答 or 派青蛇补跑，~5-15 min）

主公追问"X% vs Y%" / "X 精细到 0.1%" 时：

**情况 A：已有 sweep csv 含 X / Y 数据** → **大象直接 pandas 读 csv + groupby**（<1 min，不要重跑）
```python
import pandas as pd
df = pd.read_csv("<sweep>_<date>_trades.csv")
m = (df["stop_mode"]=="fixed") & (df["trigger_mode"]=="close_next_open") & (df["slippage_rate"]==0.0005)
df = df[m]
# 按需 filter holding_bucket / vol_bucket / year / ts_code
# groupby stop_pct, agg {total_pnl=net_pnl.sum(), win_rate=(net_pnl>0).mean(), ...}
```

**情况 B：需新精细网格**（如 0.1% 步长、5.5-7.5% 11 点） → **派青蛇 27B 补跑**（5-15 min）
- brief 写明"复用已有 sweep，只跑新精细网格"
- 复用脚本 + 加新 grid 配置

**情况 C：替代算法**（ATR/trailing 等） → **L4 派朱雀方案 + 青龙执行**（30+ min）

详见 `hermes-routing-brain` §"数据复用型追问分流"。

### 段 5：三层结论汇报（避免主公拿单点当真）

报告"最优点"是单点，但实战应区分：

- **严格最优**：网格内 PnL/夏普/胜率三冠（可能非整数，如 7.4%）
- **实用最优**：整数 stop_pct + 落在高原创内（CV<1% 平坦区，如 7.0%）
- **分水岭**：某指标突变点（中线盈亏分水岭 6.3% / 短线 PnL 峰）

**主公通常要"实用最优 + 分水岭信息"，不要机械取严格最优**。

报告里要明确三层：

```markdown
# 报告模板
## 1. Run Card
## 2. Data Validation（含 8 只 ETF/转债/BJ 标的排除）
## 3. Parameter Grid（主网格 + 辅助网格）
## 4. Overall Results（11 个 stop_pct × 多指标表）
## 5. Grouped Results（holding_bucket + vol_bucket + actual_pnl_bucket + year）
## 6. Robustness Checks（slippage 0/5/10bp + close_next_open vs low_touch）
## 7. Interpretation（严格最优 / 实用最优 / 分水岭 / 是否值得 ATR 二阶段）
## 8. Active Positions — Distance to Stop Lines（当前持仓距各止损线距离）
## 9. Limitations
## 10. Next Steps
```

## 当前持仓风险检查（每次 sweep 必做）

报告末尾加当前 active 持仓距各止损线距离：

```sql
SELECT ts_code, name, shares, cost_price, status
FROM public.portfolio_holding
WHERE status='active';
```

然后用 `get_realtime_quotes` 拉现价 → 计算 `dist_to_X% = (current_price / cost_price - 1) - X%`。

**主公常问**："我现在的持仓会不会被止损线砍到？" → **直接答**距各档止损线距离 + 是否已触发。

## 关键陷阱（实战 2026-06-19）

1. **8 只标的 OHLC 缺失**（ETF / 转债 / 北交所）：
   - stock_daily 不含这些品种的行情
   - sweep 必须**排除**这 8 只
   - 在 validate-only 阶段显式报告"8 只标的因 OHLC/复权因子缺失被排除，覆盖 N 笔交易"

2. **trade_date 精度**：
   - 实际为 timestamp 含时分秒
   - 同日同标的买卖可排序（影响 T+0 carry 处理）
   - 若只有 date → 保守处理（真实卖出优先）

3. **FIFO lot 构造**：
   - 从 stock_trades 构造，不用 portfolio_holding 聚合
   - 一笔 sell 可拆多个 lot 的 actual_exit
   - 用 portfolio_holding 校验最终剩余股数

4. **真实卖出 vs 模拟止损时间优先**：
   - 真实卖出事件先发生 → 用真实卖出价退出
   - 模拟止损先发生 → 用模拟止损执行价退出 + 忽略后续真实卖出
   - 同日无法排序 → 真实卖出优先（保守）

5. **GLM-5.2 盲区**：bash heredoc-in-$(...) 模式 diff 会 false positive FAIL → 见 `auto-evolution` § Pitfall AE-2

## 与其他 skill 的关系

| Skill | 关系 |
|---|---|
| `supremeformless-backtest` | **直接复用**——backtest engine + data_fetcher 现成 |
| `supremeformless-trade-wisdom` | **sweep 后**——回测结论提炼交易经验 |
| `supremeformless-portfolio-pool` | **数据真相源**——portfolio_holding + stock_trades |
| `supremeformless-analysis/technical_forecast` | **个股技术预判**（不同场景——单股技术面，不是 sweep） |
| `auto-evolution` | **派工流程**——L4 sweep 涉及 5 轮 manual_multi_round 模式 |
| `hermes-routing-brain` | **派工决策**——L1/L2/L3/L4 分流 + Pitfall 70/71/72 派工 brief 规范 |

## 完成判据

5 段全部跑完 + 报告含三层结论 + 当前持仓风险检查：

1. ✅ 数据勘察段 1
2. ✅ 朱雀方案段 2（含 5 段 brief：参数网格/指标/分组/口径/脚本骨架）
3. ✅ 27B 执行段 3（含 5 阶段评估 + review_gate PASS + commit）
4. ✅ 精细网格段 4（主公追问时按需展开）
5. ✅ 三层结论段 5（严格/实用/分水岭）

报告路径：
- 人读：`~/.hermes/skills/SupremeFormless/backtest/reports/<sweep>_<date>.md`
- 机读：`<...>.json`
- 逐 lot：`<...>_trades.csv`（用于主公追问时大象直接 pandas）

## 不做（边界）

- ❌ 不改实盘账务（portfolio_holding / stock_trades / portfolio_cash_balance）
- ❌ 不派实盘交易（用 supremeformless-modules-strategies + supremeformless-modules-operations）
- ❌ 不写个股分析报告（用 stock_report 或 technical_forecast）
- ❌ 不做实时行情查询（用 supremeformless-core-realtime_quote 但不进入 sweep 主循环）
- ❌ sweep 报告不直接改实盘风控参数（仅给建议区间，由主公决策采纳）

## 未做的（如主公要继续）

- **ATR 二阶段 sweep**（Z.AI Coding Plan 默认做固定百分比 sweep；ATR 需要朱雀重新出方案）
- **跨标的策略对比**（如 sweep vs MA 止盈）
- **多账户聚合回测**（多 portfolio_holding 账户）
- **实盘模拟跑**（sweep 结论 + 当前持仓 → 模拟未来 1 周/1 月/1 季）