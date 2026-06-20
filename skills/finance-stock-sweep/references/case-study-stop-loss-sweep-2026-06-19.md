# Stock Sweep 实战案例 — 2026-06-19 止损 sweep

## 背景

主公问"止损放在百分之几最优"——典型的 stock sweep 任务。完整跑完 5 段流程耗时 ~60 min（不含 5 轮 auto-evolution），落地 3 个 commit（acf120dd / ad80f656 / e4ba0b39）+ review_gate 修复（d1bc9496）+ fine grid 报告。

## 5 段流程实战记录

### 段 1：数据勘察（大象 ~3 min）

`scripts/explore_stock_data.py` 一键跑出 7 段数据：

```
1. 持仓现状
  active                2
  closed                9
  pending_close         5

2. 交易记录统计 (2022-10-31 ~ 2026-06-18)
  买入              n=  1214  2022-10-31 ~ 2026-06-17
  卖出              n=  1028  2022-11-02 ~ 2026-06-18
  卖出（还款）      n=     2  2023-08-16 ~ 2023-11-24
  融资买入          n=   431  2022-10-31 ~ 2026-05-21
  buy               n=    10  2026-05-19 ~ 2026-06-16
  sell              n=     3  2026-05-27 ~ 2026-06-16

3. 标的总数: 296

4. OHLC 覆盖率（缺失 8 只）
  159850.SZ H股50       16
  513330.SH 恒生互联     8
  513120.SH HK创新药     5
  835305.BJ 云创数据     3
  873576.BJ 天力复合     2
  159920.SZ 恒生ETF      2
  835640.BJ 富士达       2
  118027.SH 宏图转债     2

6. 当前 active 持仓
  002600.SZ 领益智造  shares=113600  cost=15.26  buy_date=2026-06-16
  300724.SZ 捷佳伟创  shares=  3000  cost=73.49  buy_date=2026-05-27
```

**关键决策**：
- 8 只缺失标的（ETF/转债/北交所）必须在 sweep 中排除
- 涉及 4 种 trade_type（买入/卖出/融资买入/buy/sell）→ 中英文都要映射
- 实际有盈亏的卖出：~1030 笔（足够统计）

### 段 2：朱雀方案（zhuque ~15 min）

派 zhuque 出 1359 行完整方案 → `~/.hermes/reports/agent_artifacts/2026-06-19/zhuque_sweep_design.md`

**朱雀方案关键决策**：
- 主网格 3-20% 步长 1%
- 触发口径：close_next_open（主）vs low_touch（敏感性）
- T+0 carry：止损触发后不继承同日买回
- 复权：前复权 OHLC
- 报告三层结论：严格最优 / 实用最优 / 分水岭

### 段 3：青龙主 sweep（qinglong ~25 min）

派 qinglong 跑 11 个 stop_pct 的完整 sweep → `~/.hermes/skills/SupremeFormless/backtest/reports/stop_loss_sweep_20260619.{md,json}` + `_trades.csv`

**11 stop_pct × 1914 lot = 21054 行 trades.csv**（11 个 stop_pct 全部包含）

### 段 4：精细网格迭代（~15 min）

**主公追问 1**："5%/6%/7% 各自效果如何" → 大象直答（filter + groupby）< 1 min
**主公追问 2**："6.2% 精细到 0.1%" → 派 qingshe 跑 5.0-7.5% 步长 0.1% = 26 个点，~12 min
**主公追问 3**："6.3% 最优吗" → 大象直答 26 点表（已在 sweep 报告），< 1 min

**3 次追问 < 5 min 完成**（数据复用 + 精细 sweep + 直接答）

### 段 5：三层结论

- **严格最优**：7.4%（PnL 125.1 万 / 夏普 0.50 / 胜率 49.71%）
- **实用最优**：7.0%（整数 + 落在高原创内，PnL 124.2 万）
- **分水岭**：6.3%（中线盈亏分水岭 + 短线 PnL 峰）

## 主公持仓风险

| 标的 | 成本 | 现价 | 距 5% 止损 | 距 7% 止损 | 距 10% 止损 |
|---|---|---|---|---|---|
| 002600.SZ 领益智造 | 15.26 | 16.82 | +16.0% | +18.5% | +22.5% |
| 300724.SZ 捷佳伟创 | 73.49 | 72.88 | **+4.4%** | +6.6% | +10.2% |

→ **捷佳伟创距 5% 止损线仅 4.4%**，如主公参考 5% 止损派则接近触发线。

## 5 轮 auto-evolution 派工（独立任务链）

主公在 sweep 跑完后追加触发"跑 5 遍自动进化 skill"——5 轮 manual_multi_round（同一 target 多轮迭代打磨 dispatcher.sh 的 Broken pipe / no_change 证据分类）：

- ✅ Round 01 acf120dd（test harness，accepted_by_zhuque_exception）
- ✅ review_gate 修复 d1bc9496（GLM heredoc 根因 + Codex env 隔离 + diagnostics）
- ✅ Round 02 ad80f656（run-scoped freshness）
- ✅ Round 03 e4ba0b39（Broken pipe → BLOCKED）
- 🔄 Round 04 / 05 待跑

详见 `skills/local-imports/auto-evolution` § Pitfall AE-1~AE-8。

## 教训

1. **8 只 OHLC 缺失标的必须排除**——不排除会让 sweep 跑出 422 / 缺数据
2. **trade_type 中英文都要映射**——买入/卖出 vs buy/sell 是同一回事，但 stock_trades 表里并存
3. **FIFO lot 构造**——从 stock_trades 构造，不用 portfolio_holding 聚合（聚合成本已混合多笔买入）
4. **三层结论**——主公要"实用最优 + 分水岭"，不机械取严格最优
5. **主公追问"X% vs Y%" → 大象直接 pandas 读 csv**——不要派朱雀/青龙重跑（30+ min 浪费）
6. **报告附当前 active 持仓距各止损线距离**——主公常问"会不会被砍到"，直接给数字
7. **GLM-5.2 对 bash heredoc-in-$(...) diff 有盲区**——见 auto-evolution § Pitfall AE-2
8. **Codex 401 是 env 污染不是额度未恢复**——见 auto-evolution § Pitfall AE-3