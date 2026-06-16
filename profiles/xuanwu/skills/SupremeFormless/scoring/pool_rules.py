#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
"""调池判定规则（纯函数，无外部依赖）"""

from typing import Optional, Tuple, Union

from skills.SupremeFormless.scoring.pool.constants import POOL_CANDIDATE, POOL_RECOMMENDED, SCORE_THRESHOLDS

PROMOTE_TOTAL_THRESHOLD = float(SCORE_THRESHOLDS[POOL_RECOMMENDED])
PROMOTE_TREND_THRESHOLD = float(SCORE_THRESHOLDS[POOL_RECOMMENDED])
PROMOTE_PNL_THRESHOLD = 80.0
DEMOTE_TOTAL_THRESHOLD = float(SCORE_THRESHOLDS[POOL_RECOMMENDED])
DEMOTE_TREND_THRESHOLD = float(SCORE_THRESHOLDS[POOL_RECOMMENDED])
DEMOTE_PNL_THRESHOLD = 80.0
DEMOTE_MIN_STREAK_DAYS = 3
WATCH_POOL_TREND_DELTA_THRESHOLD = 30.0
BACKUP_REMOVE_THRESHOLD = float(SCORE_THRESHOLDS[POOL_CANDIDATE])
BACKUP_PNL_REMOVE_THRESHOLD = 60.0  # PnL < 60 直接调出备选池


def _trigger_reason(total_hit: bool, trend_hit: bool, pnl_hit: bool) -> Optional[str]:
    hits = []
    if total_hit:
        hits.append('four_dim')
    if trend_hit:
        hits.append('trend')
    if pnl_hit:
        hits.append('pnl')
    if len(hits) >= 2:
        return 'both'
    if len(hits) == 1:
        return hits[0]
    return None


def _score_hit(score: float | None, threshold: float, *, below: bool) -> bool:
    """None 表示该独立维度无效，不参与调池判定。"""
    if score is None:
        return False
    return float(score) < threshold if below else float(score) > threshold


def classify_backup_pool_action(
    total_score: float,
    trending_score: float | None,
    pnl_score: float,
    promote_total_threshold: float = PROMOTE_TOTAL_THRESHOLD,
    promote_trend_threshold: float = PROMOTE_TREND_THRESHOLD,
    promote_pnl_threshold: float = PROMOTE_PNL_THRESHOLD,
    remove_threshold: float = BACKUP_REMOVE_THRESHOLD
) -> Tuple[str, Optional[str]]:
    """备选池晋升/移除规则。

    promote 逻辑：使用单次评分中≥2个维度>阈值即晋升。
    remove 逻辑：total_score < remove_threshold 或 pnl_score < 60 即剔除。
    """
    if total_score < remove_threshold:
        return 'remove', 'backup_eliminate'
    if pnl_score < BACKUP_PNL_REMOVE_THRESHOLD:
        return 'remove', 'pnl_eliminate'

    total_hit = _score_hit(total_score, promote_total_threshold, below=False)
    trend_hit = _score_hit(trending_score, promote_trend_threshold, below=False)
    pnl_hit = _score_hit(pnl_score, promote_pnl_threshold, below=False)
    if sum((total_hit, trend_hit, pnl_hit)) >= 2:
        return 'promote', _trigger_reason(total_hit, trend_hit, pnl_hit)
    return 'keep', None


def classify_recommend_pool_action(
    total_score: float,
    trending_score: float | None,
    pnl_score: float,
    demote_total_threshold: float = DEMOTE_TOTAL_THRESHOLD,
    demote_trend_threshold: float = DEMOTE_TREND_THRESHOLD,
    demote_pnl_threshold: float = DEMOTE_PNL_THRESHOLD,
    previous_trending_score: Optional[float] = None,
    watch_pool_delta_threshold: float = WATCH_POOL_TREND_DELTA_THRESHOLD,
) -> Tuple[str, Union[str, list[str]]]:
    """推荐池降级规则。

    demote 逻辑：使用单次评分中≥2个维度<阈值即降级。
    与 classify_backup_pool_action 的 promote 逻辑保持对称。
    watch_pool 趋势暴涨标记仍附加返回。
    """
    trend_delta: Optional[float] = None
    is_watch_pool: bool = False
    if previous_trending_score is not None and trending_score is not None:
        trend_delta = float(trending_score) - float(previous_trending_score)
        is_watch_pool = trend_delta >= watch_pool_delta_threshold

    total_hit = _score_hit(total_score, demote_total_threshold, below=True)
    trend_hit = _score_hit(trending_score, demote_trend_threshold, below=True)
    pnl_hit = _score_hit(pnl_score, demote_pnl_threshold, below=True)

    action = 'keep'
    reason: Union[str, list[str]] = None
    hit_count = sum((total_hit, trend_hit, pnl_hit))
    if hit_count >= 2:
        action = 'demote'
        reason = _trigger_reason(total_hit, trend_hit, pnl_hit)
    elif hit_count == 1:
        action = 'watch'
        reason = _trigger_reason(total_hit, trend_hit, pnl_hit)

    if is_watch_pool:
        flags: list[str] = ['watch_pool']
        if reason is not None:
            if isinstance(reason, list):
                flags.extend(reason)
            else:
                flags.append(reason)
        reason = flags

    return action, reason


def recommend_pool_low_score_hits(
    total_score: float | None,
    trending_score: float | None,
    pnl_score: float | None,
    demote_total_threshold: float = DEMOTE_TOTAL_THRESHOLD,
    demote_trend_threshold: float = DEMOTE_TREND_THRESHOLD,
    demote_pnl_threshold: float = DEMOTE_PNL_THRESHOLD,
) -> dict[str, object]:
    """Return low-score hits used by recommend-pool demotion audit.

    Demotion is symmetric with promotion: at least two independent dimensions
    must miss their thresholds before an active recommended-pool stock is
    demoted. Single-dimension misses are kept for audit logging only.
    """
    total_hit = _score_hit(total_score, demote_total_threshold, below=True)
    trend_hit = _score_hit(trending_score, demote_trend_threshold, below=True)
    pnl_hit = _score_hit(pnl_score, demote_pnl_threshold, below=True)
    hit_count = sum((total_hit, trend_hit, pnl_hit))
    reason = _trigger_reason(total_hit, trend_hit, pnl_hit)
    return {
        "total_hit": total_hit,
        "trend_hit": trend_hit,
        "pnl_hit": pnl_hit,
        "hit_count": hit_count,
        "demote": hit_count >= 2,
        "reason": reason,
    }


def validate_pool_thresholds(thresholds: list[float] | None = None) -> dict:
    """用回望验证推荐池阈值是否最优。

    参数 sweep：70/75/80/85/90，对比满足阈值样本的后续 20 日胜率和平均收益。
    本函数只读评分与行情数据，不修改调池阈值。
    """
    try:
        import psycopg
        from skills.SupremeFormless.scoring.backtest_feedback import _build_validation_df
    except ModuleNotFoundError as exc:
        return {"module": "pool_rules", "status": "error", "error": f"缺少依赖: {exc}"}

    threshold_values = thresholds or [70, 75, 80, 85, 90]
    score_col = "total_score"
    return_col = "pnl_pct"
    df = _build_validation_df("public.stock_score", score_col, return_col, days=20)
    rows = []
    for threshold in threshold_values:
        selected = df[df[score_col] >= float(threshold)] if not df.empty else df
        if selected.empty:
            rows.append({"threshold": float(threshold), "count": 0, "win_rate": None, "avg_return": None})
            continue
        returns = selected[return_col]
        rows.append(
            {
                "threshold": float(threshold),
                "count": int(len(selected)),
                "win_rate": float((returns > 0).mean()),
                "avg_return": float(returns.mean()),
            }
        )

    valid_rows = [item for item in rows if item["count"] > 0]
    best = max(
        valid_rows,
        key=lambda item: (float(item.get("win_rate") or 0.0), float(item.get("avg_return") or 0.0), -abs(item["threshold"] - 80)),
        default=None,
    )
    best_threshold = best.get("threshold") if best else None
    suggestions = []
    if best_threshold is None:
        suggestions.append("调池阈值样本不足，建议先补齐 stock_score 与 stock_daily 历史数据")
    elif float(best_threshold) == 80.0:
        suggestions.append("当前推荐池阈值 80 在 sweep 中表现最优或并列最优，可继续观察")
    else:
        suggestions.append(f"回望建议推荐池阈值关注 {best_threshold:.0f}；调整前需主公确认")

    return {
        "module": "pool_rules",
        "status": "ok",
        "score_table": "public.stock_score",
        "score_col": score_col,
        "horizon_days": 20,
        "current_threshold": 80.0,
        "best_threshold": best_threshold,
        "threshold_results": rows,
        "suggestions": suggestions,
    }
