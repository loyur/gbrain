#!/usr/bin/env python3
"""
独立评分效果验证脚本 —— 不依赖 feedback_loop 即可运行
从 stock_score + stock_daily 直接计算远期收益率、相关系数和分桶胜率

用法：
    cd /Users/loyuruan
    python3 scripts/score_validation_adhoc.py

输出：
    /tmp/cron_logs/score_validation_<YYYYMMDD>.md
    静默成功（无 stdout），仅错误时输出错误摘要

已知陷阱（参见 references/data-quality-pitfalls.md）：
  - stock_daily.pct_chg 全为 NULL → 从 close 自行计算
  - stock_score.trade_date 是 date 类型，stock_daily.trade_date 是 string 类型
  - psycopg3 需要 ANY(%s) 而非 IN %s
  - 当天评分无远期收益 → 自动回退到前一评分日
  - round(double, int) 在该库不存在 → 避免 round，用 Python 端格式化

v2 (2026-07-08) — 基于实战 debug 会话重写：
  - DB URL 从 core.settings.get_db_url() 动态获取（非硬编码）
  - 候选评分日回退：最多尝试 20 个评分日，找到有远期收益的
  - LATERAL JOIN 计算远期收益，COALESCE pct_chg / close 计算
  - quintile 分析按维度独立渲染（某一 horizon 缺数据不影响其他）
  - hindsight 表状态检查
  - pct_chg 数据质量诊断
"""
import sys
import os
from datetime import datetime, date

# Import SupremeFormless settings for dynamic DB URL
sys.path.insert(0, '/Users/loyuruan/.hermes/skills/SupremeFormless')
from core.settings import get_db_url

import psycopg
import numpy as np
from scipy.stats import spearmanr

REPORT_PATH = f"/tmp/cron_logs/score_validation_{date.today().strftime('%Y%m%d')}.md"


def main():
    conn = psycopg.connect(get_db_url())
    conn.autocommit = True
    cur = conn.cursor()

    # Step 1: Latest 10 trading dates
    cur.execute("""
        SELECT DISTINCT trade_date::date FROM public.stock_daily
        ORDER BY trade_date::date DESC LIMIT 10
    """)
    trading_dates = [r[0] for r in cur.fetchall()]

    # Step 2: Find latest score date with forward returns
    # Try up to 20 candidate dates (recent first)
    cur.execute("""
        SELECT DISTINCT trade_date FROM public.stock_score
        WHERE total_score IS NOT NULL
        ORDER BY trade_date DESC LIMIT 20
    """)
    candidate_dates = [r[0] for r in cur.fetchall()]

    score_date = None
    rows = []
    for candidate in candidate_dates:
        cur.execute("""
            WITH scores AS (
                SELECT ts_code, trade_date, total_score, tech_score, fund_score, data_score
                FROM public.stock_score
                WHERE trade_date = %s
                  AND total_score IS NOT NULL
            ),
            daily AS (
                SELECT ts_code, trade_date::date AS trade_date, close, pct_chg
                FROM public.stock_daily
                WHERE trade_date::date > %s
            ),
            forward AS (
                SELECT
                    s.ts_code,
                    s.trade_date AS score_date,
                    s.total_score, s.tech_score, s.fund_score, s.data_score,
                    COALESCE(
                        d1.pct_chg,
                        CASE WHEN s.close0 > 0 AND d1.close > 0
                             THEN (d1.close - s.close0) / s.close0 * 100 END
                    ) AS fwd_1d,
                    COALESCE(
                        d2.pct_chg,
                        CASE WHEN s.close0 > 0 AND d2.close > 0
                             THEN (d2.close - s.close0) / s.close0 * 100 END
                    ) AS fwd_2d,
                    COALESCE(
                        d4.pct_chg,
                        CASE WHEN s.close0 > 0 AND d4.close > 0
                             THEN (d4.close - s.close0) / s.close0 * 100 END
                    ) AS fwd_4d
                FROM (
                    SELECT s.*, dc.close AS close0
                    FROM scores s
                    JOIN public.stock_daily dc ON dc.ts_code = s.ts_code
                        AND dc.trade_date::date = s.trade_date
                ) s
                LEFT JOIN LATERAL (
                    SELECT ts_code, close, pct_chg FROM daily
                    WHERE ts_code = s.ts_code
                    ORDER BY trade_date ASC LIMIT 1 OFFSET 0
                ) d1 ON true
                LEFT JOIN LATERAL (
                    SELECT ts_code, close, pct_chg FROM daily
                    WHERE ts_code = s.ts_code
                    ORDER BY trade_date ASC LIMIT 1 OFFSET 1
                ) d2 ON true
                LEFT JOIN LATERAL (
                    SELECT ts_code, close, pct_chg FROM daily
                    WHERE ts_code = s.ts_code
                    ORDER BY trade_date ASC LIMIT 1 OFFSET 3
                ) d4 ON true
            )
            SELECT ts_code, score_date, total_score, tech_score, fund_score, data_score,
                   fwd_1d, fwd_2d, fwd_4d
            FROM forward
            WHERE fwd_1d IS NOT NULL
        """, (candidate, candidate))
        test_rows = cur.fetchall()
        if len(test_rows) > 0:
            score_date = candidate
            rows = test_rows
            break

    if not score_date:
        print("ERROR: No score dates with forward returns found across 20 candidate dates")
        rows = []
        score_date = candidate_dates[0] if candidate_dates else 'N/A'

    # Step 3: Spearman correlation
    scores_data = {
        'total_score': [], 'tech_score': [], 'fund_score': [], 'data_score': [],
        'fwd_1d': [], 'fwd_2d': [], 'fwd_4d': [],
    }

    for row in rows:
        scores_data['total_score'].append(row[2])
        scores_data['tech_score'].append(row[3])
        scores_data['fund_score'].append(row[4])
        scores_data['data_score'].append(row[5])
        scores_data['fwd_1d'].append(row[6])
        scores_data['fwd_2d'].append(row[7])
        scores_data['fwd_4d'].append(row[8])

    score_dims = ['total_score', 'tech_score', 'fund_score', 'data_score']
    forward_dims = ['fwd_1d', 'fwd_2d', 'fwd_4d']

    correlations = {}
    for sd in score_dims:
        for fd in forward_dims:
            s_arr = np.array(scores_data[sd], dtype=float)
            f_arr = np.array(scores_data[fd], dtype=float)
            mask = ~(np.isnan(s_arr) | np.isnan(f_arr))
            if mask.sum() < 10:
                corr, pval = float('nan'), float('nan')
            else:
                corr, pval = spearmanr(s_arr[mask], f_arr[mask])
            correlations[(sd, fd)] = {
                'corr': round(corr, 6) if not np.isnan(corr) else 'N/A',
                'pval': round(pval, 6) if not np.isnan(pval) else 'N/A',
                'n': int(mask.sum())
            }

    # Step 4: Quintile analysis
    quintile_results = {}
    for sd in score_dims:
        quintile_results[sd] = {}
        for fd in forward_dims:
            s_arr = np.array(scores_data[sd], dtype=float)
            f_arr = np.array(scores_data[fd], dtype=float)
            mask = ~(np.isnan(s_arr) | np.isnan(f_arr))
            s_clean = s_arr[mask]
            f_clean = f_arr[mask]

            if len(s_clean) < 20:
                quintile_results[sd][fd] = 'INSUFFICIENT'
                continue

            quintiles = []
            for i, (lo, hi) in enumerate([(0, 20), (20, 40), (40, 60), (60, 80), (80, 100)]):
                p_lo = np.percentile(s_clean, lo)
                p_hi = np.percentile(s_clean, hi) if hi < 100 else np.inf
                if i == 0:
                    qmask = s_clean < p_hi
                elif i == 4:
                    qmask = s_clean >= p_lo
                else:
                    qmask = (s_clean >= p_lo) & (s_clean < p_hi)

                q_fwd = f_clean[qmask]
                if len(q_fwd) == 0:
                    quintiles.append({'count': 0, 'avg_ret': None, 'hit_rate': None})
                else:
                    avg_ret = round(float(np.mean(q_fwd)), 4)
                    hit_rate = round(float(np.mean(q_fwd > 0)), 4)
                    quintiles.append({'count': int(len(q_fwd)), 'avg_ret': avg_ret, 'hit_rate': hit_rate})

            quintile_results[sd][fd] = quintiles

    # Step 5: Hindsight table status
    hindsight_status = {}
    try:
        cur.execute("SELECT COUNT(*)::int, MAX(created_at) FROM hindsight.hindsight_validation")
        row = cur.fetchone()
        hindsight_status['total_count'] = row[0]
        hindsight_status['max_created_at'] = str(row[1]) if row[1] else 'N/A'
    except Exception as e:
        hindsight_status['total_count'] = f'ERROR: {e}'
        hindsight_status['max_created_at'] = 'N/A'

    try:
        cur.execute("""
            SELECT validation_type, COUNT(*)::int, MAX(created_at)
            FROM hindsight.hindsight_validation
            GROUP BY validation_type ORDER BY validation_type
        """)
        hindsight_status['by_type'] = [(r[0], r[1], str(r[2]) if r[2] else 'N/A') for r in cur.fetchall()]
    except Exception as e:
        hindsight_status['by_type'] = f'ERROR: {e}'

    try:
        cur.execute("""
            SELECT COUNT(*)::int FROM hindsight.hindsight_validation
            WHERE created_at >= %s
        """, (score_date,))
        hindsight_status['recent_count'] = cur.fetchone()[0]
    except Exception as e:
        hindsight_status['recent_count'] = f'ERROR: {e}'

    # pct_chg null rate diagnostic
    try:
        cur.execute("""
            SELECT trade_date, COUNT(*)::int, COUNT(pct_chg)::int,
                   COUNT(pre_close)::int
            FROM public.stock_daily
            WHERE trade_date::date >= %s
            GROUP BY trade_date ORDER BY trade_date::date DESC LIMIT 10
        """, (min(trading_dates),))
        hindsight_status['pct_chg_stats'] = [(r[0], r[1], r[2], r[3]) for r in cur.fetchall()]
    except Exception as e:
        hindsight_status['pct_chg_stats'] = f'ERROR: {e}'

    cur.close()
    conn.close()

    # Generate report
    report = f"""# SupremeFormless Score Validation Report

**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Score Snapshot Date:** {score_date}
**Trading Days Covered:** {', '.join(str(d) for d in trading_dates)}
**Stocks Analyzed:** {len(rows)}
**Return Method:** Computed from consecutive close prices (pct_chg column is NULL for recent dates)

## 1. Score-Return IC (Spearman Rank Correlation)

"""

    report += "| Score Dimension | Fwd 1D (rho) | p-value | n | Fwd 2D (rho) | p-value | n | Fwd 4D (rho) | p-value | n |\n"
    report += "|---|---|---|---|---|---|---|---|---|---|\n"
    for sd in score_dims:
        cells = [f"**{sd}**"]
        for fd in forward_dims:
            v = correlations[(sd, fd)]
            cells.append(f"{v['corr']}")
            cells.append(f"{v['pval']}")
            cells.append(f"{v['n']}")
        report += "| " + " | ".join(cells) + " |\n"

    report += "\n> rho > 0.05 indicates positive predictive power. rho < -0.05 indicates inverse predictive power. p < 0.05 indicates statistical significance.\n"

    report += "\n## 2. Quintile Win Rate Analysis\n\n"
    report += "Quintiles: **Q1** (bottom 20% scores) to **Q5** (top 20% scores).\n"
    report += "Monotonic improvement from Q1 to Q5 suggests the score ranks stocks well.\n\n"

    for sd in score_dims:
        report += f"### {sd.replace('_', ' ').title()}\n\n"
        report += "| Quintile | Count | 1D Avg Ret% | 1D Hit Rate | 2D Avg Ret% | 2D Hit Rate | 4D Avg Ret% | 4D Hit Rate |\n"
        report += "|---|---|---|---|---|---|---|---|\n"
        q_labels = ['Q1 (bottom)', 'Q2', 'Q3', 'Q4', 'Q5 (top)']
        for qi in range(5):
            cells = [q_labels[qi]]

            for fd in forward_dims:
                qdata = quintile_results.get(sd, {}).get(fd)
                if isinstance(qdata, str) or not isinstance(qdata, list) or qi >= len(qdata):
                    cells.extend(['N/A', 'N/A'])
                else:
                    q = qdata[qi]
                    if q['avg_ret'] is None:
                        cells.extend(['0', 'N/A', 'N/A'])
                    else:
                        cells.append(str(q['count']))
                        cells.append(f"{q['avg_ret']:.2f}")
                        cells.append(f"{q['hit_rate']*100:.1f}%")

            report += "| " + " | ".join(cells) + " |\n"
        report += "\n"

    report += "## 3. Hindsight Table Status\n\n"

    if isinstance(hindsight_status.get('total_count'), int):
        report += f"- **Total Records:** {hindsight_status['total_count']}\n"
        report += f"- **Max created_at:** {hindsight_status['max_created_at']}\n"
        report += f"- **Records from score date onward:** {hindsight_status.get('recent_count', 'N/A')}\n\n"

        if isinstance(hindsight_status.get('by_type'), list):
            report += "### By validation_type\n\n"
            report += "| Type | Count | Last Created |\n|---|---|---|\n"
            for t, c, d in hindsight_status['by_type']:
                report += f"| {t} | {c} | {d} |\n"
            report += "\n"
    else:
        report += f"**Error accessing hindsight tables:** {hindsight_status.get('total_count', 'Unknown')}\n\n"

    if isinstance(hindsight_status.get('pct_chg_stats'), list):
        report += "### stock_daily Data Quality (pct_chg column)\n\n"
        report += "| trade_date | Total Rows | pct_chg Non-Null | pre_close Non-Null |\n|---|---|---|---|\n"
        for td, total, non_null, pre_close_nn in hindsight_status['pct_chg_stats']:
            report += f"| {td} | {total} | {non_null} | {pre_close_nn} |\n"
        report += "\n> Note: pct_chg is entirely NULL for recent dates. Returns computed from close prices instead.\n\n"

    report += "## 4. Summary and Anomalies\n\n"

    anomalies = []
    sig_corrs = [(sd, fd, v) for (sd, fd), v in correlations.items()
                 if isinstance(v['corr'], float) and abs(v['corr']) >= 0.05]

    if not sig_corrs:
        anomalies.append("- No significant correlations found (|rho| >= 0.05 for any score-return pair).")

    for sd, fd, v in sig_corrs:
        direction = "positive" if v['corr'] > 0 else "negative (contrarian)"
        sig = "statistically significant" if isinstance(v['pval'], float) and v['pval'] < 0.05 else "not significant at p<0.05"
        anomalies.append(f"- **{sd} -> {fd}**: rho={v['corr']} ({direction}, {sig})")

    if len(rows) < 50:
        anomalies.append(f"- WARNING: Small sample size ({len(rows)} stocks). Results may be unreliable.")

    if isinstance(hindsight_status.get('total_count'), int):
        if hindsight_status['total_count'] == 0:
            anomalies.append("- WARNING: Hindsight validation table is empty. No backtesting data available.")
        elif hindsight_status.get('recent_count', 0) == 0:
            anomalies.append("- WARNING: No recent hindsight records matching current score date.")

    if isinstance(hindsight_status.get('pct_chg_stats'), list) and hindsight_status['pct_chg_stats']:
        _, _, non_null, _ = hindsight_status['pct_chg_stats'][0]
        if non_null == 0:
            anomalies.append("- DATA QUALITY: pct_chg column is 100% NULL in recent stock_daily data. Data pipeline may not be computing this field. Returns derived from close prices instead.")

    for a in anomalies:
        report += a + "\n"

    report += "\n---\n*Report auto-generated by SupremeFormless scoring validation cron*\n"

    os.makedirs('/tmp/cron_logs', exist_ok=True)
    with open(REPORT_PATH, 'w') as f:
        f.write(report)

    print(f"REPORT_WRITTEN:{REPORT_PATH}")


if __name__ == '__main__':
    main()
