---
name: stock-score-validation
description: 评分效果独立验证方法论——适用于 SupremeFormless 或其他 A 股评分系统的 IC/分桶/Monte Carlo 验证。覆盖 Pearson/Spearman 相关性、分桶胜率、远期收益率计算（含 pct_chg NULL 时的 close 回退计算），以及评分数据质量陷阱排查（日期格式不匹配、字段缺失）。
triggers:
  - "评分验证"
  - "评分效果检验"
  - "IC 验证"
  - "信息系数检验"
  - "stock_score 验证"
  - "评分数据质量"
  - "score validation"
  - "stock score validity"
---

# 评分效果独立验证

本 skill 封装了评分效果 ad-hoc 验证的完整方法论和可复用脚本。适用于以下场景：
- 需要独立验证 stock_score 与后市收益率的关联性（不依赖 feedback_loop 的全链路）
- 评分数据质量排查（字段缺失、日期格式不匹配、样本分布偏斜）
- 辅助评判评分的有效性和区分度

## 方法论

### 输入
- `stock_score` 表：total/tech/fund/data 四维评分，trade_date + ts_code 唯一标识
- `stock_daily` 表：日K线数据（close/open/high/low/vol/amount）

### 核心指标

1. **Pearson 相关系数** — 评分与后市收益率的线性相关性
2. **Spearman 秩相关系数** — 评分与后市收益率的单调性（对异常值更稳健，**核心指标**）
3. **分桶胜率** — 按 score 分 E(≥90)/A(80-89)/B(70-79)/C(60-69)/D(<60) 五档，每档后市上涨比例
4. **分桶均值收益** — 每档后市平均收益率

### 远期收益率计算（当 pct_chg = NULL 时）

stock_daily 的 pct_chg 字段可能全为 NULL，此时需从 close 价格自行计算：
```
forward_return_n = (close[t+n] / close[t] - 1) * 100
```
其中 t 为评分日期，n 为向前第 n 个交易日（跳过非交易日，使用 `fwd_map` 从 sorted_dates 中映射）。

### 窗口选择
- 评分日期必须至少有 4 个后续交易日才能计算 1d/2d/4d 三种远期收益率
- 取最近 20 个满足条件的评分日（最大化样本量）

## 已知陷阱

### 1. stock_daily.pct_chg 全为 NULL
- 症状：`stock_daily` 表中 `pct_chg` 和 `pre_close` 字段在所有日期均为 NULL
- 影响：无法直接使用 `pct_chg` 计算后市涨跌幅
- 解决：从 close 价格计算远期收益率（方法见上）
- 建议：排查数据采集 pipeline，回填 pct_chg 和 pre_close 字段

### 2. stock_score vs stock_daily 日期格式不匹配
- `stock_score.trade_date` 是 `date` 类型（SQL 内部格式 `YYYY-MM-DD`）
- `stock_daily.trade_date` 是 `string` 类型（格式 `YYYYMMDD`）
- **注意：stock_daily 中还有少量 `date` 类型行（同一天混合存在 text 和 date 格式的 trade_date）**
- 联表时必须做格式转换：
  ```sql
  -- 最安全写法：stock_daily.trade_date::date
  SELECT * FROM stock_daily sd
  JOIN stock_score ss ON sd.ts_code = ss.ts_code
    AND sd.trade_date::date = ss.trade_date
  
  -- 或反向
  SELECT * FROM stock_score ss
  JOIN stock_daily sd ON sd.ts_code = ss.ts_code
    AND sd.trade_date = to_char(ss.trade_date, 'YYYYMMDD')
  ```
- **psycopg3 陷阱**：`WHERE trade_date::date > date_col` 会因 text vs date 不兼容报错 `operator does not exist: text > date`。必须显式 `trade_date::date`。

### 2b. psycopg3 SQL 语法差异
- **`IN %s` 不工作** → 必须用 `ANY(%s)` 传入数组参数
- **`round(double precision, integer)` 不存在** → 该 PostgreSQL 实例无此函数签名，用 Python 端格式化替代
- 示例：
  ```python
  # ❌ 错误
  cur.execute("SELECT * FROM t WHERE id IN %s", ([1,2,3],))
  # ✅ 正确
  cur.execute("SELECT * FROM t WHERE id = ANY(%s)", ([1,2,3],))
  ```

### 2c. 当天评分无远期收益
- 症状：取最新评分日（如 2026-07-08），但当天就是最新交易日，无 forward return
- 所有 LATERAL JOIN 返回 NULL → 0 matched rows
- **解决：回退到前一评分日**，最多尝试 20 个候选日，取第一个有 forward returns 的
- 关键代码模式：
  ```python
  candidate_dates = [r[0] for r in cur.fetchall()]  # DESC 顺序
  for candidate in candidate_dates:
      rows = run_forward_query(candidate, trading_dates)
      if len(rows) > 0:
          score_date = candidate
          break
  ```

### 3. 评分分布严重偏斜
- 如果大部分样本集中在 D档(<60)，A/E 档样本为 0
- 此时分桶胜率仅有 D 档有意义，无法验证高分档的区分度
- 可能原因：评分标准过严、近期市场环境整体压低评分

### 4. 负相关的可能解释
- 如果相关系数为负（评分越高后市越差），需要排查：
  a. 评分是否为反向指标（某些因子本身有负选股能力）
  b. 近期市场风格与评分偏好方向相反
  c. 评分在回测期有效但在实盘期失效

## 推荐解读标准

| |Spearman| | 含义 |
|---|---|---|
| ≥ 0.10 | 强预测力 |
| ≥ 0.05 | 中等预测力 |
| ≥ 0.03 | 弱预测力 |
| < 0.03 | 接近噪声 |
| 负值 | 反向预测（需要排查原因） |

## 相关脚本

- `scripts/score_validation_adhoc.py` — 独立运行脚本，输出 Markdown 报告到 /tmp/cron_logs/

  ```bash
  source .../SupremeFormless/venv/bin/activate
  python3 scripts/score_validation_adhoc.py
  ```

- `SupremeFormless/scoring/backtest_feedback.py` — 完整的 feedback_loop 验证（含 verified_score 计算）
- `SupremeFormless/backtest/feedback_loop.py` — run_full_feedback() 统一入口
