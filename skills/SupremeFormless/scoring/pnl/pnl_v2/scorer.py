"""
scorer.py — 维度 A+B+C 组合评分器

整合三个维度的评分：
  - 维度 A: 历史已闭仓盈亏评分（权重 60%）
  - 维度 B: 当前持仓浮盈评分（权重 30%）
  - 维度 C: K 线形态修正系数（权重 10%）

最终分 = A_normalized + B_score + C_score
final_score ∈ [0, 100]
"""

from __future__ import annotations

from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row

from .trade_stats import fetch_trade_stats
from .position_pnl import calc_float_pnl_score


def score_historical_pnl(
    stats: dict[str, Any],
) -> float:
    """根据历史交易统计计算维度 A 归一化分数（0-60 分）。

    Args:
        stats: fetch_trade_stats() 返回的统计字典

    Returns:
        归一化分数 (0-60)
    """
    n = stats["total_trades"]
    if n == 0:
        return 0.0

    avg_pnl = stats["avg_pnl_pct"]
    win_rate = stats["win_rate"]
    profit_factor = stats["profit_factor"]
    confidence_weight = stats["confidence_weight"]

    # 基数得分 (0-60): 每1%盈利率贡献3分，上限60分
    raw_a = avg_pnl * 3.0
    raw_a = max(-60.0, min(60.0, raw_a))

    # 胜率加成 (-15 ~ +15)
    win_bonus = (win_rate - 0.5) * 30.0
    win_bonus = max(-15.0, min(15.0, win_bonus))

    # 盈亏比加成 (-5 ~ +10)
    pf_bonus = (profit_factor - 1.0) * 5.0
    pf_bonus = max(-5.0, min(10.0, pf_bonus))

    # 加权累计
    score_a = (raw_a + win_bonus + pf_bonus) * confidence_weight
    score_a = max(-60.0, min(60.0, score_a))

    # 归一化到 0-60
    normalized_a = (score_a + 60.0) / 120.0 * 60.0
    normalized_a = max(0.0, min(60.0, normalized_a))

    return round(normalized_a, 2)


def score_kline_factor(
    ts_code: str,
    trade_date: Optional[str] = None,
    conn: Optional[psycopg.Connection] = None,
    kline_score_override: Optional[float] = None,
) -> dict[str, Any]:
    """计算维度 C: K 线形态修正系数（0-10 分）。

    从现有 calc_pnl_score 提取简化参考分并映射到 0-10 范围。

    Args:
        ts_code: 股票代码
        trade_date: 可选交易日
        conn: 可选数据库连接
        kline_score_override: 如果外部已计算好 kline score，可传入直接使用

    Returns:
        {'score': float (0-10), 'original_kline_score': float (0-100)}
    """
    if kline_score_override is not None:
        original = kline_score_override
    else:
        # 尝试从现有 pnl_score 模块获取 K 线形态评分
        try:
            from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score
            close_conn = False
            new_conn = None
            if conn is None:
                from skills.SupremeFormless.core.settings import get_db_url
                new_conn = psycopg.connect(get_db_url())
                close_conn = True
                conn = new_conn

            try:
                score, level, detail = calc_pnl_score(ts_code, conn=conn)
            finally:
                if close_conn and new_conn:
                    new_conn.close()

            original = score if score is not None else 50.0
        except Exception:
            # 降级：如果 K 线评分不可用，默认给中间分值
            original = 50.0

    # 映射到 0-10
    score_c = original / 10.0
    score_c = max(0.0, min(10.0, score_c))

    return {
        "score": round(score_c, 2),
        "original_kline_score": round(original, 2),
    }


def compute_final_score(
    ts_code: str,
    trade_date: Optional[str] = None,
    conn: Optional[psycopg.Connection] = None,
    kline_score_override: Optional[float] = None,
    cold_start: bool = False,
) -> dict[str, Any]:
    """综合评分主逻辑：合并 A+B+C 三个维度得出最终评分。

    Args:
        ts_code: 股票代码
        trade_date: 可选交易日，格式 'YYYYMMDD'
        conn: 可选数据库连接
        kline_score_override: 可选，外部预计算的 K 线评分
        cold_start: 是否强制冷启动（全量 fallback 到 K 线形态评分）

    Returns:
        {
            'score': float,          # 最终分 (0-100)
            'level': str,            # 等级
            'version': 'v2',
            'cold_start': bool,
            'components': {
                'score_a': float,    # 维度 A 归一化分 (0-60)
                'score_b': float,    # 维度 B 分 (0-30)
                'score_c': float,    # 维度 C 分 (0-10)
            },
            'details': {...},        # 各维度原始数据
        }
    """
    close_conn = False
    if conn is None:
        from skills.SupremeFormless.core.settings import get_db_url
        conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        close_conn = True

    try:
        # 冷启动: 全量 fallback 到 K 线形态评分
        if cold_start:
            kline = score_kline_factor(ts_code, trade_date, conn, kline_score_override)
            kline_full = kline["original_kline_score"]
            return {
                "score": round(kline_full, 2),
                "level": _classify_level(kline_full),
                "version": "v2",
                "cold_start": True,
                "components": {
                    "score_a": 0.0,
                    "score_b": 0.0,
                    "score_c": kline["score"],
                },
                "details": {
                    "cold_start_note": "无历史交易记录，fallback 到 K 线形态评分",
                },
            }

        # 维度 A: 历史盈亏评分
        stats = fetch_trade_stats(ts_code, conn=conn)
        score_a = score_historical_pnl(stats)

        # 维度 B: 持仓浮盈评分
        float_data = calc_float_pnl_score(ts_code, trade_date, conn=conn)
        score_b = float_data["score"]

        # 维度 C: K 线修正
        kline = score_kline_factor(ts_code, trade_date, conn, kline_score_override)
        score_c = kline["score"]

        # 冷启动判断: 如果无历史交易且未持仓，全量 fallback
        if stats["total_trades"] == 0 and not float_data.get("in_portfolio", False):
            kline_full = kline["original_kline_score"]
            return {
                "score": round(kline_full, 2),
                "level": _classify_level(kline_full),
                "version": "v2",
                "cold_start": True,
                "components": {
                    "score_a": 0.0,
                    "score_b": 0.0,
                    "score_c": score_c,
                },
                "details": {
                    "cold_start_note": "无历史交易记录且未持仓，fallback 到 K 线形态评分",
                },
            }

        # 如果 stock 有少量历史交易（1-4 笔），需要对维度 A 做衰减
        # 但已经在 trade_stats 中通过 confidence_weight 处理了
        # 如果从未闭仓但有持仓，score_a = 0（已在 score_historical_pnl 中处理）

        # 最终分 = A + B + C (已在各自维度缩放到 0-60, 0-30, 0-10)
        final_score = score_a + score_b + score_c
        final_score = max(0.0, min(100.0, final_score))

        level = _classify_level(final_score)

        # 构建 detail 字段
        details = {
            "avg_pnl_pct": stats["avg_pnl_pct"],
            "win_rate": stats["win_rate"],
            "profit_factor": stats["profit_factor"],
            "total_trades": stats["total_trades"],
            "confidence_weight": stats["confidence_weight"],
            "float_pnl_pct": float_data.get("float_pnl_pct", 0.0),
            "hold_days": float_data.get("hold_days", 0),
            "in_portfolio": float_data.get("in_portfolio", False),
        }

        return {
            "score": round(final_score, 2),
            "level": level,
            "version": "v2",
            "cold_start": False,
            "components": {
                "score_a": round(score_a, 2),
                "score_b": round(score_b, 2),
                "score_c": round(score_c, 2),
            },
            "details": details,
        }
    finally:
        if close_conn:
            conn.close()


def _classify_level(score: float) -> str:
    """根据最终分判定等级。"""
    if score >= 70:
        return "盈利型"
    elif score >= 50:
        return "震荡偏盈"
    elif score >= 30:
        return "震荡偏亏"
    else:
        return "亏损型"


def validate_with_backtest() -> dict[str, Any]:
    """对 pnl_v2 评分做 IC/分档验证。

    复用 backtest/backtest_feedback.py 的 validate_score_ic 和 validate_score_quantile。
    评分从 stock_pnl_score_daily 表读取（version 标记在 detail->version 字段）。
    结果写入 hindsight.hindsight_validation 表（module='pnl_score_v2'）。

    Returns:
        {
            "score": "pnl_v2",
            "score_table": "public.stock_pnl_score_daily",
            "score_col": "score",
            "horizon_days": 1,
            "ic": {...},          # validate_score_ic 的结果
            "quantile": {...},     # validate_score_quantile 的结果
            "discrimination": {...},
            "suggestions": [...],
            "status": "ok" | "error",
        }
    """
    from skills.SupremeFormless.scoring.backtest_feedback import (
        get_score_optimization_suggestions,
        validate_score_ic,
        validate_score_quantile,
    )

    score_table = "public.stock_pnl_score_daily"
    score_col = "score"
    horizon_days = 1

    try:
        ic = validate_score_ic(score_table, score_col, days=horizon_days)
        quantile = validate_score_quantile(score_table, score_col, days=horizon_days)
        suggestions = get_score_optimization_suggestions(
            score_table, score_col, days=horizon_days
        )

        # 分析高分档区分度
        high_bins = [
            item
            for item in quantile.get("bins", [])
            if str(item.get("range", "")).startswith(("80", "90", ">"))
        ]
        avg_high_win_rate = None
        if high_bins:
            avg_high_win_rate = sum(
                float(item.get("win_rate") or 0.0) for item in high_bins
            ) / len(high_bins)
            if avg_high_win_rate < 0.5:
                suggestions.append(
                    "pnl_v2 高分档胜率低于 50%，建议复核 trade_stats 权重或维度 B 浮盈评分"
                )

        result = {
            "score": "pnl_v2",
            "score_table": score_table,
            "score_col": score_col,
            "horizon_days": horizon_days,
            "ic": ic,
            "quantile": quantile,
            "discrimination": {"avg_high_bin_win_rate": avg_high_win_rate},
            "suggestions": suggestions,
            "status": "ok",
        }

        # 写入 hindsight.hindsight_validation 表
        _write_validation_to_hindsight(result)

        return result
    except Exception as exc:
        return {
            "score": "pnl_v2",
            "score_table": score_table,
            "score_col": score_col,
            "horizon_days": horizon_days,
            "error": str(exc),
            "status": "error",
        }


def _write_validation_to_hindsight(result: dict[str, Any]) -> None:
    """将验证结果写入 hindsight.hindsight_validation 表。

    由于 hindsight.hindsight_id 存在 FK -> hindsight.hindsight_claim，
    需要先确保 claim 记录存在。
    如果写入失败（如重复记录），静默忽略，不影响主流程。
    """
    import json
    import uuid

    try:
        conn = psycopg.connect(
            _get_db_url_quiet(),
            row_factory=dict_row,
        )
        with conn.cursor() as cur:
            # 确保 claim 记录存在（FK 要求引用先存在）
            claim_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, "pnl_score_v2"))
            cur.execute(
                """
                INSERT INTO hindsight.hindsight_claim
                    (hindsight_id, claim_type, hypothesis, stage, status, owner_role)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (hindsight_id) DO NOTHING
                """,
                (
                    claim_id,
                    "score_validation",
                    "PnL v2 评分与后续收益的 IC/分档验证",
                    "verification",
                    "active",
                    "pnl_v2",
                ),
            )

            # IC 记录 — 用固定 namespace + 名称生成确定性 UUID
            ic_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, "pnl_score_v2_ic"))
            ic_data = result.get("ic") or {}
            cur.execute(
                """
                INSERT INTO hindsight.hindsight_validation
                    (hindsight_id, validation_type, validator_role, result_status, metrics)
                VALUES (%s, %s, %s, %s, %s::jsonb)
                """,
                (
                    ic_id,
                    "score_ic",
                    "pnl_v2",
                    "ok" if ic_data.get("ic") is not None else "no_data",
                    json.dumps(
                        {
                            "ic": ic_data.get("ic"),
                            "p_value": ic_data.get("p_value"),
                            "sample_count": ic_data.get("sample_count"),
                            "source": "pnl_v2.validate_with_backtest",
                            "score_table": result.get("score_table"),
                            "score_col": result.get("score_col"),
                            "horizon_days": result.get("horizon_days"),
                        },
                        ensure_ascii=False,
                    ),
                ),
            )

            # 分档验证记录
            quantile_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, "pnl_score_v2_quantile"))
            quantile_data = result.get("quantile") or {}
            cur.execute(
                """
                INSERT INTO hindsight.hindsight_validation
                    (hindsight_id, validation_type, validator_role, result_status, metrics)
                VALUES (%s, %s, %s, %s, %s::jsonb)
                """,
                (
                    quantile_id,
                    "score_quantile",
                    "pnl_v2",
                    "ok" if quantile_data.get("bins") else "no_data",
                    json.dumps(
                        {
                            "bins": quantile_data.get("bins"),
                            "sample_count": quantile_data.get("sample_count"),
                            "avg_high_bin_win_rate": result.get(
                                "discrimination", {}
                            ).get("avg_high_bin_win_rate"),
                            "source": "pnl_v2.validate_with_backtest",
                        },
                        ensure_ascii=False,
                    ),
                ),
            )

            # 优化建议记录
            suggestions = result.get("suggestions") or []
            if suggestions:
                sug_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, "pnl_score_v2_suggestion"))
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_validation
                        (hindsight_id, validation_type, validator_role, result_status, metrics)
                    VALUES (%s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        sug_id,
                        "score_suggestion",
                        "pnl_v2",
                        "suggestion",
                        json.dumps(
                            {
                                "suggestions": suggestions,
                                "source": "pnl_v2.validate_with_backtest",
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )

        conn.commit()
    except Exception:
        # 验证写入失败不影响主流程
        pass


def _get_db_url_quiet() -> str:
    """获取数据库连接串，不强制依赖 settings 模块。"""
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        return get_db_url()
    except ImportError:
        import os

        return os.environ.get(
            "DATABASE_URL",
            "postgresql://localhost:5432/supremeformless",
        )
