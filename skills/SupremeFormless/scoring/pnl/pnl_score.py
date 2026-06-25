"""
独立盈亏因子评分体系（PnL Score）
=================================

定位
----
本模块使用 **原型相似度打分**：

1. 基于 444 个历史已了结批次，分别构建三类原型（centroid）：
   - 盈利原型：234 笔
   - 震荡原型：141 笔
   - 亏损原型：69 笔
2. 对候选股票提取与历史批次一致的因子向量：
   - 连续因子：trend_score / crowding_penalty / market_penalty / quality_bonus / sector_heat
   - 离散因子：pattern / volume_profile（one-hot 编码）
3. 计算候选股票到三类原型的欧氏距离，再按约定区间做“距离取反”映射：
   - 盈利区间：70-100，``profit_score = 100 - (dist_profit / max_dist_profit) * 30``
   - 震荡区间：30-70，``swing_score = 70 - (dist_swing / max_dist_swing) * 40``
   - 亏损区间：0-30，``loss_score = 30 - (dist_loss / max_dist_loss) * 30``
4. 默认按“绝对欧氏距离最小”的最近原型判定归属，并取该原型对应区间分数作为最终分数；若命中硬性回避条件，则强制落入亏损区间。

说明
----
- “像盈利 / 像震荡 / 像亏损”，本质上是“候选股当前因子向量与三类历史原型的相似度”。
- 三个区间都采用统一原则：**离对应原型越近，得分越高**。
- 若候选股距离超过该组历史最大组内距离，则该区间分数可跌破区间下界，最终再统一裁剪到 0-100。

主接口
------
- ``calc_pnl_score(ts_code) -> (score, level, detail_dict)``

其中：
- ``score``：0-100 分；若缺少必要因子数据则返回 ``None``
- ``level``：``盈利型 / 震荡偏盈 / 震荡偏亏 / 亏损型``；无法计算则返回 ``None``
- ``detail_dict``：结构化明细，包含三原型距离、区间分数、硬性回避原因等
"""

from __future__ import annotations

import json
import warnings
from collections import defaultdict
from math import sqrt
from pathlib import Path
from statistics import mean
from typing import Any, Optional

import psycopg2

from .pnl_factor import (
    compute_pnl_factor,
    fetch_pnl_factor_from_db,
    get_conn,
    put_conn,
)
try:
    from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (
        analyze_cycle,
        detect_closed_cycles,
        get_pattern,
        get_sector_heat,
        get_volume_profile,
    )
except ModuleNotFoundError:
    from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (
        analyze_cycle,
        detect_closed_cycles,
        get_pattern,
        get_sector_heat,
        get_volume_profile,
    )


OBSERVATION_LOOKBACK = 20
PATTERN_CATEGORIES = [
    "趋势上涨",
    "震荡上行（末期回调）",
    "趋势下跌",
    "震荡下行（末期反弹）",
    "横盘",
    "缩量上涨",
    "震荡",
]
VOLUME_PROFILE_CATEGORIES = ["放量上涨", "放量下跌", "缩量", "温和放量"]
LOSS_HARD_AVOID_SECTOR_HEAT = -1.7
LOSS_HARD_AVOID_CROWDING = 0.837
TECHNICAL_FEATURE_NAMES = [
    "close_ma20_ratio",
    "close_ma60_ratio",
    "dist_20d_high",
    "dist_60d_low",
    "rsi_14",
    "return_5d",
    "return_20d",
    "volume_ratio",
]
CONTINUOUS_FEATURE_NAMES = [
    "trend_score",
    "crowding_penalty",
    "market_penalty",
    "quality_bonus",
    "sector_heat",
    *TECHNICAL_FEATURE_NAMES,
    "hold_days",          # 新增：持仓天数
    "buy_amount_ratio",   # 新增：买入量/20日均量
]
CONTINUOUS_FEATURE_COUNT = len(CONTINUOUS_FEATURE_NAMES)

# Phase 4: 校准表 SQL
CALIBRATION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.stock_pnl_score_calibration (
    id SERIAL PRIMARY KEY,
    ts_code VARCHAR(20) NOT NULL,
    trade_date VARCHAR(8) NOT NULL,
    predicted_score NUMERIC(6,2) NOT NULL,
    predicted_level VARCHAR(10) NOT NULL,
    predicted_prototype VARCHAR(10) NOT NULL,
    actual_pnl_pct NUMERIC(8,4),
    actual_category VARCHAR(10),
    close_date VARCHAR(8),
    hold_days INT,
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE (ts_code, trade_date)
);
"""


def _ensure_calibration_table(conn: psycopg2.extensions.connection) -> None:
    """确保校准表存在。"""
    with conn.cursor() as cur:
        cur.execute(CALIBRATION_TABLE_SQL)
    conn.commit()


def query_calibration_report(conn: psycopg2.extensions.connection) -> list[dict[str, Any]]:
    """统计校准表中预测 vs 实盘的偏差率与准确率分组报表。"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                COUNT(*) AS total_samples,
                COUNT(actual_pnl_pct) AS matched_samples,
                ROUND(AVG(ABS(predicted_score - COALESCE(actual_pnl_pct, 0)))::numeric, 4) AS avg_abs_deviation,
                ROUND(
                    AVG(CASE
                        WHEN actual_pnl_pct IS NOT NULL
                         AND ((predicted_prototype = 'profit' AND actual_pnl_pct > 10)
                           OR (predicted_prototype = 'swing' AND actual_pnl_pct BETWEEN -10 AND 10)
                           OR (predicted_prototype = 'loss' AND actual_pnl_pct < -10))
                        THEN 1.0 ELSE 0.0
                    END)::numeric, 4
                ) AS category_accuracy
            FROM public.stock_pnl_score_calibration
        """)
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


_CODE_CACHE: dict[str, str] = {}
_LATEST_TRADE_DATE_CACHE: dict[str, str] = {}
_WINDOW_CACHE: dict[tuple[str, str, int], tuple[str, str]] = {}
_PNL_FACTOR_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
_WINDOW_FACTOR_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_TECHNICAL_FEATURE_CACHE: dict[tuple[str, str], dict[str, Optional[float]]] = {}
_PROTOTYPE_MODEL_CACHE: Optional[dict[str, Any]] = None
_PROTOTYPE_MODEL_CACHE_VERSION = 3
_PROTOTYPE_MODEL_CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "prototype_model.json"


def _resolve_ts_code(conn: psycopg2.extensions.connection, ts_code: str) -> str:
    ts_code = str(ts_code or "").strip().upper()
    if not ts_code:
        raise ValueError("ts_code is required")
    if ts_code in _CODE_CACHE:
        return _CODE_CACHE[ts_code]
    if "." in ts_code:
        _CODE_CACHE[ts_code] = ts_code
        return ts_code

    prefix_market_map = {
        "SH": ".SH",
        "SZ": ".SZ",
        "BJ": ".BJ",
    }
    prefix = ts_code[:2]
    suffix = prefix_market_map.get(prefix)
    if suffix and ts_code[2:].isdigit():
        full = f"{ts_code[2:]}{suffix}"
        _CODE_CACHE[ts_code] = full
        return full

    base_code = ts_code.split(".", 1)[0]
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code
            FROM public.stock_basic
            WHERE split_part(ts_code, '.', 1) = %s
            ORDER BY ts_code
            LIMIT 1
            """,
            (base_code,),
        )
        row = cur.fetchone()
    if row and row[0]:
        full = str(row[0]).upper()
        _CODE_CACHE[ts_code] = full
        return full
    _CODE_CACHE[ts_code] = ts_code
    return ts_code


def _latest_trade_date(conn: psycopg2.extensions.connection, ts_code: str) -> str:
    ts_code = _resolve_ts_code(conn, ts_code)
    if ts_code in _LATEST_TRADE_DATE_CACHE:
        return _LATEST_TRADE_DATE_CACHE[ts_code]
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT trade_date::text
            FROM public.stock_daily
            WHERE ts_code = %s
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (ts_code,),
        )
        row = cur.fetchone()
    if not row or not row[0]:
        raise ValueError(f"no stock_daily data for {ts_code}")
    trade_date = str(row[0]).replace("-", "")[:8]
    _LATEST_TRADE_DATE_CACHE[ts_code] = trade_date
    return trade_date


def _window_dates(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
    lookback: int = OBSERVATION_LOOKBACK,
) -> tuple[str, str, str]:
    ts_code = _resolve_ts_code(conn, ts_code)
    key = (ts_code, trade_date, int(lookback))
    if key in _WINDOW_CACHE:
        cached_start, cached_end = _WINDOW_CACHE[key]
        mode = "backward" if cached_end <= trade_date else "forward_fallback"
        return cached_start, cached_end, mode

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT trade_date::text
            FROM public.stock_daily
            WHERE ts_code = %s
              AND trade_date <= %s
            ORDER BY trade_date DESC
            LIMIT %s
            """,
            (ts_code, trade_date, lookback),
        )
        rows = [str(r[0]).replace("-", "")[:8] for r in cur.fetchall()]

        mode = "backward"
        if not rows:
            cur.execute(
                """
                SELECT trade_date::text
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND trade_date >= %s
                ORDER BY trade_date ASC
                LIMIT %s
                """,
                (ts_code, trade_date, lookback),
            )
            rows = [str(r[0]).replace("-", "")[:8] for r in cur.fetchall()]
            mode = "forward_fallback"

    if not rows:
        raise ValueError(f"no observation window for {ts_code} @ {trade_date}")
    start_date = rows[-1]
    end_date = rows[0]
    _WINDOW_CACHE[key] = (start_date, end_date)
    return start_date, end_date, mode



def _fetch_component_factors(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
) -> dict[str, Any]:
    ts_code = _resolve_ts_code(conn, ts_code)
    trade_date = str(trade_date).replace("-", "")[:8]
    key = (ts_code, trade_date)
    if key in _PNL_FACTOR_CACHE:
        return dict(_PNL_FACTOR_CACHE[key])

    result = fetch_pnl_factor_from_db(conn, ts_code, trade_date)
    if result is None:
        result = compute_pnl_factor(conn, ts_code, trade_date)
    if result is None:
        result = fetch_pnl_factor_from_db(conn, ts_code, None)
    if result is None:
        result = {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "pnl_score": 50.0,
            "label": "neutral",
            "components": {},
            "_error": "missing pnl factor data",
        }

    _PNL_FACTOR_CACHE[key] = dict(result)
    return dict(result)


def _fetch_window_factors(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
    lookback: int,
) -> dict[str, Any]:
    ts_code = _resolve_ts_code(conn, ts_code)
    start_date, end_date, window_mode = _window_dates(conn, ts_code, trade_date, lookback)
    key = (ts_code, start_date, end_date)
    if key in _WINDOW_FACTOR_CACHE:
        cached = dict(_WINDOW_FACTOR_CACHE[key])
        cached["window_mode"] = window_mode
        return cached

    result = {
        "window_start": start_date,
        "window_end": end_date,
        "window_mode": window_mode,
        "sector_heat": get_sector_heat(conn, ts_code, start_date, end_date),
        "pattern": get_pattern(conn, ts_code, start_date, end_date),
        "volume_profile": get_volume_profile(conn, ts_code, start_date, end_date),
    }
    _WINDOW_FACTOR_CACHE[key] = dict(result)
    return dict(result)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _one_hot(value: str, categories: list[str]) -> list[float]:
    current = str(value or "")
    return [1.0 if current == item else 0.0 for item in categories]


def _pct_change(current: Optional[float], previous: Optional[float]) -> Optional[float]:
    if current is None or previous is None or abs(previous) < 1e-12:
        return None
    return (float(current) - float(previous)) / float(previous)


def _rolling_mean(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def _safe_ratio(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or denominator is None or abs(denominator) < 1e-12:
        return None
    return float(numerator) / float(denominator)


def _fetch_buy_point_technical_features(
    conn: psycopg2.extensions.connection,
    ts_code: str,
    trade_date: str,
) -> dict[str, Optional[float]]:
    """读取买入点前复权 K 线，计算技术特征。

    价格采用后复权口径：close * adj_factor / 当前样本最后一日 adj_factor。
    数据不足时按可用窗口计算；仍无法计算的字段返回 None。
    """
    ts_code = _resolve_ts_code(conn, ts_code)
    trade_date = str(trade_date).replace("-", "")[:8]
    key = (ts_code, trade_date)
    if key in _TECHNICAL_FEATURE_CACHE:
        return dict(_TECHNICAL_FEATURE_CACHE[key])

    empty = {name: None for name in TECHNICAL_FEATURE_NAMES}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.trade_date::text, d.close, d.vol, a.adj_factor
            FROM public.stock_daily d
            LEFT JOIN public.stock_adj_factor a
              ON a.ts_code = d.ts_code
             AND a.trade_date = d.trade_date
            WHERE d.ts_code = %s
              AND d.trade_date <= %s
            ORDER BY d.trade_date DESC
            LIMIT 80
            """,
            (ts_code, trade_date),
        )
        raw_rows = cur.fetchall()

    if not raw_rows:
        _TECHNICAL_FEATURE_CACHE[key] = dict(empty)
        return dict(empty)

    rows = list(reversed(raw_rows))
    latest_adj_factor = next(
        (float(row[3]) for row in reversed(rows) if row[3] is not None),
        None,
    )
    if latest_adj_factor is None or abs(latest_adj_factor) < 1e-12:
        latest_adj_factor = 1.0

    closes: list[Optional[float]] = []
    volumes: list[Optional[float]] = []
    for _date, close, vol, adj_factor in rows:
        close_value = None if close is None else float(close)
        adj_value = latest_adj_factor if adj_factor is None else float(adj_factor)
        if close_value is None:
            closes.append(None)
        else:
            closes.append(close_value * adj_value / latest_adj_factor)
        volumes.append(None if vol is None else float(vol))

    current_close = closes[-1]
    last_20_closes = [value for value in closes[-20:] if value is not None]
    last_60_closes = [value for value in closes[-60:] if value is not None]
    last_20_volumes = [value for value in volumes[-20:] if value is not None]
    current_volume = volumes[-1]

    ma20 = _rolling_mean(last_20_closes)
    ma60 = _rolling_mean(last_60_closes)
    high_20d = max(last_20_closes) if last_20_closes else None
    low_60d = min(last_60_closes) if last_60_closes else None

    rsi_14 = None
    recent_closes = [value for value in closes[-15:] if value is not None]
    if len(recent_closes) >= 2:
        gains: list[float] = []
        losses: list[float] = []
        for previous, current in zip(recent_closes, recent_closes[1:]):
            delta = current - previous
            gains.append(max(delta, 0.0))
            losses.append(max(-delta, 0.0))
        avg_gain = _rolling_mean(gains) or 0.0
        avg_loss = _rolling_mean(losses) or 0.0
        if avg_loss < 1e-12:
            rsi_14 = 100.0 if avg_gain > 1e-12 else 50.0
        else:
            rs = avg_gain / avg_loss
            rsi_14 = 100.0 - (100.0 / (1.0 + rs))

    close_5d_ago = closes[-6] if len(closes) >= 6 else None
    close_20d_ago = closes[-21] if len(closes) >= 21 else None
    volume_ma20 = _rolling_mean(last_20_volumes)

    result = {
        "close_ma20_ratio": _safe_ratio(current_close, ma20),
        "close_ma60_ratio": _safe_ratio(current_close, ma60),
        "dist_20d_high": _pct_change(current_close, high_20d),
        "dist_60d_low": _pct_change(current_close, low_60d),
        "rsi_14": rsi_14,
        "return_5d": _pct_change(current_close, close_5d_ago),
        "return_20d": _pct_change(current_close, close_20d_ago),
        "volume_ratio": _safe_ratio(current_volume, volume_ma20),
    }
    _TECHNICAL_FEATURE_CACHE[key] = dict(result)
    return result


def _build_feature_vector(
    trend_score: float,
    crowding_penalty: float,
    market_penalty: float,
    quality_bonus: float,
    sector_heat: Optional[float],
    pattern: str,
    volume_profile: str,
    technical_features: Optional[dict[str, Optional[float]]] = None,
    hold_days: Optional[float] = 20.0,
    buy_amount_ratio: Optional[float] = 0.5,
) -> list[float]:
    technical_features = technical_features or {}
    continuous = [
        float(trend_score),
        float(crowding_penalty),
        float(market_penalty),
        float(quality_bonus),
        float(sector_heat if sector_heat is not None else 0.0),
        *[
            _safe_float(technical_features.get(name), 0.0)
            for name in TECHNICAL_FEATURE_NAMES
        ],
        float(hold_days if hold_days is not None else 20.0),
        float(buy_amount_ratio if buy_amount_ratio is not None else 0.5),
    ]
    return [
        *continuous,
        *_one_hot(pattern, PATTERN_CATEGORIES),
        *_one_hot(volume_profile, VOLUME_PROFILE_CATEGORIES),
    ]


def _round_optional(value: Optional[float], digits: int = 4) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), digits)


def _feature_vector_payload(
    trend_score: float,
    crowding_penalty: float,
    market_penalty: float,
    quality_bonus: float,
    sector_heat: Optional[float],
    pattern: str,
    volume_profile: str,
    technical_features: Optional[dict[str, Optional[float]]] = None,
    hold_days: Optional[float] = 20.0,
    buy_amount_ratio: Optional[float] = 0.5,
) -> dict[str, Any]:
    technical_features = technical_features or {}
    return {
        "continuous": {
            "trend_score": round(float(trend_score), 4),
            "crowding_penalty": round(float(crowding_penalty), 4),
            "market_penalty": round(float(market_penalty), 4),
            "quality_bonus": round(float(quality_bonus), 4),
            "sector_heat": None if sector_heat is None else round(float(sector_heat), 4),
            **{
                name: _round_optional(technical_features.get(name))
                for name in TECHNICAL_FEATURE_NAMES
            },
            "hold_days": None if hold_days is None else round(float(hold_days), 2),
            "buy_amount_ratio": None if buy_amount_ratio is None else round(float(buy_amount_ratio), 6),
        },
        "categorical": {
            "pattern": str(pattern),
            "volume_profile": str(volume_profile),
        },
        "one_hot": {
            "pattern": {
                item: int(str(pattern) == item) for item in PATTERN_CATEGORIES
            },
            "volume_profile": {
                item: int(str(volume_profile) == item)
                for item in VOLUME_PROFILE_CATEGORIES
            },
        },
    }


def _euclidean_distance(left: list[float], right: list[float]) -> float:
    return sqrt(sum((a - b) ** 2 for a, b in zip(left, right)))


def _mean_vector(rows: list[list[float]]) -> list[float]:
    if not rows:
        return []
    dims = len(rows[0])
    return [sum(row[i] for row in rows) / len(rows) for i in range(dims)]


def _max_distance(vectors: list[list[float]], centroid: list[float]) -> float:
    distances = [_euclidean_distance(vector, centroid) for vector in vectors]
    max_distance = max(distances) if distances else 1.0
    return max(max_distance, 1e-9)


def _build_zscore_params(vectors: list[list[float]]) -> dict[str, dict[str, float]]:
    params: dict[str, dict[str, float]] = {}
    for index, name in enumerate(CONTINUOUS_FEATURE_NAMES):
        values = [vector[index] for vector in vectors]
        avg = sum(values) / len(values) if values else 0.0
        variance = (
            sum((value - avg) ** 2 for value in values) / len(values)
            if values
            else 0.0
        )
        std = sqrt(variance)
        if std < 1e-6:
            std = 1.0
        params[name] = {"mean": avg, "std": std}
    return params


def _apply_zscore(
    vector: list[float],
    zscore_params: dict[str, dict[str, float]],
) -> list[float]:
    normalized = list(vector)
    for index, name in enumerate(CONTINUOUS_FEATURE_NAMES):
        params = zscore_params.get(name, {})
        avg = _safe_float(params.get("mean"), 0.0)
        std = _safe_float(params.get("std"), 1.0)
        if abs(std) < 1e-6:
            std = 1.0
        normalized[index] = (float(vector[index]) - avg) / std
    return normalized


def _fetch_avg_volume_20d(
    conn: psycopg2.extensions.connection, ts_code: str, trade_date: str
) -> float:
    """查询指定日期前 20 个交易日的平均成交量。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT AVG(vol)
            FROM (
                SELECT vol
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND trade_date <= %s
                  AND vol IS NOT NULL
                ORDER BY trade_date DESC
                LIMIT 20
            ) t
            """,
            (ts_code, trade_date),
        )
        row = cur.fetchone()
    return float(row[0]) if row and row[0] is not None else 0.0


def _historical_row_to_feature_row(
    conn: psycopg2.extensions.connection,
    cycle: dict[str, Any],
) -> dict[str, Any]:
    ts_code = _resolve_ts_code(conn, str(cycle["ts_code"]))
    signal_date = str(cycle["open_date"]).replace("-", "")[:8]
    pnl_factor = _fetch_component_factors(conn, ts_code, signal_date)
    components = pnl_factor.get("components", {}) or {}

    trend_score = _safe_float(components.get("trend_score"), 0.0)
    crowding_penalty = _safe_float(components.get("crowding_penalty"), 0.0)
    market_penalty = _safe_float(components.get("market_penalty"), 0.0)
    quality_bonus = _safe_float(components.get("quality_bonus"), 0.0)
    sector_heat = (
        float(cycle["sector_heat"]) if cycle.get("sector_heat") is not None else None
    )
    pattern = str(cycle.get("pattern") or "横盘")
    volume_profile = str(cycle.get("volume_profile") or "温和放量")
    technical_features = _fetch_buy_point_technical_features(conn, ts_code, signal_date)

    # Phase 3: 计算新增特征 hold_days 和 buy_amount_ratio
    hold_days = float(cycle.get("hold_days") or 20)
    buy_amount = float(cycle.get("buy_amount") or 0)
    # 从 stock_daily 算 20 日均量作为分母
    avg_volume_20d = _fetch_avg_volume_20d(conn, ts_code, signal_date)
    buy_amount_ratio = buy_amount / (avg_volume_20d * 20) if avg_volume_20d > 0 else 0.5

    vector = _build_feature_vector(
        trend_score=trend_score,
        crowding_penalty=crowding_penalty,
        market_penalty=market_penalty,
        quality_bonus=quality_bonus,
        sector_heat=sector_heat,
        pattern=pattern,
        volume_profile=volume_profile,
        technical_features=technical_features,
        hold_days=hold_days,
        buy_amount_ratio=buy_amount_ratio,
    )
    return {
        "ts_code": ts_code,
        "signal_date": signal_date,
        "group": _historical_bucket(float(cycle["pnl_pct"])),
        "pnl_pct": float(cycle["pnl_pct"]),
        "pattern": pattern,
        "volume_profile": volume_profile,
        "sector_heat": sector_heat,
        "crowding_penalty": crowding_penalty,
        "vector": vector,
        "factor_error": pnl_factor.get("_error"),
    }


def _prototype_model_cache_key(conn: psycopg2.extensions.connection) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*), MAX(to_char(trade_date::date, 'YYYYMMDD'))
            FROM public.stock_trades
            WHERE trade_type = '卖出'
            """
        )
        row = cur.fetchone() or (0, None)
    return {
        "version": _PROTOTYPE_MODEL_CACHE_VERSION,
        "sell_trade_count": int(row[0] or 0),
        "max_sell_trade_date": str(row[1] or ""),
    }


def _count_persisted_cycles(conn: psycopg2.extensions.connection) -> int:
    """统计 stock_position_cycles 表中的记录数（表不存在则返回 0）。"""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM public.stock_position_cycles")
            row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:
        # 表尚未创建时容错返回 0
        return 0


def _count_prototype_cycles(conn: psycopg2.extensions.connection) -> int:
    """从缓存模型读取 increment_count，fallback 到 sample_size。"""
    cache_key = _prototype_model_cache_key(conn)
    cached = _load_prototype_model_from_disk(cache_key)
    if cached:
        return int(cached.get("increment_count", cached.get("sample_size", 0)))
    return 0


def _load_prototype_model_from_disk(cache_key: dict[str, Any]) -> Optional[dict[str, Any]]:
    if not _PROTOTYPE_MODEL_CACHE_PATH.exists():
        return None

    try:
        payload = json.loads(_PROTOTYPE_MODEL_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None
    if payload.get("cache_key") != cache_key:
        return None

    model = payload.get("model")
    if not isinstance(model, dict):
        return None
    return model


def _save_prototype_model_to_disk(cache_key: dict[str, Any], model: dict[str, Any]) -> None:
    _PROTOTYPE_MODEL_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = _PROTOTYPE_MODEL_CACHE_PATH.with_suffix(".tmp")
    payload = {
        "cache_key": cache_key,
        "model": model,
    }
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(_PROTOTYPE_MODEL_CACHE_PATH)


def _welford_update(
    existing_mean: float, existing_var: float, existing_count: int, new_value: float
) -> tuple[float, float, int]:
    """Welford 在线均值/方差更新。返回 (new_mean, new_var, new_count)"""
    count = existing_count + 1
    delta = new_value - existing_mean
    new_mean = existing_mean + delta / count
    delta2 = new_value - new_mean
    new_var = existing_var + delta * delta2
    return new_mean, new_var, count


def _fetch_unprocessed_cycles(
    conn: psycopg2.extensions.connection, processed_count: int
) -> list[dict[str, Any]]:
    """获取已持久化但尚未增量吸收的 cycle。"""
    all_cycles = _iter_persisted_cycles(conn)
    if len(all_cycles) <= processed_count:
        return []
    return all_cycles[processed_count:]


def _incremental_update_prototype(
    conn: psycopg2.extensions.connection,
    new_cycle: dict[str, Any],
    model: dict[str, Any],
) -> None:
    """用一条新 cycle 增量更新原型模型（Welford 在线算法）。"""
    import traceback
    try:
        # 1. 计算新 cycle 的 feature vector
        feature_row = _historical_row_to_feature_row(conn, new_cycle)
        if feature_row.get("factor_error"):
            return  # 因子缺失的数据跳过

        vector = feature_row["vector"]
        group = feature_row["group"]

        # 2. 应用 zscore 参数
        normalized_vector = _apply_zscore(vector, model.get("zscore_params", {}))

        # 3. 检查分组是否存在
        if group not in model["centroids"]:
            return

        # 4. Welford 更新 centroid
        existing_centroid = model["centroids"][group]
        existing_count = model["group_counts"][group]

        for i in range(len(existing_centroid)):
            new_mean, _, _ = _welford_update(
                existing_centroid[i],
                0,  # var 不追踪
                existing_count,
                normalized_vector[i],
            )
            model["centroids"][group][i] = new_mean

        # 5. 更新 max_distance（取 max(现有, 新距离)）
        dist = _euclidean_distance(normalized_vector, model["centroids"][group])
        model["max_distances"][group] = max(model["max_distances"][group], dist)

        # 6. 更新 group_counts + increment_count
        model["group_counts"][group] = existing_count + 1
        model["sample_size"] = model.get("sample_size", 0) + 1
        model["increment_count"] = model.get("increment_count", 0) + 1

    except Exception:
        # 容错：增量更新失败不影响评分主流程
        warnings.warn(f"[incremental_update] failed for {new_cycle.get('ts_code')}: {traceback.format_exc()}")


def _full_rebuild_prototype(
    conn: psycopg2.extensions.connection, cache_key: dict[str, Any]
) -> dict[str, Any]:
    """全量重建原型模型。

    优先从 stock_position_cycles 读取持久化周期；若资料不足 10 笔或分组不完整，
    回退到 FIFO 遍历 stock_trades 以兼容到全量迁移中间的过渡期。
    """
    global _PROTOTYPE_MODEL_CACHE

    cycles = _iter_persisted_cycles(conn)
    # 检查分组完整性：至少需要 profit / swing / loss 三个组各有数据
    pnl_pcts = [float(c.get("pnl_pct") or 0) for c in cycles]
    has_profit = any(p > 10 for p in pnl_pcts)
    has_loss = any(p < -10 for p in pnl_pcts)
    has_swing = any(-10 <= p <= 10 for p in pnl_pcts)

    if len(cycles) < 10 or not (has_profit and has_loss and has_swing):
        # 过渡期：持久化表数据不足，回退到 FIFO 遍历
        old_cycles = _iter_historical_cycles(conn)
        if old_cycles:
            cycles = old_cycles
            # 同时在持久化表中补齐尚未写入的数据（幂等 upsert）
            for cycle in old_cycles:
                try:
                    from skills.SupremeFormless.modules.operations.position_cycle_analyzer import (
                        save_position_cycle as _save_cycle,
                    )
                    _save_cycle(conn, cycle)
                except Exception:
                    pass

    feature_rows = [_historical_row_to_feature_row(conn, cycle) for cycle in cycles]

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in feature_rows:
        grouped[row["group"]].append(row)

    all_vectors = [row["vector"] for row in feature_rows]
    zscore_params = _build_zscore_params(all_vectors)
    for row in feature_rows:
        row["normalized_vector"] = _apply_zscore(row["vector"], zscore_params)

    centroids: dict[str, list[float]] = {}
    max_distances: dict[str, float] = {}
    degraded_rows = 0
    for row in feature_rows:
        if row.get("factor_error"):
            degraded_rows += 1

    for group_name in ("profit", "swing", "loss"):
        rows = grouped[group_name]
        if not rows:
            raise ValueError(f"historical group {group_name} is empty")
        vectors = [row["normalized_vector"] for row in rows]
        centroid = _mean_vector(vectors)
        centroids[group_name] = centroid
        max_distances[group_name] = _max_distance(vectors, centroid)

    from datetime import datetime
    _PROTOTYPE_MODEL_CACHE = {
        "sample_size": len(feature_rows),
        # 全量重建后 increment_count = sample_size，后续增量更新从实际已处理量继续
        "increment_count": len(feature_rows),
        "last_full_rebuild_date": datetime.now().strftime("%Y%m%d"),
        "group_counts": {group: len(rows) for group, rows in grouped.items()},
        "centroids": centroids,
        "max_distances": max_distances,
        "zscore_params": zscore_params,
        "degraded_rows": degraded_rows,
        "feature_schema": {
            "continuous": list(CONTINUOUS_FEATURE_NAMES),
            "continuous_count": CONTINUOUS_FEATURE_COUNT,
            "technical_features": list(TECHNICAL_FEATURE_NAMES),
            "pattern_categories": list(PATTERN_CATEGORIES),
            "volume_profile_categories": list(VOLUME_PROFILE_CATEGORIES),
        },
        "note": "centroid 与 max_distances 均基于连续特征 z-score 标准化后的特征空间计算；支持 Welford 增量更新，满 20 笔自动全量重建。",
    }
    _save_prototype_model_to_disk(cache_key, _PROTOTYPE_MODEL_CACHE)
    return _PROTOTYPE_MODEL_CACHE


def _build_prototype_model(conn: psycopg2.extensions.connection) -> dict[str, Any]:
    """构建/加载原型模型，支持增量更新与全量重建阈值触发。"""
    global _PROTOTYPE_MODEL_CACHE
    if _PROTOTYPE_MODEL_CACHE is not None:
        return _PROTOTYPE_MODEL_CACHE

    cache_key = _prototype_model_cache_key(conn)

    # 检查是否需要全量重建（version 升级或增量达阈值）
    persistence_cycle_count = _count_persisted_cycles(conn)
    cached_model = _load_prototype_model_from_disk(cache_key)

    if cached_model is not None:
        model_cycle_count = int(cached_model.get("increment_count", cached_model.get("sample_size", 0)))
        # 增量达 20 笔阈值触发全量重建
        if persistence_cycle_count - model_cycle_count >= 20:
            print(f"[prototype] 增量达 {persistence_cycle_count - model_cycle_count} 笔，触发全量重建")
            _PROTOTYPE_MODEL_CACHE = _full_rebuild_prototype(conn, cache_key)
            return _PROTOTYPE_MODEL_CACHE

        # 增量吸收新 cycle
        new_cycles = _fetch_unprocessed_cycles(conn, model_cycle_count)
        if new_cycles:
            print(f"[prototype] 增量吸收 {len(new_cycles)} 笔新 cycle")
            for cycle in new_cycles:
                _incremental_update_prototype(conn, cycle, cached_model)
            # 更新缓存时使用修正后的 cache_key（increment_count 已变）
            _save_prototype_model_to_disk(cache_key, cached_model)

        _PROTOTYPE_MODEL_CACHE = cached_model
        return _PROTOTYPE_MODEL_CACHE

    # 无缓存 → 全量重建
    _PROTOTYPE_MODEL_CACHE = _full_rebuild_prototype(conn, cache_key)
    return _PROTOTYPE_MODEL_CACHE


def _prototype_interval_scores(
    vector: list[float],
    prototype_model: dict[str, Any],
) -> dict[str, dict[str, float]]:
    """按三原型距离映射三个候选分数区间。

    这里严格遵循业务公式：
    - profit_score = 100 - (dist_profit / max_dist_profit) * 30
    - swing_score = 70 - (dist_swing / max_dist_swing) * 40
    - loss_score = 30 - (dist_loss / max_dist_loss) * 30

    解释：离对应 centroid 越近，分数越高；离得越远，分数越低。
    """
    centroids = prototype_model["centroids"]
    max_distances = prototype_model["max_distances"]

    dist_profit = _euclidean_distance(vector, centroids["profit"])
    dist_swing = _euclidean_distance(vector, centroids["swing"])
    dist_loss = _euclidean_distance(vector, centroids["loss"])

    profit_score = min(100.0, 100.0 - (dist_profit / max_distances["profit"]) * 30.0)
    swing_score = min(70.0, 70.0 - (dist_swing / max_distances["swing"]) * 40.0)
    loss_score = max(0.0, min(30.0, 30.0 - (dist_loss / max_distances["loss"]) * 30.0))

    return {
        "profit": {
            "distance": round(dist_profit, 6),
            "max_distance": round(max_distances["profit"], 6),
            "normalized_distance": round(dist_profit / max_distances["profit"], 6),
            "score": round(profit_score, 4),
        },
        "swing": {
            "distance": round(dist_swing, 6),
            "max_distance": round(max_distances["swing"], 6),
            "normalized_distance": round(dist_swing / max_distances["swing"], 6),
            "score": round(swing_score, 4),
        },
        "loss": {
            "distance": round(dist_loss, 6),
            "max_distance": round(max_distances["loss"], 6),
            "normalized_distance": round(dist_loss / max_distances["loss"], 6),
            "score": round(loss_score, 4),
        },
    }


def _select_best_group(interval_scores: dict[str, dict[str, float]]) -> str:
    """按绝对欧氏距离选择最近原型。

    注意不要用 normalized_distance 做最终归属判定。
    各组 max_distance 差异很大时，归一化会系统性偏向样本分布最宽的组，
    从而把大量样本错分到同一组。
    """
    return min(
        interval_scores.items(),
        key=lambda item: (item[1]["distance"], item[1]["normalized_distance"], item[0]),
    )[0]


def _hard_avoid_flags(
    pattern: str,
    sector_heat: Optional[float],
    crowding_penalty: float,
) -> tuple[list[str], bool]:
    flags: list[str] = []
    forced_loss = False

    if pattern == "趋势下跌":
        flags.append("pattern == 趋势下跌：强制归入亏损区间")
        forced_loss = True

    if (
        sector_heat is not None
        and sector_heat <= LOSS_HARD_AVOID_SECTOR_HEAT
        and crowding_penalty >= LOSS_HARD_AVOID_CROWDING
    ):
        flags.append("sector_heat <= -1.7 且 crowding_penalty >= 0.837：强制归入亏损区间")
        forced_loss = True

    return flags, forced_loss


def _score_level(score: float) -> str:
    if score >= 70:
        return "盈利型"
    if score >= 50:
        return "震荡偏盈"
    if score >= 30:
        return "震荡偏亏"
    return "亏损型"


def _build_unavailable_detail(
    ts_code: str,
    trade_date: Optional[str],
    reason: str,
) -> dict[str, Any]:
    return {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "score": None,
        "level": None,
        "operable": False,
        "reason": reason,
        "note": "缺少必要因子数据，无法计算原型相似度分数。",
    }


def calc_pnl_score_detail(
    ts_code: str,
    trade_date: Optional[str] = None,
    lookback: int = OBSERVATION_LOOKBACK,
    conn: Optional[psycopg2.extensions.connection] = None,
) -> dict[str, Any]:
    """返回结构化明细。若缺少必要因子数据，则 score / level 返回 None。"""
    owned_conn = conn is None
    conn = conn or get_conn()
    try:
        full_ts_code = _resolve_ts_code(conn, ts_code)
        effective_trade_date = trade_date or _latest_trade_date(conn, full_ts_code)
        effective_trade_date = str(effective_trade_date).replace("-", "")[:8]

        try:
            pnl_factor = _fetch_component_factors(conn, full_ts_code, effective_trade_date)
            window = _fetch_window_factors(conn, full_ts_code, effective_trade_date, lookback)
            prototype_model = _build_prototype_model(conn)
        except Exception as exc:  # pragma: no cover - 以运行时容错为主
            return _build_unavailable_detail(full_ts_code, effective_trade_date, str(exc))

        if pnl_factor.get("_error"):
            return _build_unavailable_detail(
                full_ts_code,
                effective_trade_date,
                f"pnl factor unavailable: {pnl_factor.get('_error')}",
            )

        components = pnl_factor.get("components", {}) or {}
        required_fields = [
            "trend_score",
            "crowding_penalty",
            "market_penalty",
            "quality_bonus",
        ]
        missing_fields = [name for name in required_fields if name not in components]
        if missing_fields:
            return _build_unavailable_detail(
                full_ts_code,
                effective_trade_date,
                f"missing component fields: {', '.join(missing_fields)}",
            )

        if window.get("sector_heat") is None:
            return _build_unavailable_detail(
                full_ts_code,
                effective_trade_date,
                "missing sector_heat in observation window",
            )

        trend_score = _safe_float(components.get("trend_score"), 0.0)
        crowding_penalty = _safe_float(components.get("crowding_penalty"), 0.0)
        market_penalty = _safe_float(components.get("market_penalty"), 0.0)
        quality_bonus = _safe_float(components.get("quality_bonus"), 0.0)
        sector_heat = float(window["sector_heat"])
        pattern = str(window.get("pattern") or "横盘")
        volume_profile = str(window.get("volume_profile") or "温和放量")
        technical_features = _fetch_buy_point_technical_features(
            conn,
            full_ts_code,
            effective_trade_date,
        )

        vector = _build_feature_vector(
            trend_score=trend_score,
            crowding_penalty=crowding_penalty,
            market_penalty=market_penalty,
            quality_bonus=quality_bonus,
            sector_heat=sector_heat,
            pattern=pattern,
            volume_profile=volume_profile,
            technical_features=technical_features,
            # 实时评分没有历史 cycle，hold_days 和 buy_amount_ratio 使用默认值
            hold_days=20.0,
            buy_amount_ratio=0.5,
        )
        normalized_vector = _apply_zscore(vector, prototype_model.get("zscore_params", {}))
        feature_payload = _feature_vector_payload(
            trend_score=trend_score,
            crowding_penalty=crowding_penalty,
            market_penalty=market_penalty,
            quality_bonus=quality_bonus,
            sector_heat=sector_heat,
            pattern=pattern,
            volume_profile=volume_profile,
            technical_features=technical_features,
            hold_days=20.0,
            buy_amount_ratio=0.5,
        )

        interval_scores = _prototype_interval_scores(normalized_vector, prototype_model)
        hard_avoid_reasons, forced_loss = _hard_avoid_flags(
            pattern=pattern,
            sector_heat=sector_heat,
            crowding_penalty=crowding_penalty,
        )

        best_group = _select_best_group(interval_scores)
        final_score = (
            float(interval_scores["loss"]["score"])
            if forced_loss
            else float(interval_scores[best_group]["score"])
        )
        final_score = round(max(0.0, min(100.0, final_score)), 1)
        level = _score_level(final_score)
        final_group = "loss" if forced_loss else best_group

        # Phase 4: 写入校准记录
        _ensure_calibration_table(conn)
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO public.stock_pnl_score_calibration
                    (ts_code, trade_date, predicted_score, predicted_level, predicted_prototype)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (ts_code, trade_date) DO NOTHING
            """, (full_ts_code, effective_trade_date, final_score, level, final_group))
        conn.commit()

        return {
            "ts_code": full_ts_code,
            "trade_date": effective_trade_date,
            "score": final_score,
            "level": level,
            "operable": level != "亏损型",
            "reason": None,
            "observation_window": {
                "lookback": lookback,
                "window_start": window["window_start"],
                "window_end": window["window_end"],
                "window_mode": window.get("window_mode", "backward"),
            },
            "feature_vector": feature_payload,
            "prototype_summary": {
                "sample_size": prototype_model["sample_size"],
                "group_counts": prototype_model["group_counts"],
                "degraded_rows": prototype_model["degraded_rows"],
                "feature_schema": prototype_model["feature_schema"],
                "zscore_params": prototype_model.get("zscore_params", {}),
            },
            "prototype_commentary": {
                "logic": "先对 13 个连续特征做 z-score 标准化，再计算到盈利/震荡/亏损三原型的欧氏距离，并分别映射到 70-100 / 30-70 / 0-30 区间；默认按标准化空间里的绝对欧氏距离最小确定归属；normalized_distance 仅用于诊断，不参与最终分组；若命中硬性回避，则强制落入亏损区间。",
                "loss_interval_note": "亏损区间同样按‘离亏损原型越近，分越高’计算：loss_score = 30 - (dist_loss / max_dist_loss) * 30。",
                "zscore_note": "centroid 与 max_distance 均基于标准化后的特征空间，sector_heat、RSI 等不同量纲特征对距离贡献被均衡。",
            },
            "distance_breakdown": {
                "dist_profit": interval_scores["profit"]["distance"],
                "dist_swing": interval_scores["swing"]["distance"],
                "dist_loss": interval_scores["loss"]["distance"],
            },
            "interval_scores": {
                "profit_score": round(float(interval_scores["profit"]["score"]), 1),
                "swing_score": round(float(interval_scores["swing"]["score"]), 1),
                "loss_score": round(float(interval_scores["loss"]["score"]), 1),
            },
            "decision": {
                "best_group_without_override": best_group,
                "final_group": final_group,
                "forced_loss": forced_loss,
                "hard_avoid_reasons": hard_avoid_reasons,
            },
            "source_factor": {
                "pnl_factor_score": pnl_factor.get("pnl_score"),
                "pnl_factor_label": pnl_factor.get("label"),
                "raw_components": components,
                "window_pattern": pattern,
                "window_volume_profile": volume_profile,
                "window_sector_heat": sector_heat,
            },
        }
    finally:
        if owned_conn:
            put_conn(conn)


def validate_with_backtest() -> dict[str, Any]:
    """使用回望模块验证盈亏评分与后续 1 日收益的 IC 与分档胜率。"""
    from skills.SupremeFormless.scoring.backtest_feedback import (
        get_score_optimization_suggestions,
        validate_score_ic,
        validate_score_quantile,
    )

    score_table = "public.stock_pnl_score_daily"
    score_col = "score"
    horizon_days = 1
    ic = validate_score_ic(score_table, score_col, days=horizon_days)
    quantile = validate_score_quantile(score_table, score_col, days=horizon_days)
    suggestions = get_score_optimization_suggestions(score_table, score_col, days=horizon_days)
    high_bins = [item for item in quantile.get("bins", []) if str(item.get("range", "")).startswith(("80", "90", ">"))]
    avg_high_win_rate = None
    if high_bins:
        avg_high_win_rate = sum(float(item.get("win_rate") or 0.0) for item in high_bins) / len(high_bins)
        if avg_high_win_rate < 0.5:
            suggestions.append("高盈亏分档胜率低于 50%，建议提高亏损原型硬回避惩罚或复核特征归一化")
    return {
        "score": "pnl",
        "score_table": score_table,
        "score_col": score_col,
        "horizon_days": horizon_days,
        "ic": ic,
        "quantile": quantile,
        "discrimination": {"avg_high_bin_win_rate": avg_high_win_rate},
        "suggestions": suggestions,
    }


_DEPRECATED_VALIDATE_BACKTEST = validate_with_backtest


def calc_pnl_score(
    ts_code: str,
    trade_date: Optional[str] = None,
    lookback: int = OBSERVATION_LOOKBACK,
    conn: Optional[psycopg2.extensions.connection] = None,
) -> tuple[Optional[float], Optional[str], dict[str, Any]]:
    """对外主接口：返回 (score, level, detail_dict)。"""
    detail = calc_pnl_score_detail(ts_code, trade_date=trade_date, lookback=lookback, conn=conn)
    if detail.get("score") is None:
        return None, None, detail
    return float(detail["score"]), str(detail["level"]), detail


def _iter_persisted_cycles(conn: psycopg2.extensions.connection) -> list[dict[str, Any]]:
    """直接从 stock_position_cycles 读出所有闭仓周期，代替 FIFO 遍历。"""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ts_code, name, open_date, close_date, lot_seq,
                   hold_days, buy_quantity, sell_quantity,
                   buy_amount, sell_amount, pnl_pct, pnl_category,
                   market_label, sector_heat, pattern, volume_profile,
                   source_buy_id, source_sell_id, uncertain_match
            FROM public.stock_position_cycles
            ORDER BY ts_code, open_date, close_date, lot_seq
        """)
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def _iter_historical_cycles(
    conn: psycopg2.extensions.connection,
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT to_char(trade_date::date, 'YYYYMMDD') AS d
            FROM public.stock_trades
            WHERE trade_type = '卖出'
            ORDER BY d
            """
        )
        dates = [str(row[0]) for row in cur.fetchall()]

    rows: list[dict[str, Any]] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for trade_date in dates:
            for cycle in detect_closed_cycles(conn, trade_date):
                rows.append(analyze_cycle(conn, cycle))
    return rows


def _historical_bucket(pnl_pct: float) -> str:
    if pnl_pct > 10:
        return "profit"
    if pnl_pct < -10:
        return "loss"
    return "swing"


def evaluate_historical_cycles(
    lookback: int = OBSERVATION_LOOKBACK,
) -> dict[str, Any]:
    """对 444 个历史已了结批次做原型相似度验证。"""
    conn = get_conn()
    try:
        prototype_model = _build_prototype_model(conn)
        cycles = _iter_historical_cycles(conn)
        scored_rows: list[dict[str, Any]] = []
        unavailable_rows: list[dict[str, Any]] = []

        for cycle in cycles:
            signal_date = str(cycle["open_date"]).replace("-", "")[:8]
            hold_days = max(5, min(20, int(cycle.get("hold_days") or lookback)))
            score, level, detail = calc_pnl_score(
                str(cycle["ts_code"]),
                trade_date=signal_date,
                lookback=hold_days,
            )
            if score is None:
                unavailable_rows.append(
                    {
                        "ts_code": str(cycle["ts_code"]),
                        "signal_date": signal_date,
                        "reason": detail.get("reason"),
                    }
                )
                continue

            pnl_pct = float(cycle["pnl_pct"])
            scored_rows.append(
                {
                    "ts_code": str(cycle["ts_code"]),
                    "signal_date": signal_date,
                    "score": float(score),
                    "level": str(level),
                    "pnl_pct": pnl_pct,
                    "group": _historical_bucket(pnl_pct),
                    "hold_days": int(cycle.get("hold_days") or 0),
                    "loss_score": float(detail["interval_scores"]["loss_score"]),
                    "dist_loss": float(detail["distance_breakdown"]["dist_loss"]),
                    "forced_loss": bool(detail["decision"]["forced_loss"]),
                }
            )

        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in scored_rows:
            grouped[row["group"]].append(row)

        averages = {
            key: round(mean(item["score"] for item in rows), 2)
            for key, rows in grouped.items()
            if rows
        }

        loss_rows = grouped.get("loss", [])
        validation_passed = (
            averages.get("profit", 0) > averages.get("swing", 0) > averages.get("loss", 0)
        )
        loss_boundary_check = None
        if loss_rows:
            # 新模型下，loss_score 与 dist_loss 单调反向：越接近亏损原型，亏损区间分越高。
            closest_loss_row = min(loss_rows, key=lambda item: item["dist_loss"])
            loss_boundary_check = {
                "passed": abs(closest_loss_row["loss_score"] - 30.0) < 1e-6,
                "boundary_row": {
                    "ts_code": closest_loss_row["ts_code"],
                    "signal_date": closest_loss_row["signal_date"],
                    "pnl_pct": closest_loss_row["pnl_pct"],
                    "score": closest_loss_row["score"],
                    "loss_score": closest_loss_row["loss_score"],
                    "dist_loss": closest_loss_row["dist_loss"],
                },
                "note": "loss_score 与 dist_loss 单调反向，因此亏损区间上限应对应最接近亏损原型的样本。",
            }

        return {
            "sample_size": len(scored_rows),
            "prototype_summary": {
                "sample_size": prototype_model["sample_size"],
                "group_counts": prototype_model["group_counts"],
                "degraded_rows": prototype_model["degraded_rows"],
            },
            "group_counts": {k: len(v) for k, v in grouped.items()},
            "average_score_by_group": averages,
            "validation_passed": validation_passed,
            "loss_boundary_check": loss_boundary_check,
            "unavailable_rows": unavailable_rows[:10],
            "note": "目标验收条件：盈利组平均分 > 震荡组 > 亏损组；calc_pnl_score('300723.SZ') 可正常运行。",
        }
    finally:
        put_conn(conn)


if __name__ == "__main__":
    import json

    score, level, detail = calc_pnl_score("300723.SZ")
    print(json.dumps({"score": score, "level": level, "detail": detail}, ensure_ascii=False, indent=2))
    print(json.dumps(evaluate_historical_cycles(), ensure_ascii=False, indent=2))
