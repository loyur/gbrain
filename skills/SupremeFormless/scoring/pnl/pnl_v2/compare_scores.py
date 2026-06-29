"""
新旧评分对比验证工具

用于 Task 9 并行验证期：对比旧评分（calc_pnl_score）和新评分（new_calc_pnl_score）
对三个持仓股和其他候选股的评分差异。

用法:
  python compare_scores.py [--ts-codes 300723.SZ,688556.SH,600030.SH]
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from typing import Any

WORKSPACE = Path.home() / ".hermes"
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

import psycopg
from psycopg.rows import dict_row
from skills.SupremeFormless.core.settings import get_db_url

# Old scoring
from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score as old_calc_pnl_score
from skills.SupremeFormless.scoring.pnl.pnl_score import get_conn as old_get_conn

# New scoring
from skills.SupremeFormless.scoring.pnl.pnl_v2 import new_calc_pnl_score


def compare_scores(
    ts_codes: list[str],
    trade_date: str | None = None,
) -> None:
    """对比新旧评分系统对指定股票的评分结果。"""
    if trade_date is None:
        trade_date = date.today().strftime("%Y%m%d")

    print(f"\n{'='*70}")
    print(f"PnL 评分对比 — {trade_date}")
    print(f"{'='*70}")
    print(f"{'股票':<15} {'旧评分':>8} {'旧等级':<12} {'新评分':>8} {'新等级':<12} {'旧可操作':<8} {'新可操作':<8}")
    print(f"{'-'*15} {'-'*8} {'-'*12} {'-'*8} {'-'*12} {'-'*8} {'-'*8}")

    old_conn = old_get_conn()
    try:
        for ts_code in ts_codes:
            try:
                old_score, old_level, old_detail = old_calc_pnl_score(ts_code, trade_date=trade_date, conn=old_conn)
            except Exception as exc:
                old_score, old_level = None, str(exc)

            try:
                new_score, new_level, new_detail = new_calc_pnl_score(ts_code, trade_date=trade_date)
            except Exception as exc:
                new_score, new_level = None, str(exc)

            # 旧评分可操作性
            old_operable = old_detail.get("operable", False) if isinstance(old_detail, dict) else "N/A"

            # 新评分可操作性：盈利型或震荡偏盈可操作
            new_operable = new_level in ("盈利型", "震荡偏盈") if new_level else False

            old_score_str = f"{old_score:.1f}" if old_score is not None else "N/A"
            new_score_str = f"{new_score:.1f}" if new_score is not None else "N/A"

            print(f"{ts_code:<15} {old_score_str:>8} {str(old_level or 'N/A'):<12} {new_score_str:>8} {str(new_level or 'N/A'):<12} {str(old_operable):<8} {str(new_operable):<8}")
    finally:
        old_put_conn(old_conn)


def old_put_conn(conn):
    """Return old connection to pool."""
    try:
        from skills.SupremeFormless.scoring.pnl.pnl_score import put_conn
        put_conn(conn)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--ts-codes", type=str, default="300723.SZ,688556.SH,600030.SH")
    parser.add_argument("--trade-date", type=str, default=None)
    args = parser.parse_args()

    ts_codes = [c.strip() for c in args.ts_codes.split(",")]
    compare_scores(ts_codes, args.trade_date)
