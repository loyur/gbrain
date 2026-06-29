"""
Backtest: 回测验证新评分的预测能力

对每条 stock_position_cycles 记录，用该周期的 open_date 作为评分时间点，
用 new_calc_pnl_score 打分，与实际的 pnl_pct 计算 Rank IC（Spearman 相关系数）。

验收标准：
  - Rank IC > 0.2
  - 高分段 (>70) 的胜率 ≥ 65%
  - 低分段 (<30) 的胜率 ≤ 35%
"""

from __future__ import annotations

import sys
from datetime import date
from typing import Any

sys.path.insert(0, "/Users/loyuruan/.hermes")

import psycopg
from psycopg.rows import dict_row
from scipy.stats import spearmanr
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.pnl.pnl_v2.scorer import compute_final_score


def run_backtest() -> dict[str, Any]:
    conn = psycopg.connect(get_db_url(), row_factory=dict_row)
    cur = conn.cursor()

    # Fetch all closed cycles with pnl_pct
    cur.execute(
        """
        SELECT ts_code, open_date, close_date, pnl_pct, pnl_category
        FROM public.stock_position_cycles
        WHERE pnl_pct IS NOT NULL
          AND open_date IS NOT NULL
        ORDER BY open_date ASC
        """
    )
    cycles = cur.fetchall()
    print(f"Total cycles: {len(cycles)}")

    results: list[dict[str, Any]] = []
    skipped = 0

    for i, cycle in enumerate(cycles):
        ts_code = cycle["ts_code"]
        open_date = str(cycle["open_date"]).replace("-", "")
        actual_pnl = float(cycle["pnl_pct"])

        # Score using the V2 algorithm at the open_date (before the trade)
        try:
            score_result = compute_final_score(
                ts_code=ts_code,
                trade_date=open_date,
                conn=conn,
            )
        except Exception:
            skipped += 1
            continue

        pred_score = score_result.get("score")
        if pred_score is None:
            skipped += 1
            continue

        results.append({
            "ts_code": ts_code,
            "open_date": open_date,
            "actual_pnl": actual_pnl,
            "pred_score": pred_score,
            "level": score_result.get("level"),
        })

        if (i + 1) % 200 == 0:
            print(f"  Processed {i+1}/{len(cycles)}, skipped={skipped}")

    conn.close()

    if len(results) < 10:
        return {"error": f"Too few results: {len(results)}", "total": len(cycles), "skipped": skipped}

    # Compute Rank IC
    pred_scores = [r["pred_score"] for r in results]
    actual_pnls = [r["actual_pnl"] for r in results]
    rank_ic, p_value = spearmanr(pred_scores, actual_pnls)

    # Bucket analysis (5 buckets)
    sorted_results = sorted(results, key=lambda r: r["pred_score"])
    n = len(sorted_results)
    bucket_size = max(1, n // 5)
    buckets = []
    for b in range(5):
        start = b * bucket_size
        end = start + bucket_size if b < 4 else n
        bucket = sorted_results[start:end]
        win_rate = sum(1 for r in bucket if r["actual_pnl"] > 0) / len(bucket)
        avg_pnl = sum(r["actual_pnl"] for r in bucket) / len(bucket)
        avg_score = sum(r["pred_score"] for r in bucket) / len(bucket)
        buckets.append({
            "bucket": b + 1,
            "count": len(bucket),
            "score_range": f"{bucket[0]['pred_score']:.1f}-{bucket[-1]['pred_score']:.1f}",
            "avg_score": round(avg_score, 2),
            "win_rate": round(win_rate, 4),
            "avg_pnl": round(avg_pnl, 4),
        })

    # High-score win rate (>70)
    high_score = [r for r in results if r["pred_score"] >= 70]
    high_win_rate = sum(1 for r in high_score if r["actual_pnl"] > 0) / len(high_score) if high_score else 0
    # Low-score win rate (<30)
    low_score = [r for r in results if r["pred_score"] < 30]
    low_win_rate = sum(1 for r in low_score if r["actual_pnl"] > 0) / len(low_score) if low_score else 0

    return {
        "total_cycles": len(cycles),
        "valid_samples": len(results),
        "skipped": skipped,
        "rank_ic": round(rank_ic, 4),
        "p_value": round(p_value, 6),
        "high_score_win_rate": round(high_win_rate, 4),
        "low_score_win_rate": round(low_win_rate, 4),
        "high_score_count": len(high_score),
        "low_score_count": len(low_score),
        "buckets": buckets,
    }


if __name__ == "__main__":
    result = run_backtest()
    print()
    print("=" * 60)
    print("BACKTEST RESULTS")
    print("=" * 60)
    print(f"Total cycles:        {result.get('total_cycles', 'N/A')}")
    print(f"Valid samples:       {result.get('valid_samples', 'N/A')}")
    print(f"Skipped:             {result.get('skipped', 'N/A')}")
    print(f"Rank IC:             {result.get('rank_ic', 'N/A')}")
    print(f"P-value:             {result.get('p_value', 'N/A')}")
    print(f"High-score (>70) WR: {result.get('high_score_win_rate', 'N/A')} ({result.get('high_score_count', 0)} samples)")
    print(f"Low-score (<30) WR:  {result.get('low_score_win_rate', 'N/A')} ({result.get('low_score_count', 0)} samples)")
    print()
    print("--- Buckets ---")
    for b in result.get("buckets", []):
        print(f"  Bucket {b['bucket']}: score={b['score_range']}, count={b['count']}, WR={b['win_rate']:.2%}, avg_pnl={b['avg_pnl']:+.2%}")
    print()

    # Acceptance check
    rank_ic = result.get("rank_ic", 0)
    high_wr = result.get("high_score_win_rate", 0)
    low_wr = result.get("low_score_win_rate", 0)
    print("--- Acceptance Criteria ---")
    print(f"  Rank IC > 0.2:          {'✅ PASS' if rank_ic > 0.2 else '❌ FAIL'} ({rank_ic})")
    print(f"  High-score WR >= 65%:   {'✅ PASS' if high_wr >= 0.65 else '❌ FAIL'} ({high_wr:.1%})")
    print(f"  Low-score WR <= 35%:    {'✅ PASS' if low_wr <= 0.35 else '❌ FAIL'} ({low_wr:.1%})")
