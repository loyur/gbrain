# Verified Query Templates (2026-06-19 session)

All queries verified to run on SF PostgreSQL (`supremeformless` DB) via `core.settings.get_db_url()`.

## Quick smoke check

```python
from core.settings import get_db_url
import psycopg2
conn = psycopg2.connect(get_db_url())
cur = conn.cursor()

# Latest trade_date for each major daily table
for tbl in ['stock_daily', 'stock_index_daily', 'stock_daily_basic',
            'moneyflow_mkt_dc', 'market_direction_daily', 'limit_list_ths']:
    try:
        cur.execute(f'SELECT MAX(trade_date) FROM public.{tbl}')
        print(f'{tbl}: max_date = {cur.fetchone()[0]}')
    except Exception as e:
        print(f'{tbl}: ERR {e}')

conn.close()
```

Expected output (as of 2026-06-19 16:00 CST):
- stock_daily: 20260618 (today's not yet)
- stock_index_daily: 20260618
- stock_daily_basic: 20260618
- moneyflow_mkt_dc: 20260618
- market_direction_daily: 20260617 (lagging 1 day)
- limit_list_ths: 20260618

## Index snapshot (4 indices)

```python
cur.execute("""
SELECT ts_code, trade_date, close, pct_chg
FROM public.stock_index_daily
WHERE ts_code IN ('000001.SH','399001.SZ','399006.SZ','000688.SH')
  AND trade_date = %s
ORDER BY ts_code
""", (target_date,))
```

## 4-day index trend (for trend commentary)

```python
cur.execute("""
SELECT ts_code,
       MAX(CASE WHEN trade_date=%s THEN pct_chg END) AS d_latest,
       MAX(CASE WHEN trade_date=%s THEN pct_chg END) AS d_3,
       MAX(CASE WHEN trade_date=%s THEN pct_chg END) AS d_2,
       MAX(CASE WHEN trade_date=%s THEN pct_chg END) AS d_1
FROM public.stock_index_daily
WHERE ts_code IN ('000001.SH','399001.SZ','399006.SZ','000688.SH')
  AND trade_date IN (%s,%s,%s,%s)
GROUP BY ts_code
""", (latest, d_minus_1, d_minus_2, d_minus_3, latest, d_minus_1, d_minus_2, d_minus_3))
```

## Money flow (主力 + 4 类单)

```python
cur.execute("""
SELECT trade_date, close_sh, pct_change_sh, close_sz, pct_change_sz,
       net_amount, net_amount_rate,
       buy_elg_amount, buy_elg_amount_rate,
       buy_lg_amount, buy_lg_amount_rate,
       buy_md_amount, buy_md_amount_rate,
       buy_sm_amount, buy_sm_amount_rate
FROM public.moneyflow_mkt_dc
WHERE trade_date = %s
""", (target_date,))
row = cur.fetchone()
print(f'上证 {row[1]} ({row[2]}%) | 深证 {row[3]} ({row[4]}%)')
print(f'主力净流入: {float(row[5])/1e8:+.2f}亿 ({row[6]}%)')
print(f'特大单: {float(row[7])/1e8:+.2f}亿 ({row[8]}%)')
print(f'大单: {float(row[9])/1e8:+.2f}亿 ({row[10]}%)')
print(f'中单: {float(row[11])/1e8:+.2f}亿 ({row[12]}%)')
print(f'小单: {float(row[13])/1e8:+.2f}亿 ({row[14]}%)')
```

⚠️ moneyflow_mkt_dc fields are Decimal — divide by `float(...)` first.

## Direction prediction

```python
cur.execute("""
SELECT trade_date, direction, probability, composite_score, breadth_score
FROM public.market_direction_daily
ORDER BY trade_date DESC LIMIT 1
""")
```

`direction` enum: '看涨' / '看跌' / '震荡'

## 涨跌停 (limit_list_ths)

⚠️ Schema check first — limit_type may not be 'U'/'D'/'Z' as expected.

```python
# Probe schema
cur.execute("""
SELECT DISTINCT limit_type FROM public.limit_list_ths
WHERE trade_date = %s
""", (target_date,))

# Then count
cur.execute("""
SELECT limit_type, count(*)
FROM public.limit_list_ths
WHERE trade_date = %s
GROUP BY limit_type
""", (target_date,))

# Sample 涨停 (if limit_type='U' exists)
cur.execute("""
SELECT ts_code, name, pct_chg, trade_date
FROM public.limit_list_ths
WHERE trade_date = %s AND limit_type = 'U'
ORDER BY pct_chg DESC LIMIT 10
""", (target_date,))
```

## 涨跌家数 via self-join (推荐路径, 2026-06-23 验证)

当 `pct_chg` 为 NULL 时，用今日 close 与前日 close 做 self-join：

```python
cur.execute('''
    SELECT
        count(*) FILTER (WHERE t.close > y.close AND y.close > 0),
        count(*) FILTER (WHERE t.close < y.close AND y.close > 0),
        count(*) FILTER (WHERE t.close = y.close OR y.close = 0 OR y.close IS NULL),
        count(*)
    FROM public.stock_daily t
    LEFT JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s
    WHERE t.trade_date = %s
''', (yesterday_date, target_date))
up, down, flat, total = cur.fetchone()
```

涨停/跌停计数（基于 close 比值 ≥1.099 / ≤0.901）：

```python
cur.execute('''
    SELECT count(*) FROM public.stock_daily t
    JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s
    WHERE t.trade_date = %s AND y.close > 0 AND t.close/y.close >= 1.099
''', (yesterday_date, target_date))
limit_up = cur.fetchone()[0]

cur.execute('''
    SELECT count(*) FROM public.stock_daily t
    JOIN public.stock_daily y ON t.ts_code = y.ts_code AND y.trade_date = %s
    WHERE t.trade_date = %s AND y.close > 0 AND t.close/y.close <= 0.901
''', (yesterday_date, target_date))
limit_down = cur.fetchone()[0]
```

⚠️ 涨跌停阈值 1.099/0.901 是 10% 涨跌停板的近似值（不含 ST 个股 5% 板和创业板 20% 板）。

## Stock daily (USE WITH CAUTION)

stock_daily has close/open/high/low values but:
- `pre_close`, `change`, `pct_chg` are NULL for most rows → 用 self-join 替代（见上方模板）
- `close` values look wrong for some stocks (e.g. 300308.SZ = 1367.88, should be ~150-200)
- Only use for: amount aggregation (in 元, /1e8 for 亿), or for specific stock lookup where you trust the symbol

Avoid using stock_daily for:
- 涨跌家数 via pct_chg (NULL) → 用 self-join
- Generic 收盘价 mention (data quality suspect)

## Index amount unit

⚠️ **stock_index_daily.amount 单位是千元**（Tushare 源头），不是元也不是万元。
转换：`float(amount) * 1000 / 1e8` 得到亿元。
stock_daily.amount 是元（/1e8 得亿元）。两者不要混用。

## Conn close

```python
conn.close()
```