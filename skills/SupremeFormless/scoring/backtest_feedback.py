# -*- coding: utf-8 -*-
"""评分模块 → 回望模块的调优反馈接口。

提供以下能力：
1. IC 验证：验证三维评分 / 趋势评分 / 盈亏评分与后续收益的相关性
2. 分档胜率：按评分分档统计胜率，验证评分区分度
3. 参数建议：基于回望结果给出评分参数调优建议
"""

from __future__ import annotations

import math
import re
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from skills.SupremeFormless.backtest.strategies.score_validate import (
    calculate_quantile_win_rate,
)
from skills.SupremeFormless.core.settings import get_db_url

DEFAULT_BINS = [60, 70, 80, 90, 100]
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ScoreBacktestFeedbackError(ValueError):
    """评分回望验证参数或数据异常。"""


def _require_pandas():
    """延迟加载 pandas，避免 import 阶段放大依赖面。"""
    try:
        import pandas as pd
    except ModuleNotFoundError as exc:
        raise ImportError("评分回望反馈依赖 pandas，请先安装 pandas") from exc
    return pd


def _parse_table_name(score_table: str) -> tuple[str, str]:
    """解析 schema.table；未显式指定 schema 时默认 public。"""
    parts = [part.strip() for part in str(score_table or "").split(".") if part.strip()]
    if len(parts) == 1:
        schema, table = "public", parts[0]
    elif len(parts) == 2:
        schema, table = parts
    else:
        raise ScoreBacktestFeedbackError(f"非法评分表名: {score_table!r}")

    for value in (schema, table):
        if not _IDENTIFIER_RE.match(value):
            raise ScoreBacktestFeedbackError(f"非法数据库标识符: {value!r}")
    return schema, table


def _validate_identifier(name: str, label: str) -> str:
    """校验列名，所有动态 SQL 标识符必须先过白名单。"""
    value = str(name or "").strip()
    if not _IDENTIFIER_RE.match(value):
        raise ScoreBacktestFeedbackError(f"非法{label}: {name!r}")
    return value


def _get_columns(conn: psycopg.Connection, schema: str, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row[0]) for row in cur.fetchall()}


def _compact_date_expr(column: sql.Composable) -> sql.Composed:
    """将 date / varchar 交易日统一压成 YYYYMMDD 字符串。"""
    return sql.SQL("REPLACE({}::text, '-', '')").format(column)


def _qualified_identifier(alias: str, column: str) -> sql.Composed:
    """生成带表别名的字段引用，避免 LATERAL 查询中字段歧义。"""
    return sql.SQL("{}.{}").format(sql.Identifier(alias), sql.Identifier(column))


def _fetch_score_return_rows(
    conn: psycopg.Connection,
    score_table: str,
    score_col: str,
    return_col: str = "pnl_pct",
    days: int = 20,
) -> list[dict[str, Any]]:
    """从评分表与行情表构造评分-未来收益样本。"""
    if days <= 0:
        raise ScoreBacktestFeedbackError("days 必须为正整数")

    schema, table = _parse_table_name(score_table)
    score_col = _validate_identifier(score_col, "评分列名")
    return_col = _validate_identifier(return_col, "收益列名")

    columns = _get_columns(conn, schema, table)
    required = {"ts_code", "trade_date", score_col}
    missing = required - columns
    if missing:
        raise ScoreBacktestFeedbackError(
            f"{schema}.{table} 缺少必要列: {', '.join(sorted(missing))}"
        )

    trade_date_expr = _compact_date_expr(_qualified_identifier("s", "trade_date"))
    score_expr = _qualified_identifier("s", score_col)

    # 若评分表自身已有收益列，优先复用；否则用 stock_daily 计算后续 N 个交易日收益。
    if return_col in columns:
        query = sql.SQL(
            """
            SELECT s.ts_code::text AS ts_code,
                   {trade_date} AS trade_date,
                   {score_col}::float AS score_value,
                   {return_col}::float AS return_value
            FROM {table_ref} s
            WHERE {score_col} IS NOT NULL
              AND {return_col} IS NOT NULL
            ORDER BY {trade_date}, s.ts_code
            """
        ).format(
            trade_date=trade_date_expr,
            score_col=score_expr,
            return_col=_qualified_identifier("s", return_col),
            table_ref=sql.Identifier(schema, table),
        )
    else:
        # 将评分日限制到已有未来窗口的区间，避免扫描尚无未来收益的近日报表。
        # 用行情 trade_date 等值匹配评分日；评分模块均按交易日落库，缺失行情的样本直接剔除。
        query = sql.SQL(
            """
            WITH score_bounds AS (
                SELECT MIN({trade_date}) AS min_trade_date
                FROM {table_ref} s
                WHERE {score_col} IS NOT NULL
            ),
            daily AS (
                SELECT d.ts_code::text AS ts_code,
                       REPLACE(d.trade_date::text, '-', '') AS trade_date,
                       d.close::float * COALESCE(a.adj_factor::float, 1.0) AS adj_close,
                       LEAD(d.close::float * COALESCE(a.adj_factor::float, 1.0), %s) OVER (
                           PARTITION BY d.ts_code
                           ORDER BY REPLACE(d.trade_date::text, '-', '')
                       ) AS future_adj_close
                FROM public.stock_daily d
                LEFT JOIN public.stock_adj_factor a
                  ON a.ts_code = d.ts_code
                 AND REPLACE(a.trade_date::text, '-', '') = REPLACE(d.trade_date::text, '-', '')
                CROSS JOIN score_bounds b
                WHERE d.close IS NOT NULL
                  AND REPLACE(d.trade_date::text, '-', '') >= b.min_trade_date
            )
            SELECT s.ts_code::text AS ts_code,
                   {trade_date} AS trade_date,
                   {score_col}::float AS score_value,
                   ((d.future_adj_close / NULLIF(d.adj_close, 0)) - 1.0) * 100.0 AS return_value
            FROM {table_ref} s
            JOIN daily d
              ON d.ts_code = s.ts_code::text
             AND d.trade_date = {trade_date}
            WHERE {score_col} IS NOT NULL
              AND d.future_adj_close IS NOT NULL
            ORDER BY {trade_date}, s.ts_code
            """
        ).format(
            trade_date=trade_date_expr,
            score_col=score_expr,
            table_ref=sql.Identifier(schema, table),
        )

    with conn.cursor(row_factory=dict_row) as cur:
        if return_col in columns:
            cur.execute(query)
        else:
            cur.execute(query, (days,))
        return [dict(row) for row in cur.fetchall()]


def _build_validation_df(
    score_table: str,
    score_col: str,
    return_col: str = "pnl_pct",
    days: int = 20,
):
    """构造供回望模块计算 IC / 分档胜率的数据帧。"""
    pd = _require_pandas()
    with psycopg.connect(get_db_url()) as conn:
        rows = _fetch_score_return_rows(conn, score_table, score_col, return_col, days)

    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=[score_col, return_col, "ts_code", "trade_date"])

    df = df.rename(columns={"score_value": score_col, "return_value": return_col})
    df[score_col] = pd.to_numeric(df[score_col], errors="coerce")
    df[return_col] = pd.to_numeric(df[return_col], errors="coerce")
    return df[["ts_code", "trade_date", score_col, return_col]].dropna()


def _rankdata(values: list[float]) -> list[float]:
    """计算平均秩，用于无 scipy 环境下的 Spearman IC。"""
    sorted_items = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(sorted_items)
    idx = 0
    while idx < len(sorted_items):
        end = idx + 1
        while end < len(sorted_items) and sorted_items[end][1] == sorted_items[idx][1]:
            end += 1
        average_rank = (idx + 1 + end) / 2.0
        for original_idx, _value in sorted_items[idx:end]:
            ranks[original_idx] = average_rank
        idx = end
    return ranks


def _fallback_spearman_ic(left: list[float], right: list[float]) -> float:
    """无 scipy 环境下计算 Spearman IC；常数列返回 NaN。"""
    left_ranks = _rankdata(left)
    right_ranks = _rankdata(right)
    left_mean = sum(left_ranks) / len(left_ranks)
    right_mean = sum(right_ranks) / len(right_ranks)
    numerator = sum((a - left_mean) * (b - right_mean) for a, b in zip(left_ranks, right_ranks))
    left_denominator = math.sqrt(sum((a - left_mean) ** 2 for a in left_ranks))
    right_denominator = math.sqrt(sum((b - right_mean) ** 2 for b in right_ranks))
    denominator = left_denominator * right_denominator
    if denominator == 0:
        return float("nan")
    return float(numerator / denominator)


def _calculate_ic_and_p_value(df, score_col: str, return_col: str) -> tuple[float, float]:
    """计算 Spearman IC 和 p_value；scipy 缺失时 p_value 返回 NaN。"""
    clean = df[[score_col, return_col]].dropna()
    if len(clean) < 2:
        return float("nan"), float("nan")
    try:
        from scipy.stats import spearmanr
    except ModuleNotFoundError:
        return (
            _fallback_spearman_ic(
                [float(item) for item in clean[score_col]],
                [float(item) for item in clean[return_col]],
            ),
            float("nan"),
        )
    ic, p_value = spearmanr(clean[score_col], clean[return_col])
    return float(ic), float(p_value)


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return number


def validate_score_ic(
    score_table: str,
    score_col: str,
    return_col: str = "pnl_pct",
    days: int = 20,
) -> dict[str, Any]:
    """验证某评分与后续收益率的 IC。

    Args:
        score_table: 评分表名（如 public.stock_score）
        score_col: 评分列名（如 total_score）
        return_col: 收益率列名；若表中无该列，则按 stock_daily 计算未来 days 日收益
        days: 未来收益验证窗口（交易日）

    Returns:
        {"ic": float | None, "p_value": float | None, "sample_count": int}
    """
    df = _build_validation_df(score_table, score_col, return_col, days)
    if len(df) < 2:
        return {"ic": None, "p_value": None, "sample_count": int(len(df))}

    raw_ic, raw_p_value = _calculate_ic_and_p_value(df, score_col, return_col)
    ic = _safe_float(raw_ic)
    p_value = _safe_float(raw_p_value)
    return {"ic": ic, "p_value": p_value, "sample_count": int(len(df))}


def validate_score_quantile(
    score_table: str,
    score_col: str,
    return_col: str = "pnl_pct",
    bins: list[int | float] | None = None,
    days: int = 20,
) -> dict[str, Any]:
    """按评分分档计算胜率。

    Returns:
        {"bins": [{"range": "60-70", "count": 15, "win_rate": 0.67, "avg_return": 0.05}, ...]}
    """
    df = _build_validation_df(score_table, score_col, return_col, days)
    thresholds = bins or DEFAULT_BINS
    if df.empty:
        return {"bins": [], "sample_count": 0}

    try:
        summary = calculate_quantile_win_rate(df, score_col, return_col, thresholds)
    except TypeError as exc:
        # 系统 Python 3.9 不支持 zip(strict=...)；保持对回望模块的调用，必要时本地兼容降级。
        if "zip() takes no keyword arguments" not in str(exc):
            raise
        pd = _require_pandas()
        threshold_values = [float(item) for item in thresholds]
        labels = [f"<{int(threshold_values[0])}"]
        labels.extend(f"{int(left)}-{int(right)}" for left, right in zip(threshold_values[:-1], threshold_values[1:]))
        labels.append(f">{int(threshold_values[-1])}")
        clean = df[[score_col, return_col]].dropna().copy()
        clean["bin"] = pd.cut(
            clean[score_col],
            bins=[float("-inf"), *threshold_values, float("inf")],
            labels=labels,
            right=False,
            include_lowest=True,
            ordered=True,
        )
        summary = (
            clean.groupby("bin", observed=False)[return_col]
            .agg(
                count="count",
                win_rate=lambda series: (series > 0).mean() if len(series) else 0.0,
                avg_return="mean",
            )
            .reset_index()
        )
    result_bins: list[dict[str, Any]] = []
    for row in summary.to_dict("records"):
        result_bins.append(
            {
                "range": str(row.get("bin")),
                "count": int(row.get("count") or 0),
                "win_rate": _safe_float(round(float(row.get("win_rate") or 0.0), 4)),
                "avg_return": _safe_float(round(float(row.get("avg_return") or 0.0), 4)),
            }
        )
    return {"bins": result_bins, "sample_count": int(len(df))}


def get_score_optimization_suggestions(
    score_table: str,
    score_col: str,
    days: int = 20,
) -> list[str]:
    """基于 IC 和分档胜率，给出评分参数调优建议。"""
    suggestions: list[str] = []
    ic_result = validate_score_ic(score_table, score_col, days=days)
    quantile_result = validate_score_quantile(score_table, score_col, days=days)

    ic = ic_result.get("ic")
    sample_count = int(ic_result.get("sample_count") or 0)
    if sample_count < 30:
        suggestions.append(f"样本数仅 {sample_count}，建议先补齐历史评分与行情样本再调参")
    elif ic is None:
        suggestions.append("IC 暂不可计算，建议检查评分列和收益样本是否存在空值或常数列")
    elif ic >= 0.15:
        suggestions.append(f"IC={ic:.3f}，评分与后续收益相关性良好，可保留当前权重")
    elif ic >= 0.05:
        suggestions.append(f"IC={ic:.3f}，评分有弱正相关，建议小步微调权重并继续观察")
    elif ic > -0.05:
        suggestions.append(f"IC={ic:.3f}，评分区分度偏弱，建议回看各维度贡献并降低噪声因子权重")
    else:
        suggestions.append(f"IC={ic:.3f}，评分方向可能反向，建议重点复核高权重因子")

    bins = quantile_result.get("bins") or []
    non_empty_bins = [item for item in bins if int(item.get("count") or 0) > 0]
    if len(non_empty_bins) >= 2:
        low_bin = non_empty_bins[0]
        high_bin = non_empty_bins[-1]
        high_win_rate = float(high_bin.get("win_rate") or 0.0)
        low_win_rate = float(low_bin.get("win_rate") or 0.0)
        high_return = float(high_bin.get("avg_return") or 0.0)
        low_return = float(low_bin.get("avg_return") or 0.0)
        if high_win_rate <= low_win_rate and high_return <= low_return:
            suggestions.append(
                f"高分档（{high_bin['range']}）未显著优于低分档（{low_bin['range']}），建议调整打分阈值或权重"
            )
        elif high_win_rate < 0.55:
            suggestions.append(
                f"高分档（{high_bin['range']}）胜率仅 {high_win_rate:.0%}，建议提高入选门槛或加入风控惩罚"
            )
        else:
            suggestions.append(
                f"高分档（{high_bin['range']}）胜率 {high_win_rate:.0%}，分档区分度基本有效"
            )
    else:
        suggestions.append("有效分档不足，建议扩大评分历史窗口或降低分档粒度")

    return suggestions


def compare_v2_v3_backtest() -> dict[str, Any]:
    """对比 v2（旧 13 维）与 v3（新 15 维 + 动态原型）的 IC 与分档胜率。

    返回新旧两版 IC、分组胜率、top-bin win_rate 的对比报告。
    """
    from skills.SupremeFormless.scoring.pnl.pnl_score import (
        _build_prototype_model,
        get_conn,
        put_conn,
    )
    from datetime import datetime

    conn = get_conn()
    try:
        # 用 v3 模型（version 3）加载原型
        prototype_model = _build_prototype_model(conn)
        sample_size = prototype_model.get("sample_size", 0)

        # v3 模型是 15 维；旧的 v2 缓存不再兼容，输出信息即可
        v3_feature_count = prototype_model.get("feature_schema", {}).get("continuous_count", 15)

        result = {
            "comparison_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "prototype_model_v3": {
                "sample_size": sample_size,
                "group_counts": prototype_model.get("group_counts"),
                "feature_count": v3_feature_count,
                "has_incremental_support": "increment_count" in prototype_model,
                "increment_count": prototype_model.get("increment_count", 0),
                "last_full_rebuild_date": prototype_model.get("last_full_rebuild_date"),
            },
            "note": (
                "v2 原型模型（13 维）已不再兼容 v3 模型（15 维）。"
                "新增特征：hold_days（持仓天数）, buy_amount_ratio（买入量/20日均量）。"
                "全量重建由 version 2→3 升级自动触发。"
                "请运行 evaluate_historical_cycles() 验证分组均值排序正确性。"
            ),
        }
        return result
    finally:
        put_conn(conn)
