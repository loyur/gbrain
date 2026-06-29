"""
pnl_v2 — 基于实际交易盈亏的评分系统

主接口 new_calc_pnl_score() 与现有 calc_pnl_score() 接口兼容。

评分维度：
  - 维度 A (60%): 历史已闭仓盈亏统计（基于 stock_position_cycles）
  - 维度 B (30%): 当前持仓浮盈（基于 portfolio_holding + stock_daily）
  - 维度 C (10%): K 线形态修正（调用现有 pnl_score.generate）

最终分 ∈ [0, 100], 提供了 cold_start fallback 机制。
"""

from __future__ import annotations

from typing import Any, Optional


def new_calc_pnl_score(
    ts_code: str,
    trade_date: Optional[str] = None,
    conn: Any = None,
    kline_score_override: Optional[float] = None,
) -> tuple[Optional[float], Optional[str], dict[str, Any]]:
    """新评分主接口，与现有 calc_pnl_score 签名兼容。

    Args:
        ts_code: 股票代码（如 '300723.SZ'）
        trade_date: 可选交易日，格式 'YYYYMMDD'。None 则用当前日期。
        conn: 可选数据库连接（psycopg v3 connection 或 None）。
        kline_score_override: 可选，外部预计算的 K 线评分。

    Returns:
        (score, level, detail_dict)
        - score: float | None (0-100)
        - level: str | None ("盈利型"/"震荡偏盈"/"震荡偏亏"/"亏损型")
        - detail: dict，含各维度细分数据
    """
    try:
        from .scorer import compute_final_score

        result = compute_final_score(
            ts_code=ts_code,
            trade_date=trade_date,
            conn=conn,
            kline_score_override=kline_score_override,
        )
        return result["score"], result["level"], result
    except Exception as exc:
        return None, None, {"error": str(exc), "version": "v2"}


__all__ = ["new_calc_pnl_score"]
