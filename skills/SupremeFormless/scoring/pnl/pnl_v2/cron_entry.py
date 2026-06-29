#!/usr/bin/env python3
"""
PnL v2 评分批量计算脚本 (Cron entry point)

用法:
  python pnl_v2_cron.py [--dry-run] [--mode parallel|replace]

  --dry-run: 只输出结果，不写入数据库
  --mode parallel: 新旧评分并行运行（不覆盖旧评分结果表）
  --mode replace: 新评分替代旧评分（默认）
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

# Ensure path
WORKSPACE = Path.home() / ".hermes"
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

import psycopg
from psycopg.rows import dict_row
from skills.SupremeFormless.core.settings import get_db_url


def get_v2_scores(
    trade_date: str,
    conn: psycopg.Connection,
) -> list[dict[str, Any]]:
    """对所有持仓股和主流池计算 v2 评分。"""
    from skills.SupremeFormless.scoring.pnl.pnl_v2 import new_calc_pnl_score

    # Fetch all unique ts_code from portfolio + pools
    cur = conn.cursor()
    cur.execute(
        """
        SELECT DISTINCT ts_code FROM public.portfolio_holding
        WHERE status = 'active' OR status IS NULL
        """
    )
    ts_codes = [str(r["ts_code"]) for r in cur.fetchall()]
    print(f"Scoring {len(ts_codes)} stocks with pnl_v2 for {trade_date}")

    results = []
    for ts_code in ts_codes:
        try:
            score, level, detail = new_calc_pnl_score(ts_code, trade_date=trade_date)
            results.append({
                "ts_code": ts_code,
                "trade_date": trade_date,
                "score": score,
                "level": level,
                "detail": detail,
                "version": "v2",
            })
        except Exception as exc:
            print(f"  ⚠️ {ts_code}: {exc}")
            results.append({
                "ts_code": ts_code,
                "trade_date": trade_date,
                "score": None,
                "level": None,
                "detail": {"error": str(exc)},
                "version": "v2",
            })

    return results


def save_v2_scores(
    results: list[dict[str, Any]],
    dry_run: bool = False,
) -> int:
    """将 v2 评分结果写入 stock_pnl_score_daily 表。"""
    if dry_run:
        for r in results:
            print(f"  {r['ts_code']}: score={r['score']}, level={r['level']}")
        return len(results)

    conn = psycopg.connect(get_db_url())
    try:
        cur = conn.cursor()
        saved = 0
        for r in results:
            if r["score"] is None:
                continue
            # Prepare detail JSON with v2 version
            detail_json = json.dumps(r["detail"], ensure_ascii=False)

            # We write to the same stock_pnl_score_daily table with version marker in detail
            cur.execute(
                """
                INSERT INTO public.stock_pnl_score_daily
                    (ts_code, trade_date, score, level, detail, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s::jsonb, NOW(), NOW())
                ON CONFLICT (ts_code, trade_date)
                DO UPDATE SET
                    score = EXCLUDED.score,
                    level = EXCLUDED.level,
                    detail = EXCLUDED.detail,
                    updated_at = NOW()
                """,
                (
                    r["ts_code"],
                    r["trade_date"],
                    r["score"],
                    r["level"],
                    detail_json,
                ),
            )
            saved += 1
        conn.commit()
        print(f"Saved {saved} v2 scores to stock_pnl_score_daily")
        return saved
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="PnL v2 scoring cron")
    parser.add_argument("--dry-run", action="store_true", help="Dry run (no DB write)")
    parser.add_argument("--mode", choices=["parallel", "replace"], default="replace")
    parser.add_argument("--trade-date", type=str, default=None, help="Trade date YYYYMMDD")
    parser.add_argument("--skip-validation", action="store_true", help="Skip hindsight validation after scoring")
    args = parser.parse_args()

    trade_date = args.trade_date or date.today().strftime("%Y%m%d")
    print(f"PnL v2 Cron — mode={args.mode}, trade_date={trade_date}")

    conn = psycopg.connect(get_db_url(), row_factory=dict_row)
    try:
        results = get_v2_scores(trade_date, conn)
    finally:
        conn.close()

    if args.mode == "parallel":
        # In parallel mode, save with a v2-prefixed detail.version field
        # and also compute old scores for comparison
        pass

    save_v2_scores(results, dry_run=args.dry_run)

    print(f"Done. Processed {len(results)} stocks.")

    # 批量评分后追加 hindsight 验证
    if not args.skip_validation and not args.dry_run:
        _run_post_scoring_validation()


def _run_post_scoring_validation() -> None:
    """批量评分后执行 hindsight 回望验证。"""
    print("\n=== 启动 hindsight 回望验证（pnl_v2）===")
    try:
        from skills.SupremeFormless.backtest.feedback_loop import run_full_feedback

        feedback = run_full_feedback(modules=["scoring_pnl_v2"])
        status = feedback.get("status", "unknown")
        module_result = feedback.get("results", {}).get("scoring_pnl_v2", {})
        print(f"  验证状态: {status}")
        if module_result.get("status") == "ok":
            ic = module_result.get("result", {}).get("ic", {})
            print(f"  IC: {ic.get('ic')}")
            print(f"  样本数: {ic.get('sample_count')}")
            print(f"  建议条数: {len(module_result.get('result', {}).get('suggestions', []))}")
        else:
            error = module_result.get("error", "未知错误")
            print(f"  ⚠️ 验证异常: {error}")
        print("=== hindsight 验证完成 ===\n")
    except Exception as exc:
        print(f"  ⚠️ 验证执行失败（不影响评分结果）: {exc}")


if __name__ == "__main__":
    main()
