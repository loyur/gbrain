#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
calibration_feedback.py — PnL 评分校准反馈闭环

每日定时任务：
1. 读取 stock_pnl_score_calibration 表中 actual_pnl_pct IS NULL 的记录
2. 对每条记录，优先从 stock_position_cycles 找已闭仓的实际盈亏
3. 未闭仓的从 stock_daily 计算前向 5 日/20 日收益率
4. 更新校准表
5. 输出校准报告
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Optional

import psycopg2

from skills.SupremeFormless.scoring.pnl.pnl_factor import get_conn, put_conn


# ---------------------------------------------------------------------------
# 第一步：读取 pending 记录
# ---------------------------------------------------------------------------

def _fetch_pending_records(conn: psycopg2.extensions.connection) -> list[dict[str, Any]]:
    """读取校准表中 actual_pnl_pct IS NULL 的记录，按 ts_code, trade_date 升序。"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, ts_code, trade_date, predicted_score, predicted_level, predicted_prototype
            FROM public.stock_pnl_score_calibration
            WHERE actual_pnl_pct IS NULL
            ORDER BY ts_code, trade_date
        """)
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# 第二步：查找已闭仓的实际盈亏
# ---------------------------------------------------------------------------

def _fill_from_closed_cycles(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
) -> Optional[dict[str, Any]]:
    """检查 stock_position_cycles 中有无此股 trade_date 之后闭仓的周期。

    返回 (close_date, pnl_pct, hold_days, pnl_category) 或 None。
    """
    with conn.cursor() as cur:
        cur.execute("""
            SELECT close_date, pnl_pct, hold_days, pnl_category
            FROM public.stock_position_cycles
            WHERE ts_code = %s AND open_date >= %s
            ORDER BY open_date ASC
            LIMIT 1
        """, (ts_code, trade_date))
        row = cur.fetchone()
    if row and row[1] is not None:
        return {
            "close_date": str(row[0]),
            "actual_pnl_pct": float(row[1]),
            "hold_days": int(row[2]) if row[2] is not None else None,
            "actual_category": str(row[3]) if row[3] is not None else None,
        }
    return None


# ---------------------------------------------------------------------------
# 第三步：前向收益率 fallback
# ---------------------------------------------------------------------------

def _compute_forward_return(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
    days: int = 5,
) -> Optional[float]:
    """计算 trade_date 之后 days 个交易日的收益率。

    取 days+1 条收盘价，return = (close_days - close_0) / close_0。
    """
    with conn.cursor() as cur:
        # trade_date 在 stock_daily 中是 date 类型，用 > 比较
        cur.execute("""
            SELECT close
            FROM public.stock_daily
            WHERE ts_code = %s AND trade_date > %s
            ORDER BY trade_date ASC
            LIMIT %s
        """, (ts_code, trade_date, days + 1))
        closes = [float(r[0]) for r in cur.fetchall() if r[0] is not None]
    if len(closes) < 2:
        return None
    close_0 = closes[0]
    close_n = closes[-1]
    if close_0 == 0:
        return None
    return round((close_n - close_0) / close_0 * 100, 4)


def _map_return_to_category(pnl_pct: float) -> str:
    """根据盈亏 pct 映射到分类：profit (>10), swing (-10~10), loss (<-10)。"""
    if pnl_pct > 10:
        return "profit"
    elif pnl_pct < -10:
        return "loss"
    else:
        return "swing"


# ---------------------------------------------------------------------------
# 第四步：更新校准表
# ---------------------------------------------------------------------------

def _update_calibration_record(
    conn: psycopg2.extensions.connection,
    record_id: int,
    actual_pnl_pct: float,
    actual_category: str,
    close_date: Optional[str] = None,
    hold_days: Optional[int] = None,
) -> None:
    """写回 actual_pnl_pct, actual_category, close_date, hold_days。"""
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE public.stock_pnl_score_calibration
            SET actual_pnl_pct = %s,
                actual_category = %s,
                close_date = %s,
                hold_days = %s
            WHERE id = %s
        """, (actual_pnl_pct, actual_category, close_date, hold_days, record_id))


# ---------------------------------------------------------------------------
# 第五步：校准报告
# ---------------------------------------------------------------------------

def _query_calibration_report(conn: psycopg2.extensions.connection) -> list[dict[str, Any]]:
    """查询校准表统计报表。"""
    from skills.SupremeFormless.scoring.pnl.pnl_score import query_calibration_report
    return query_calibration_report(conn)


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def run_calibration_feedback(conn: psycopg2.extensions.connection, dry_run: bool = False) -> dict[str, Any]:
    """主入口：回填校准表的 actual_pnl_pct。

    返回统计字典。
    """
    pending = _fetch_pending_records(conn)
    if not pending:
        return {
            "total_pending": 0,
            "filled_from_cycle": 0,
            "filled_forward_5d": 0,
            "filled_forward_20d": 0,
            "unfilled": 0,
            "records": [],
        }

    filled_from_cycle = 0
    filled_forward_5d = 0
    filled_forward_20d = 0
    unfilled = 0
    results: list[dict[str, Any]] = []

    for rec in pending:
        record_id = rec["id"]
        ts_code = rec["ts_code"]
        trade_date = rec["trade_date"].replace("-", "")[:8]

        result = {
            "id": record_id,
            "ts_code": ts_code,
            "trade_date": trade_date,
            "predicted_score": rec["predicted_score"],
            "predicted_level": rec["predicted_level"],
            "predicted_prototype": rec["predicted_prototype"],
            "actual_pnl_pct": None,
            "actual_category": None,
            "close_date": None,
            "hold_days": None,
            "source": None,
        }

        # 2.1 优先从闭仓周期找
        cycle_data = _fill_from_closed_cycles(conn, ts_code, trade_date)
        if cycle_data:
            result["actual_pnl_pct"] = cycle_data["actual_pnl_pct"]
            result["actual_category"] = cycle_data["actual_category"] or _map_return_to_category(cycle_data["actual_pnl_pct"])
            result["close_date"] = cycle_data["close_date"]
            result["hold_days"] = cycle_data["hold_days"]
            result["source"] = "closed_cycle"
            filled_from_cycle += 1
        else:
            # 2.2 前向 5 日收益率 fallback
            fwd_5d = _compute_forward_return(conn, ts_code, trade_date, days=5)
            if fwd_5d is not None:
                result["actual_pnl_pct"] = fwd_5d
                result["actual_category"] = _map_return_to_category(fwd_5d)
                result["source"] = "forward_5d"
                filled_forward_5d += 1
            else:
                # 2.3 前向 20 日收益率二次 fallback
                fwd_20d = _compute_forward_return(conn, ts_code, trade_date, days=20)
                if fwd_20d is not None:
                    result["actual_pnl_pct"] = fwd_20d
                    result["actual_category"] = _map_return_to_category(fwd_20d)
                    result["source"] = "forward_20d"
                    filled_forward_20d += 1
                else:
                    unfilled += 1
                    result["source"] = "unfilled"

        # 写入数据库（非 dry-run 且非 unfilled）
        if not dry_run and result["source"] not in ("unfilled", None):
            _update_calibration_record(
                conn,
                record_id,
                result["actual_pnl_pct"],
                result["actual_category"],
                result.get("close_date"),
                result.get("hold_days"),
            )

        results.append(result)

    # 只在非 dry-run 时提交
    if not dry_run:
        conn.commit()

    return {
        "total_pending": len(pending),
        "filled_from_cycle": filled_from_cycle,
        "filled_forward_5d": filled_forward_5d,
        "filled_forward_20d": filled_forward_20d,
        "unfilled": unfilled,
        "records": results,
    }


def _print_report(stats: dict[str, Any], report: list[dict[str, Any]]) -> None:
    """打印校准反馈报告。"""
    print("=" * 60)
    print(f"PnL 校准反馈闭环报告")
    print("=" * 60)
    print(f"待处理记录:     {stats['total_pending']}")
    print(f"已闭仓匹配:     {stats['filled_from_cycle']}")
    print(f"前向 5 日回填:  {stats['filled_forward_5d']}")
    print(f"前向 20 日回填: {stats['filled_forward_20d']}")
    print(f"未匹配:         {stats['unfilled']}")
    print()

    if report:
        print("--- 全局统计 ---")
        for row in report:
            print(f"  总样本: {row['total_samples']}, "
                  f"已匹配: {row['matched_samples']}, "
                  f"均绝对偏差: {row['avg_abs_deviation']}, "
                  f"分类准确率: {row['category_accuracy']}")

    if stats.get("records"):
        print()
        print("--- 明细 (前 20 条) ---")
        for r in stats["records"][:20]:
            print(f"  {r['ts_code']} @ {r['trade_date']} | "
                  f"pred={r['predicted_score']}/{r['predicted_prototype']} | "
                  f"actual={r['actual_pnl_pct']}/{r['actual_category']} | "
                  f"src={r['source']}")


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="PnL 评分校准反馈闭环 — 回填 actual_pnl_pct"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只显示待回填记录，不写入数据库",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="只显示校准报表，不执行回填",
    )
    args = parser.parse_args()

    conn = get_conn()
    try:
        if args.report_only:
            report = _query_calibration_report(conn)
            print("校准统计报表（仅查询）：")
            for row in report:
                print(f"  总样本: {row['total_samples']}, "
                      f"已匹配: {row['matched_samples']}, "
                      f"均绝对偏差: {row['avg_abs_deviation']}, "
                      f"分类准确率: {row['category_accuracy']}")
            return

        mode = "dry-run" if args.dry_run else "normal"
        print(f"[calibration_feedback] 模式={mode}")
        stats = run_calibration_feedback(conn, dry_run=args.dry_run)
        report = _query_calibration_report(conn)
        _print_report(stats, report)
    finally:
        put_conn(conn)


if __name__ == "__main__":
    main()
