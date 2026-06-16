#!/usr/bin/env python3
"""形态选股回望调优模块。

只读分析 `public.pattern_stock_pool_history` 的历史入选记录，匹配后续交易日
收盘价，统计 1/3/5/10/20 日收益，并输出结构化参数优化建议。

本模块不修改形态选股参数；后续是否自动采纳需主公确认。
"""

from __future__ import annotations

import json
from collections import defaultdict
from statistics import median
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.backtest.core.data_fetcher import fetch_trading_dates
from skills.SupremeFormless.core.settings import get_db_url

DEFAULT_HORIZONS = (1, 3, 5, 10, 20)
CURRENT_PATTERN_PARAMS: dict[str, Any] = {
    "VOL_RATIO_MIN": 3.0,
    "GAP_LOOKBACK_DAYS": 3,
    "TOP_N": 10,
    "PNL_SCORE_MIN": None,
}


def get_current_pattern_params() -> dict[str, Any]:
    """读取形态选股当前参数；避免模块加载期双向 import。"""
    try:
        from skills.SupremeFormless.stock_pool import pattern_selector
    except Exception:
        return dict(CURRENT_PATTERN_PARAMS)
    return {
        "VOL_RATIO_MIN": getattr(pattern_selector, "VOL_RATIO_MIN", CURRENT_PATTERN_PARAMS["VOL_RATIO_MIN"]),
        "GAP_LOOKBACK_DAYS": getattr(
            pattern_selector,
            "GAP_LOOKBACK_DAYS",
            CURRENT_PATTERN_PARAMS["GAP_LOOKBACK_DAYS"],
        ),
        "TOP_N": getattr(pattern_selector, "TOP_N", CURRENT_PATTERN_PARAMS["TOP_N"]),
        "PNL_SCORE_MIN": getattr(pattern_selector, "PNL_SCORE_MIN", CURRENT_PATTERN_PARAMS["PNL_SCORE_MIN"]),
    }


def _compact_date(value: Any) -> str:
    """兼容 DATE / YYYY-MM-DD / YYYYMMDD，统一转 YYYYMMDD。"""
    return str(value).replace("-", "")[:8]


def _calc_stats(values: Iterable[float]) -> dict[str, Any]:
    """计算胜率、均值、中位数等基础收益统计。"""
    returns = [float(item) for item in values if item is not None]
    if not returns:
        return {
            "sample_count": 0,
            "win_rate": None,
            "avg_return": None,
            "median_return": None,
            "min_return": None,
            "max_return": None,
        }
    return {
        "sample_count": len(returns),
        "win_rate": sum(1 for item in returns if item > 0) / len(returns),
        "avg_return": sum(returns) / len(returns),
        "median_return": median(returns),
        "min_return": min(returns),
        "max_return": max(returns),
    }


def _parse_pattern_flags(raw: Any, reason: str | None = None) -> dict[str, Any]:
    """读取 history.pattern_flags；缺失时从 reason 兜底识别因子。"""
    if isinstance(raw, dict):
        flags = dict(raw)
    elif isinstance(raw, str) and raw.strip():
        try:
            loaded = json.loads(raw)
            flags = loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            flags = {}
    else:
        flags = {}

    text = reason or ""
    flags.setdefault("volume_breakout", "放量" in text)
    flags.setdefault("gap_up_not_filled", "跳空" in text or "缺口" in text)
    return flags


def _factor_names(flags: dict[str, Any]) -> list[str]:
    """把 pattern_flags 转为可分组的因子名。"""
    factors: list[str] = []
    if bool(flags.get("volume_breakout")):
        factors.append("volume_breakout")
    if bool(flags.get("gap_up_not_filled")):
        factors.append("gap_up_not_filled")
    if not factors:
        factors.append("unknown")
    if len(factors) >= 2:
        factors.append("combined")
    return factors


def _fetch_history_rows(
    conn: psycopg.Connection,
    start_date: str | None,
    end_date: str | None,
) -> list[dict[str, Any]]:
    """读取形态选股历史；若 history 表不存在，回退旧 stock_pool 兼容层。"""
    filters = ["TRUE"]
    params: list[Any] = []
    if start_date:
        filters.append("trade_date >= %s::date")
        params.append(start_date)
    if end_date:
        filters.append("trade_date <= %s::date")
        params.append(end_date)
    history_where = " AND ".join(filters)

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT to_regclass('public.pattern_stock_pool_history') IS NOT NULL AS has_history")
        has_history = bool(cur.fetchone()["has_history"])
        if has_history:
            cur.execute(
                f"""
                SELECT ts_code,
                       COALESCE(NULLIF(name, ''), ts_code) AS name,
                       REPLACE(trade_date::text, '-', '') AS entry_date,
                       rank,
                       pnl_score::float AS pnl_score,
                       reason,
                       pattern_flags
                FROM public.pattern_stock_pool_history
                WHERE {history_where}
                ORDER BY trade_date ASC, rank ASC, ts_code ASC
                """,
                params,
            )
            return [dict(row) for row in cur.fetchall()]

        stock_filters = ["pool_type = '形态'"]
        stock_params: list[Any] = []
        if start_date:
            stock_filters.append("add_date >= %s::date")
            stock_params.append(start_date)
        if end_date:
            stock_filters.append("add_date <= %s::date")
            stock_params.append(end_date)
        stock_where = " AND ".join(stock_filters)
        cur.execute(
            f"""
            SELECT ts_code,
                   COALESCE(NULLIF(name, ''), ts_code) AS name,
                   REPLACE(add_date::text, '-', '') AS entry_date,
                   NULL::integer AS rank,
                   NULL::float AS pnl_score,
                   reason,
                   NULL::jsonb AS pattern_flags
            FROM public.stock_pool
            WHERE {stock_where}
            ORDER BY add_date ASC, ts_code ASC
            """,
            stock_params,
        )
        return [dict(row) for row in cur.fetchall()]


def _fetch_close_on_or_before(conn: psycopg.Connection, ts_code: str, trade_date: str) -> float | None:
    """取 trade_date 当日或之前最近一个可用收盘价。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT close::float AS close
            FROM public.stock_daily
            WHERE ts_code = %s AND REPLACE(trade_date::text, '-', '') <= %s
            ORDER BY REPLACE(trade_date::text, '-', '') DESC
            LIMIT 1
            """,
            (ts_code, _compact_date(trade_date)),
        )
        row = cur.fetchone()
    return float(row["close"]) if row and row.get("close") is not None else None


def _fetch_close_at(conn: psycopg.Connection, ts_code: str, trade_date: str) -> float | None:
    """取指定交易日收盘价。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT close::float AS close
            FROM public.stock_daily
            WHERE ts_code = %s AND REPLACE(trade_date::text, '-', '') = %s
            LIMIT 1
            """,
            (ts_code, _compact_date(trade_date)),
        )
        row = cur.fetchone()
    return float(row["close"]) if row and row.get("close") is not None else None


def _build_return_samples(
    conn: psycopg.Connection,
    history_rows: list[dict[str, Any]],
    horizons: tuple[int, ...],
) -> list[dict[str, Any]]:
    """把历史入选记录展开为带多周期收益的样本。"""
    samples: list[dict[str, Any]] = []
    for item in history_rows:
        entry_close = _fetch_close_on_or_before(conn, item["ts_code"], item["entry_date"])
        if entry_close is None or entry_close <= 0:
            continue
        flags = _parse_pattern_flags(item.get("pattern_flags"), item.get("reason"))
        sample: dict[str, Any] = {
            "ts_code": item["ts_code"],
            "name": item.get("name") or item["ts_code"],
            "entry_date": item["entry_date"],
            "entry_close": entry_close,
            "rank": item.get("rank"),
            "pnl_score": item.get("pnl_score"),
            "reason": item.get("reason"),
            "pattern_flags": flags,
            "factors": _factor_names(flags),
            "returns": {},
        }
        for horizon in horizons:
            target_date = fetch_trading_dates(conn, item["entry_date"], horizon)
            if not target_date:
                continue
            target_close = _fetch_close_at(conn, item["ts_code"], target_date)
            if target_close is None:
                continue
            sample["returns"][str(horizon)] = {
                "target_date": target_date,
                "return_pct": (target_close / entry_close - 1.0) * 100.0,
            }
        if sample["returns"]:
            samples.append(sample)
    return samples


def _summarize_by_horizon(samples: list[dict[str, Any]], horizons: tuple[int, ...]) -> dict[str, Any]:
    """按持有周期统计总体收益。"""
    summary: dict[str, Any] = {}
    for horizon in horizons:
        key = str(horizon)
        summary[key] = _calc_stats(
            sample["returns"][key]["return_pct"]
            for sample in samples
            if key in sample.get("returns", {})
        )
    return summary


def _summarize_by_factor(samples: list[dict[str, Any]], horizons: tuple[int, ...]) -> dict[str, Any]:
    """按形态因子 + 持有周期统计收益。"""
    buckets: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for sample in samples:
        for factor in sample.get("factors", ["unknown"]):
            for horizon in horizons:
                key = str(horizon)
                if key in sample.get("returns", {}):
                    buckets[factor][key].append(sample["returns"][key]["return_pct"])

    return {
        factor: {str(horizon): _calc_stats(horizon_map.get(str(horizon), [])) for horizon in horizons}
        for factor, horizon_map in sorted(buckets.items())
    }


def _rank_bucket_stats(samples: list[dict[str, Any]], horizon_key: str = "5") -> dict[str, Any]:
    """按 rank 桶统计，用于 TOP_N 建议。"""
    buckets = {"top5": [], "top10": [], "beyond10": []}
    for sample in samples:
        if horizon_key not in sample.get("returns", {}):
            continue
        rank = sample.get("rank")
        if rank is None:
            continue
        ret = sample["returns"][horizon_key]["return_pct"]
        if int(rank) <= 5:
            buckets["top5"].append(ret)
        if int(rank) <= 10:
            buckets["top10"].append(ret)
        else:
            buckets["beyond10"].append(ret)
    return {bucket: _calc_stats(values) for bucket, values in buckets.items()}


def _pnl_score_bucket_stats(samples: list[dict[str, Any]], horizon_key: str = "5") -> dict[str, Any]:
    """按入选时 pnl_score 分桶统计，用于盈亏分门槛建议。"""
    buckets = {"ge80": [], "ge70": [], "ge60": [], "lt60": []}
    for sample in samples:
        if horizon_key not in sample.get("returns", {}) or sample.get("pnl_score") is None:
            continue
        score = float(sample["pnl_score"])
        ret = sample["returns"][horizon_key]["return_pct"]
        if score >= 80:
            buckets["ge80"].append(ret)
        elif score >= 70:
            buckets["ge70"].append(ret)
        elif score >= 60:
            buckets["ge60"].append(ret)
        else:
            buckets["lt60"].append(ret)
    return {bucket: _calc_stats(values) for bucket, values in buckets.items()}


def _suggest_param(
    parameter: str,
    current_value: Any,
    suggested_value: Any,
    basis: str,
    confidence: str,
    action: str = "report_only",
) -> dict[str, Any]:
    return {
        "parameter": parameter,
        "current_value": current_value,
        "suggested_value": suggested_value,
        "basis": basis,
        "confidence": confidence,
        "action": action,
    }


def build_pattern_suggestions(
    summary_by_horizon: dict[str, Any],
    factor_stats: dict[str, Any],
    rank_stats: dict[str, Any],
    pnl_score_stats: dict[str, Any],
    current_params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """根据统计结果输出结构化参数优化建议；只报告，不落参。"""
    current = current_params or get_current_pattern_params()
    suggestions: list[dict[str, Any]] = []
    primary = summary_by_horizon.get("5") or summary_by_horizon.get("3") or {}
    sample_count = int(primary.get("sample_count") or 0)
    if sample_count < 20:
        return [
            _suggest_param(
                "OBSERVATION_WINDOW",
                current_value=None,
                suggested_value="继续积累样本",
                basis=f"5日/3日有效样本仅 {sample_count} 条，低于 20 条，暂不建议改参数",
                confidence="low",
            )
        ]

    vol5 = (factor_stats.get("volume_breakout") or {}).get("5") or {}
    gap5 = (factor_stats.get("gap_up_not_filled") or {}).get("5") or {}
    top5 = rank_stats.get("top5") or {}
    top10 = rank_stats.get("top10") or {}

    if vol5.get("sample_count", 0) >= 10:
        win_rate = float(vol5.get("win_rate") or 0.0)
        avg_return = float(vol5.get("avg_return") or 0.0)
        if win_rate < 0.45 or avg_return < 0:
            suggestions.append(
                _suggest_param(
                    "VOL_RATIO_MIN",
                    current.get("VOL_RATIO_MIN"),
                    round(float(current.get("VOL_RATIO_MIN", 3.0)) + 0.5, 1),
                    f"放量因子5日样本 {vol5['sample_count']} 条，胜率 {win_rate:.1%}，均值 {avg_return:.2f}%",
                    "medium",
                )
            )
        elif win_rate >= 0.58 and avg_return > 1.0:
            suggestions.append(
                _suggest_param(
                    "VOL_RATIO_MIN",
                    current.get("VOL_RATIO_MIN"),
                    max(2.0, round(float(current.get("VOL_RATIO_MIN", 3.0)) - 0.5, 1)),
                    f"放量因子5日表现较强：样本 {vol5['sample_count']} 条，胜率 {win_rate:.1%}，均值 {avg_return:.2f}%",
                    "medium",
                )
            )

    if gap5.get("sample_count", 0) >= 10:
        win_rate = float(gap5.get("win_rate") or 0.0)
        avg_return = float(gap5.get("avg_return") or 0.0)
        if win_rate < 0.45 or avg_return < 0:
            suggestions.append(
                _suggest_param(
                    "GAP_LOOKBACK_DAYS",
                    current.get("GAP_LOOKBACK_DAYS"),
                    max(1, int(current.get("GAP_LOOKBACK_DAYS", 3)) - 1),
                    f"跳空缺口因子5日样本 {gap5['sample_count']} 条，胜率 {win_rate:.1%}，均值 {avg_return:.2f}%",
                    "medium",
                )
            )
        elif win_rate >= 0.58 and avg_return > 1.0:
            suggestions.append(
                _suggest_param(
                    "GAP_LOOKBACK_DAYS",
                    current.get("GAP_LOOKBACK_DAYS"),
                    int(current.get("GAP_LOOKBACK_DAYS", 3)) + 1,
                    f"跳空缺口因子5日表现较强：样本 {gap5['sample_count']} 条，胜率 {win_rate:.1%}，均值 {avg_return:.2f}%",
                    "medium",
                )
            )

    if top5.get("sample_count", 0) >= 10 and top10.get("sample_count", 0) >= 10:
        top5_avg = float(top5.get("avg_return") or 0.0)
        top10_avg = float(top10.get("avg_return") or 0.0)
        if top5_avg > top10_avg + 0.5:
            suggestions.append(
                _suggest_param(
                    "TOP_N",
                    current.get("TOP_N"),
                    5,
                    f"Rank Top5 的5日均值 {top5_avg:.2f}% 明显高于 Top10 {top10_avg:.2f}%",
                    "medium",
                )
            )
        elif top10_avg > 0 and float(top10.get("win_rate") or 0.0) >= 0.55:
            suggestions.append(
                _suggest_param(
                    "TOP_N",
                    current.get("TOP_N"),
                    current.get("TOP_N"),
                    f"Top10 5日均值 {top10_avg:.2f}%、胜率 {float(top10.get('win_rate') or 0.0):.1%}，维持当前数量",
                    "low",
                )
            )

    strong_score_bucket = None
    for bucket in ("ge80", "ge70", "ge60"):
        stats = pnl_score_stats.get(bucket) or {}
        if stats.get("sample_count", 0) >= 10 and (stats.get("avg_return") or 0) > 0 and (stats.get("win_rate") or 0) >= 0.55:
            strong_score_bucket = bucket
            break
    if strong_score_bucket:
        threshold_map = {"ge80": 80, "ge70": 70, "ge60": 60}
        stats = pnl_score_stats[strong_score_bucket]
        suggestions.append(
            _suggest_param(
                "PNL_SCORE_MIN",
                current.get("PNL_SCORE_MIN"),
                threshold_map[strong_score_bucket],
                f"盈亏分 {strong_score_bucket} 桶5日样本 {stats['sample_count']} 条，胜率 {float(stats.get('win_rate') or 0.0):.1%}，均值 {float(stats.get('avg_return') or 0.0):.2f}%",
                "medium",
            )
        )

    if not suggestions:
        suggestions.append(
            _suggest_param(
                "NO_PARAM_CHANGE",
                current_value=None,
                suggested_value="维持现有参数",
                basis="当前样本未显示稳定优于现参数的调优方向，建议继续观察并保留只读报告",
                confidence="low",
            )
        )
    return suggestions


def format_pattern_suggestions(suggestions: list[dict[str, Any]]) -> list[str]:
    """转为 feedback_loop 现有 Markdown 报告可直接展示的文本。"""
    lines = []
    for item in suggestions:
        lines.append(
            f"{item['parameter']}: {item['current_value']} → {item['suggested_value']}；"
            f"依据：{item['basis']}；置信度：{item['confidence']}；动作：只读报告，不自动应用"
        )
    return lines


def run_pattern_retrospect(
    start_date: str | None = None,
    end_date: str | None = None,
    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
) -> dict[str, Any]:
    """运行形态选股回望调优分析，返回结构化 JSON 友好的结果。"""
    with psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5) as conn:
        history_rows = _fetch_history_rows(conn, start_date, end_date)
        samples = _build_return_samples(conn, history_rows, tuple(sorted(set(horizons))))

    horizon_tuple = tuple(sorted(set(horizons)))
    summary_by_horizon = _summarize_by_horizon(samples, horizon_tuple)
    factor_stats = _summarize_by_factor(samples, horizon_tuple)
    rank_stats = _rank_bucket_stats(samples, "5")
    pnl_score_stats = _pnl_score_bucket_stats(samples, "5")
    structured_suggestions = build_pattern_suggestions(
        summary_by_horizon,
        factor_stats,
        rank_stats,
        pnl_score_stats,
    )

    primary = summary_by_horizon.get("5") or summary_by_horizon.get(str(horizon_tuple[-1]), {})
    return {
        "module": "pattern",
        "status": "ok",
        "mode": "report_only",
        "auto_apply": False,
        "start_date": start_date,
        "end_date": end_date,
        "horizons": list(horizon_tuple),
        "history_count": len(history_rows),
        "sample_count": int(primary.get("sample_count") or 0),
        "win_rate": primary.get("win_rate"),
        "avg_return": primary.get("avg_return"),
        "median_return": primary.get("median_return"),
        "current_params": get_current_pattern_params(),
        "summary_by_horizon": summary_by_horizon,
        "factor_stats": factor_stats,
        "rank_stats_5d": rank_stats,
        "pnl_score_bucket_stats_5d": pnl_score_stats,
        "optimization_suggestions": structured_suggestions,
        "suggestions": format_pattern_suggestions(structured_suggestions),
        "samples": samples[:20],
    }
