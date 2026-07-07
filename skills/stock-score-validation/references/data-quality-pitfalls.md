# SupremeFormless 评分数据质量陷阱

2026-07-07 从 ad-hoc 评分验证中发现的数据质量问题和解决记录。

## 陷阱 1：stock_daily.pct_chg 全为 NULL

### 发现
`stock_daily` 表中 `pct_chg` 和 `pre_close` 字段在所有日期所有股票均为 NULL。

```sql
SELECT trade_date, COUNT(*) as total, COUNT(pct_chg) as has_pct
FROM stock_daily
GROUP BY trade_date ORDER BY trade_date DESC LIMIT 10;
-- 结果: has_pct 始终为 0
```

### 影响
- 无法使用 `pct_chg` 作为特征或目标变量
- PnL 评分中 `get_sector_heat()` 函数如果依赖 `pct_chg` 会受影响
- 所有需计算涨跌幅的地方必须从 `close` 自行推导

### 解决方案
通过相邻 trading day 的 close 计算：

```python
# 先排序所有交易日
sorted_dates = ['20260603', '20260604', ...]

# 建立前向映射
fwd_map[date][1] = 该日期后第1个交易日
fwd_map[date][2] = 该日期后第2个交易日
fwd_map[date][4] = 该日期后第4个交易日

# 远期收益率 = (close[t+n] / close[t] - 1) * 100
```

### 建议
排查数据采集 pipeline（`run_tushare_group.sh core_daily_all`），确认 `daily` 表的 `pct_chg` 字段是否在 API 返回中存在但写入时被忽略。

## 陷阱 2：日期格式不一致

### 发现
`stock_score.trade_date` 与 `stock_daily.trade_date` 类型不同：

| 表 | 字段 | 类型 | 格式示例 |
|---|---|---|---|
| stock_score | trade_date | `date` | `2026-07-01` (YYYY-MM-DD) |
| stock_daily | trade_date | `varchar` / `text` | `20260701` (YYYYMMDD) |

### 影响
直接 `=` 比较会返回 0 条记录：

```sql
-- 错误！永不匹配
SELECT * FROM stock_score ss
JOIN stock_daily sd ON sd.ts_code = ss.ts_code
  AND sd.trade_date = ss.trade_date  -- date vs string, 格式不同
```

### 必须使用格式转换

#### stock_score → stock_daily（date → string）
```sql
AND sd.trade_date = to_char(ss.trade_date, 'YYYYMMDD')
```

#### stock_daily → stock_score（string → date）
```sql
AND to_char(ss.trade_date, 'YYYY-MM-DD') IN ('2026-07-01', ...)
```

## 陷阱 3：评分分布严重偏左

### 发现
2026年6月窗口内，stock_score 的 total_score 分布：

| 档位 | 区间 | 样本数 | 占比 |
|---|---|---|---|
| E(卓越) | ≥90 | 0 | 0% |
| A(优秀) | 80-89 | 0 | 0% |
| B(良好) | 70-79 | 4 | ~0.1% |
| C(一般) | 60-69 | 312 | 6.4% |
| D(差) | <60 | 4556 | 93.5% |

### 影响
- 分桶胜率验证集中在 D 档（<60分），高分档无样本
- 无法验证 "高分档后市理应比低分档好" 的核心假设
- Spearman 相关性受限于评分方差过小

### 排查方向
- 检查评分算法的中心化/归一化逻辑
- 确认是否近期市场环境导致整体评分被压低
- 检查评分公式中各维度的权重是否失衡

## 陷阱 4：stock_score.active 字段

`stock_score.active` 字段为布尔型。查询时如需最新有效评分，应加 `AND active = true` 过滤。

## 陷阱 5：hindsight 回望表无数据

### 发现
`hindsight.hindsight_validation`, `hindsight.hindsight_claim`, `hindsight.hindsight_decision`, `hindsight.hindsight_score` 四个表均为空。

### 影响
- verified_score 无法计算（依赖 validation 记录）
- 回望闭环未运行
- 无法追溯评分决策和验证历史

### 排查方向
- 检查 hindsight S73 cron 是否正常运行（hindsight-s73-auto-close-loop-1630）
- 检查 pnl-calibration-feedback cron 的 run_full_feedback() 输出
- 确认 hindsight schema 是否已完整初始化
