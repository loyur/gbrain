#!/usr/bin/env python3
"""
独立评分效果验证脚本 —— 不依赖 feedback_loop 即可运行
从 stock_score + stock_daily 直接计算远期收益率、相关系数和分桶胜率

用法：
    source .../SupremeFormless/venv/bin/activate
    python3 scripts/score_validation_adhoc.py

输出：
    /tmp/cron_logs/score_validation_<YYYYMMDD>.md

已知陷阱（参见 references/data-quality-pitfalls.md）：
  - stock_daily.pct_chg 全为 NULL → 从 close 自行计算
  - stock_score.trade_date 是 date 类型，stock_daily.trade_date 是 string 类型
"""
import os
from datetime import date, datetime
from decimal import Decimal

import numpy as np
import psycopg
from scipy import stats

DB_CONN = "postgresql://postgres@127.0.0.1:5432/supremeformless"
TODAY = date.today()
TODAY_STR = TODAY.strftime("%Y%m%d")
REPORT_PATH = f"/tmp/cron_logs/score_validation_{TODAY_STR}.md"


def to_float(v):
    if v is None:
        return np.nan
    if isinstance(v, Decimal):
        return float(v)
    return float(v)


def main():
    conn = psycopg.connect(DB_CONN)
    cur = conn.cursor()

    # ---- Step 1: Get sorted trading dates ----
    cur.execute("""
        SELECT DISTINCT trade_date FROM stock_daily
        WHERE trade_date >= '20260601'
        ORDER BY trade_date ASC
    """)
    sorted_dates = [str(r[0]) for r in cur.fetchall()]

    if len(sorted_dates) < 10:
        raise RuntimeError(f"Too few trading dates ({len(sorted_dates)}) — data empty?")

    # Map each date to its 1st/2nd/4th forward-trading day
    fwd_map = {}
    for i, d in enumerate(sorted_dates):
        fwd_map[d] = {
            1: sorted_dates[i + 1] if i + 1 < len(sorted_dates) else None,
            2: sorted_dates[i + 2] if i + 2 < len(sorted_dates) else None,
            4: sorted_dates[i + 4] if i + 4 < len(sorted_dates) else None,
        }

    # ---- Step 2: Build close-price lookup ----
    needed = set(sorted_dates)
    for d in sorted_dates:
        for n in [1, 2, 4]:
            if fwd_map[d][n]:
                needed.add(fwd_map[d][n])

    cur.execute("""
        SELECT ts_code, trade_date, close
        FROM stock_daily
        WHERE trade_date = ANY(%s)
          AND close IS NOT NULL AND close > 0
    """, (sorted(needed),))
    close_lookup = {(r[0], r[1]): to_float(r[2]) for r in cur.fetchall()}

    # ---- Step 3: Get scores & pair with forward returns ----
    eval_dates = [d for d in sorted_dates if fwd_map[d][4] is not None][-20:]
    if not eval_dates:
        raise RuntimeError("No evaluation dates with forward horizon")

    # stock_score.trade_date 是 date 类型，stock_daily.trade_date 是 string 类型
    # 这里直接传 date 对象，走原生类型比较（命中索引），无需 to_char 绕路
    eval_date_objs = [date(int(d[:4]), int(d[4:6]), int(d[6:])) for d in eval_dates]
    cur.execute("""
        SELECT ts_code, trade_date,
               total_score, tech_score, fund_score, data_score
        FROM stock_score
        WHERE trade_date = ANY(%s)
          AND total_score IS NOT NULL
    """, (eval_date_objs,))
    score_rows = cur.fetchall()

    records = []
    for ts_code, td, total, tech, fund, data in score_rows:
        td_str = td.strftime("%Y%m%d") if hasattr(td, 'strftime') else str(td)
        fwd = fwd_map.get(td_str, {})
        base_close = close_lookup.get((ts_code, td_str))
        if base_close is None or base_close <= 0:
            continue
        fwd_returns = {}
        valid = True
        for n in [1, 2, 4]:
            fwd_date = fwd.get(n)
            if not fwd_date:
                valid = False
                break
            fc = close_lookup.get((ts_code, fwd_date))
            if fc is None or fc <= 0:
                valid = False
                break
            fwd_returns[n] = (fc / base_close - 1.0) * 100.0
        if not valid:
            continue
        records.append({
            'ts_code': ts_code,
            'score_date': td_str,
            'total': to_float(total),
            'tech': to_float(tech),
            'fund': to_float(fund),
            'data': to_float(data),
            'fwd_1d': fwd_returns[1],
            'fwd_2d': fwd_returns[2],
            'fwd_4d': fwd_returns[4],
        })

    conn.close()

    if len(records) < 30:
        raise RuntimeError(f"Insufficient samples: {len(records)} (< 30)")

    # ---- Step 4: Correlation ----
    total_arr = np.array([r['total'] for r in records])
    tech_arr = np.array([r['tech'] for r in records])
    fund_arr = np.array([r['fund'] for r in records])
    data_arr = np.array([r['data'] for r in records])
    fwd1 = np.array([r['fwd_1d'] for r in records])
    fwd2 = np.array([r['fwd_2d'] for r in records])
    fwd4 = np.array([r['fwd_4d'] for r in records])

    corr = {}
    for name, arr in [('total', total_arr), ('tech', tech_arr),
                       ('fund', fund_arr), ('data', data_arr)]:
        for hname, harr in [('1d', fwd1), ('2d', fwd2), ('4d', fwd4)]:
            mask = np.isfinite(arr) & np.isfinite(harr)
            n = int(mask.sum())
            if n < 10:
                corr[f"{name}_{hname}"] = (float('nan'), float('nan'), n)
            else:
                pear_r, _ = stats.pearsonr(arr[mask], harr[mask])
                spear_r, _ = stats.spearmanr(arr[mask], harr[mask])
                corr[f"{name}_{hname}"] = (pear_r, spear_r, n)

    # ---- Step 5: Bucket win rates ----
    def bucket(v):
        return 'E' if v >= 90 else 'A' if v >= 80 else 'B' if v >= 70 else 'C' if v >= 60 else 'D'

    buckets = {'E': [], 'A': [], 'B': [], 'C': [], 'D': []}
    for r in records:
        buckets[bucket(r['total'])].append(r)

    bucket_stats = {}
    for b in ['E', 'A', 'B', 'C', 'D']:
        recs = buckets[b]
        n = len(recs)
        if n == 0:
            bucket_stats[b] = {'n': 0}
            continue
        bucket_stats[b] = {
            'n': n,
            'win_1d': float(np.mean([1 if x['fwd_1d'] > 0 else 0 for x in recs]) * 100),
            'win_2d': float(np.mean([1 if x['fwd_2d'] > 0 else 0 for x in recs]) * 100),
            'win_4d': float(np.mean([1 if x['fwd_4d'] > 0 else 0 for x in recs]) * 100),
            'avg_1d': float(np.mean([x['fwd_1d'] for x in recs])),
            'avg_2d': float(np.mean([x['fwd_2d'] for x in recs])),
            'avg_4d': float(np.mean([x['fwd_4d'] for x in recs])),
        }

    total_2d_spear = corr.get('total_2d', (float('nan'), float('nan'), 0))[1]
    total_2d_pear = corr.get('total_2d', (float('nan'), float('nan'), 0))[0]
    es = bucket_stats.get('E', {})
    ds = bucket_stats.get('D', {})
    as_ = bucket_stats.get('A', {})

    # ---- Step 6: Write report ----
    os.makedirs("/tmp/cron_logs", exist_ok=True)

    report = f"""# 评分效果验证报告
**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**验证日期**: {TODAY_STR}
**数据库**: supremeformless @ localhost:5432

---

## 摘要
| 指标 | 值 | 评价 |
|---|---|---|
| 有效配对样本数 | {len(records)} | {'✅ 充足' if len(records) >= 200 else '⚠️ 偏少'} |
| 评分窗口 | {eval_dates[0]} ~ {eval_dates[-1]} ({len(eval_dates)} 个交易日) | |
| total_score × 2日 Spearman | {total_2d_spear:+.4f} | |
| total_score × 2日 Pearson | {total_2d_pear:+.4f} | |
| E档(≥90) 2日胜率 | {es.get('win_2d', float('nan')):.1f}% (n={es.get('n', 0)}) | |
| A档(80-89) 2日胜率 | {as_.get('win_2d', float('nan')):.1f}% (n={as_.get('n', 0)}) | |
| D档(<60) 2日胜率 | {ds.get('win_2d', float('nan')):.1f}% (n={ds.get('n', 0)}) | |

> ⚠️ stock_daily.pct_chg 全为 NULL，所有远期收益率由 close 价格自行计算。
> 已知陷阱详情见 references/data-quality-pitfalls.md

## 1. 相关性分析（评分 vs 后市收益率）
| 维度 | 周期 | Pearson | Spearman | 样本数 |
|---|---|---|---|---|
"""
    for dim in ['total', 'tech', 'fund', 'data']:
        for h in ['1d', '2d', '4d']:
            p, s, n = corr.get(f'{dim}_{h}', (float('nan'), float('nan'), 0))
            report += f"| {dim}_{h} | {h} | {p:+.4f} | {s:+.4f} | {n} |\n"

    report += """

## 2. 分桶胜率
| 档位 | 区间 | 样本数 | 1日胜率 | 2日胜率 | 4日胜率 | 1日均值 | 2日均值 | 4日均值 |
|---|---|---|---|---|---|---|---|---|
"""
    for b, label, rng in [('E', 'E(卓越)', '≥90'), ('A', 'A(优秀)', '80-89'),
                           ('B', 'B(良好)', '70-79'), ('C', 'C(一般)', '60-69'),
                           ('D', 'D(差)', '<60')]:
        s = bucket_stats.get(b, {})
        n = s.get('n', 0)
        if n == 0:
            report += f"| {label} | {rng} | 0 | - | - | - | - | - | - |\n"
        else:
            report += f"| {label} | {rng} | {n} | {s['win_1d']:.1f}% | {s['win_2d']:.1f}% | {s['win_4d']:.1f}% | {s['avg_1d']:+.2f}% | {s['avg_2d']:+.2f}% | {s['avg_4d']:+.2f}% |\n"

    report += f"""

---

*报告由 score_validation_adhoc.py 自动生成 | {datetime.now().isoformat()}*
"""

    with open(REPORT_PATH, 'w', encoding='utf-8') as f:
        f.write(report)
    print(f"✅ 报告写入: {REPORT_PATH}")
    print(f"   样本数: {len(records)}, total×2d Spearman: {total_2d_spear:+.4f}")


if __name__ == '__main__':
    main()
