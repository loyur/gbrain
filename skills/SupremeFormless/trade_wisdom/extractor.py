"""Extract extreme trades and enrich them with PnL factor vectors."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from skills.SupremeFormless.scoring.pnl.pnl_factor import compute_pnl_factor
from skills.SupremeFormless.scoring.pnl.pnl_score import (
    PATTERN_CATEGORIES,
    VOLUME_PROFILE_CATEGORIES,
    _build_feature_vector,
    _feature_vector_payload,
)

try:
    from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (
        get_pattern,
        get_sector_heat,
        get_volume_profile,
    )
except ModuleNotFoundError:  # pragma: no cover - compatibility with legacy path
    from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (  # type: ignore
        get_pattern,
        get_sector_heat,
        get_volume_profile,
    )

from skills.SupremeFormless.core.settings import get_db_url

BIG_WIN_THRESHOLD = 15.0
BIG_LOSS_THRESHOLD = -15.0
# Removed hard-coded DEFAULT_DB_DSN; use get_db_url() from core.settings


def compute_trade_wisdom(
    trades: list[dict[str, Any]],
    conn: Any | None = None,
    source_file: str | None = None,
    source: str = "external",
) -> list[dict[str, Any]]:
    """Filter extreme trades and compute their 16-dim factor vectors."""
    own_conn = None
    if conn is None:
        own_conn = psycopg.connect(get_db_url())
        conn = own_conn

    try:
        records: list[dict[str, Any]] = []
        for trade in trades:
            pnl_pct = _to_float(trade.get("pnl_pct"))
            if pnl_pct is None:
                continue
            if pnl_pct < BIG_WIN_THRESHOLD and pnl_pct > BIG_LOSS_THRESHOLD:
                continue

            category = "big_win" if pnl_pct >= BIG_WIN_THRESHOLD else "big_loss"
            ts_code = str(trade.get("ts_code") or "").strip()
            buy_date = str(trade.get("buy_date") or "").strip()
            sell_date = str(trade.get("sell_date") or "").strip()
            if not ts_code or not buy_date or not sell_date:
                continue

            factor = compute_pnl_factor(conn, ts_code, buy_date)
            components = factor.get("components", {}) if isinstance(factor, dict) else {}
            trend_score = _to_float(components.get("trend_score"), 0.0) or 0.0
            crowding_penalty = _to_float(components.get("crowding_penalty"), 0.0) or 0.0
            market_penalty = _to_float(components.get("market_penalty"), 0.0) or 0.0
            quality_bonus = _to_float(components.get("quality_bonus"), 0.0) or 0.0

            window_start, window_end = _factor_window(conn, ts_code, buy_date)
            sector_heat = _safe_factor_call(get_sector_heat, conn, ts_code, window_start, window_end)
            pattern = _safe_factor_call(get_pattern, conn, ts_code, window_start, window_end) or "横盘"
            volume_profile = (
                _safe_factor_call(get_volume_profile, conn, ts_code, window_start, window_end)
                or "温和放量"
            )
            if pattern not in PATTERN_CATEGORIES:
                pattern = "横盘"
            if volume_profile not in VOLUME_PROFILE_CATEGORIES:
                volume_profile = "温和放量"

            vector = _build_feature_vector(
                trend_score=trend_score,
                crowding_penalty=crowding_penalty,
                market_penalty=market_penalty,
                quality_bonus=quality_bonus,
                sector_heat=sector_heat,
                pattern=pattern,
                volume_profile=volume_profile,
            )
            payload = _feature_vector_payload(
                trend_score=trend_score,
                crowding_penalty=crowding_penalty,
                market_penalty=market_penalty,
                quality_bonus=quality_bonus,
                sector_heat=sector_heat,
                pattern=pattern,
                volume_profile=volume_profile,
            )
            payload["vector"] = vector
            payload["schema"] = {
                "continuous": [
                    "trend_score",
                    "crowding_penalty",
                    "market_penalty",
                    "quality_bonus",
                    "sector_heat",
                ],
                "pattern_categories": list(PATTERN_CATEGORIES),
                "volume_profile_categories": list(VOLUME_PROFILE_CATEGORIES),
            }
            payload["window"] = {"start": window_start, "end": window_end}

            records.append(
                {
                    "ts_code": ts_code,
                    "name": str(trade.get("name") or "").strip() or None,
                    "source": source,
                    "source_file": Path(source_file).name if source_file else None,
                    "buy_date": buy_date,
                    "sell_date": sell_date,
                    "buy_price": _to_float(trade.get("buy_price")),
                    "sell_price": _to_float(trade.get("sell_price")),
                    "quantity": _to_int(trade.get("quantity")),
                    "pnl_pct": round(float(pnl_pct), 4),
                    "pnl_category": category,
                    "trend_score": round(float(trend_score), 2),
                    "crowding_penalty": round(float(crowding_penalty), 2),
                    "market_penalty": round(float(market_penalty), 2),
                    "quality_bonus": round(float(quality_bonus), 2),
                    "sector_heat": None if sector_heat is None else round(float(sector_heat), 2),
                    "pattern": pattern,
                    "volume_profile": volume_profile,
                    "feature_vector": payload,
                }
            )
        return records
    finally:
        if own_conn is not None:
            own_conn.close()


def _factor_window(conn: Any, ts_code: str, buy_date: str) -> tuple[str, str]:
    """Use up to 20 trading days ending at buy_date; fallback to calendar window."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT trade_date
                FROM public.stock_daily
                WHERE ts_code = %s AND trade_date <= %s
                ORDER BY trade_date DESC
                LIMIT 20
                """,
                (ts_code, buy_date),
            )
            rows = [str(row[0]) for row in cur.fetchall()]
        if rows:
            return rows[-1], rows[0]
    except Exception as exc:
        LOGGER = logging.getLogger("trade_wisdom")
        LOGGER.error("_factor_window 查询失败: %s", exc, exc_info=True)

    try:
        end = datetime.strptime(buy_date, "%Y%m%d")
        start = end - timedelta(days=30)
        return start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
    except ValueError:
        return buy_date, buy_date


def _safe_factor_call(func: Any, conn: Any, ts_code: str, start_date: str, end_date: str) -> Any:
    try:
        return func(conn, ts_code, start_date, end_date)
    except Exception:
        return None


def _to_float(value: Any, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any) -> int | None:
    number = _to_float(value)
    if number is None:
        return None
    return int(abs(number))
