#!/usr/bin/env python3
"""Daily 09:30 simulated buy executor."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from collections import Counter, defaultdict

from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
from skills.SupremeFormless.qmt.sim_trader import QMTSimTrader
from skills.SupremeFormless.qmt.strategies.buy_strategy import BuyStrategy
from skills.SupremeFormless.qmt.strategies.capital_management import CapitalManagement

logger = logging.getLogger(__name__)

INDEX_CODES = ("000001.SH", "000300.SH")

# ============ P2-1: 四来源候选接入 ============

# 每个来源的权重（影响排序时的优先级，数值越大越优先）
SOURCE_WEIGHTS = {
    "pool_pending": 1.0,      # 实盘股票池 pending/waiting
    "score_gate": 0.9,         # 评分达标股
    "hot_topic": 0.8,          # 概念主题热门股
    "learning_insight": 0.7,   # 学习报告可落地方向
}

# 各来源 hard gate 配置
HARD_GATES: dict[str, dict[str, float]] = {
    "pool_pending": {
        "trend_score_min": 75.0,
        "pnl_score_min": 75.0,
        "bias_pct_max": 5.0,
        "vol_ratio_min": 1.0,
    },
    "score_gate": {
        "trend_score_min": 80.0,
        "pnl_score_min": 80.0,
        "bias_pct_max": 5.0,
        "vol_ratio_min": 1.0,
    },
    "hot_topic": {
        "trend_score_min": 70.0,
        "pnl_score_min": 70.0,
        "bias_pct_max": 6.0,
        "vol_ratio_min": 1.0,
    },
    "learning_insight": {
        "trend_score_min": 75.0,
        "pnl_score_min": 70.0,
        "bias_pct_max": 5.0,
        "vol_ratio_min": 1.0,
    },
}

DEFAULT_TREND_SCORE = 75.0
DEFAULT_PNL_SCORE = 75.0
DEFAULT_VOL_RATIO = 1.0
SCORE_GATE_LIMIT = 20


def _passes_hard_gates(
    stock: dict[str, Any],
    source: str,
) -> bool:
    """Check if a stock passes the hard gates for its source.

    Returns True only when all gates pass (or source has no configured gates).
    """
    gates = HARD_GATES.get(source, {})
    if not gates:
        return True

    ts_code = str(stock.get("ts_code", ""))
    trend_score = _safe_float(stock.get("trend_score"), 0.0) or 0.0
    pnl_score = _safe_float(stock.get("pnl_score"), 0.0) or 0.0
    bias_pct = abs(_safe_float(stock.get("bias_pct"), 0.0) or 0.0)
    vol_ratio = _safe_float(stock.get("vol_ratio"), 0.0) or 0.0

    trend_min = gates.get("trend_score_min", 0.0)
    pnl_min = gates.get("pnl_score_min", 0.0)
    bias_max = gates.get("bias_pct_max", 100.0)
    vol_min = gates.get("vol_ratio_min", 0.0)

    if trend_min > 0 and trend_score < trend_min:
        logger.debug("hard gate 未通过 %s[%s]: trend=%.1f < %.1f", ts_code, source, trend_score, trend_min)
        return False
    if pnl_min > 0 and pnl_score < pnl_min:
        logger.debug("hard gate 未通过 %s[%s]: pnl=%.1f < %.1f", ts_code, source, pnl_score, pnl_min)
        return False
    if bias_max < 100 and bias_pct > bias_max:
        logger.debug("hard gate 未通过 %s[%s]: bias=%.1f%% > %.1f%%", ts_code, source, bias_pct, bias_max)
        return False
    if vol_min > 0 and vol_ratio < vol_min:
        logger.debug("hard gate 未通过 %s[%s]: vol=%.2f < %.2f", ts_code, source, vol_ratio, vol_min)
        return False

    return True


def _hard_gate_failure_reason(stock: dict[str, Any], source: str) -> str | None:
    gates = HARD_GATES.get(source, {})
    if not gates:
        return None

    trend_score = _safe_float(stock.get("trend_score"), 0.0) or 0.0
    pnl_score = _safe_float(stock.get("pnl_score"), 0.0) or 0.0
    bias_pct = abs(_safe_float(stock.get("bias_pct"), 0.0) or 0.0)
    vol_ratio = _safe_float(stock.get("vol_ratio"), 0.0) or 0.0

    trend_min = gates.get("trend_score_min", 0.0)
    pnl_min = gates.get("pnl_score_min", 0.0)
    bias_max = gates.get("bias_pct_max", 100.0)
    vol_min = gates.get("vol_ratio_min", 0.0)

    if trend_min > 0 and trend_score < trend_min:
        return "trend_score"
    if pnl_min > 0 and pnl_score < pnl_min:
        return "pnl_score"
    if bias_max < 100 and bias_pct > bias_max:
        return "bias_pct"
    if vol_min > 0 and vol_ratio < vol_min:
        return "vol_ratio"
    return None


def _format_failure_counts(failure_counts: dict[str, Counter[str]]) -> str:
    parts: list[str] = []
    for source in sorted(failure_counts):
        reason_counts = failure_counts[source]
        if not reason_counts:
            continue
        reasons = ", ".join(f"{reason}={count}" for reason, count in sorted(reason_counts.items()))
        parts.append(f"{source}({reasons})")
    return "; ".join(parts) if parts else "无 hard gate 拦截明细"


def build_candidate_pool(
    pool_stocks: list[dict[str, Any]],
    hot_topic_stocks: list[dict[str, Any]],
    learning_matched_stocks: list[dict[str, Any]],
    held_codes: set[str],
    score_gate_stocks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Collect buy candidates from four sources with source weights and hard gates.

    P2-1: Each source has:
      - source: str 标识来源
      - source_weight: float 权重（影响排序优先级）
      - hard gate（趋势分/PnL分/bias/量能）

    Final sorting uses trend_score + pnl_score.

    Args:
        pool_stocks: 实盘股票池中 pending/waiting 的候选
        hot_topic_stocks: 概念主题热门股
        learning_matched_stocks: 学习报告匹配的个股
        held_codes: 已持仓的 ts_code 集合
        score_gate_stocks: 推荐池评分达标候选；None 时沿用旧行为从 pool_stocks 派生

    Returns:
        List of candidate dicts, each with _source, _source_weight, _combined_score.
    """
    candidates: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    failure_counts: dict[str, Counter[str]] = defaultdict(Counter)
    input_counts: Counter[str] = Counter()

    def append_candidate(stock: dict[str, Any], source: str) -> None:
        input_counts[source] += 1
        ts_code = str(stock.get("ts_code", "")).strip().upper()
        if not ts_code or ts_code in seen_codes or ts_code in held_codes:
            return
        failure_reason = _hard_gate_failure_reason(stock, source)
        if failure_reason:
            failure_counts[source][failure_reason] += 1
            _passes_hard_gates(stock, source)
            return
        trend = _safe_float(stock.get("trend_score"), 0.0) or 0.0
        pnl = _safe_float(stock.get("pnl_score"), 0.0) or 0.0
        seen_codes.add(ts_code)
        source_weight = SOURCE_WEIGHTS.get(source, 0.5)
        candidates.append({
            **stock,
            "_source": source,
            "_source_weight": source_weight,
            "_combined_score": trend + pnl,
        })

    # 来源1: 实盘股票池中 pending/waiting 股票
    for stock in pool_stocks:
        status = str(stock.get("status", ""))
        if status not in ("pending", "waiting"):
            continue
        append_candidate(stock, "pool_pending")

    # 来源2: 评分达标股
    score_source_stocks = pool_stocks if score_gate_stocks is None else score_gate_stocks
    for stock in score_source_stocks:
        append_candidate(stock, "score_gate")

    # 来源3: 概念主题热门股
    for stock in hot_topic_stocks:
        append_candidate(stock, "hot_topic")

    # 来源4: 学习报告可落地方向
    for stock in learning_matched_stocks:
        append_candidate(stock, "learning_insight")

    # 按 trend_score + pnl_score 降序排列
    candidates.sort(key=lambda c: c.get("_combined_score", 0.0), reverse=True)

    logger.info(
        "候选池收集完毕: 共 %d 只 (pending=%d, score=%d, topic=%d, learning=%d)",
        len(candidates),
        sum(1 for c in candidates if c["_source"] == "pool_pending"),
        sum(1 for c in candidates if c["_source"] == "score_gate"),
        sum(1 for c in candidates if c["_source"] == "hot_topic"),
        sum(1 for c in candidates if c["_source"] == "learning_insight"),
    )
    if candidates:
        blocked_total = sum(sum(counter.values()) for counter in failure_counts.values())
        if blocked_total:
            logger.info("hard gate 拦截明细: %s", _format_failure_counts(failure_counts))
    elif sum(input_counts.values()) > 0:
        logger.warning(
            "候选池经过 hard gate 后为空: input=%s; failures=%s",
            dict(input_counts),
            _format_failure_counts(failure_counts),
        )
    return candidates


def _safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _to_compact_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    normalized = str(value).strip().replace("-", "")
    if len(normalized) >= 8 and normalized[:8].isdigit():
        return normalized[:8]
    return None


def _fetch_table_columns(cur, schema: str, table: str) -> set[str]:
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        """,
        (schema, table),
    )
    return {str(row["column_name"]) for row in cur.fetchall()}


def _resolve_stock_score_expr(
    score_columns: set[str],
    alias: str,
    candidates: tuple[str, ...],
) -> str:
    """Build a score column expression from existing columns with fallback order."""
    for candidate in candidates:
        if candidate in score_columns:
            return f"ss.{candidate}::float AS {alias}"
    return f"NULL::float AS {alias}"


def _resolve_score_select(
    score_columns: set[str],
    table_alias: str,
    alias: str,
    candidates: tuple[str, ...],
) -> str:
    """Build a score select expression for a concrete SQL table alias."""
    for candidate in candidates:
        if candidate in score_columns:
            return f"{table_alias}.{candidate}::float AS {alias}"
    return f"NULL::float AS {alias}"


def _table_exists(cur, schema: str, table: str) -> bool:
    identifier = f"{schema}.{table}" if schema else table
    cur.execute("SELECT to_regclass(%s) AS table_name", (identifier,))
    row = cur.fetchone()
    return bool(row and row["table_name"] is not None)


def _resolve_stock_score_table(cur) -> str | None:
    if _table_exists(cur, "sf", "stock_score"):
        return "sf.stock_score"
    if _table_exists(cur, "public", "stock_score"):
        return "public.stock_score"
    return None


def _latest_order_clause(table_alias: str, columns: set[str]) -> str:
    order_cols: list[str] = []
    if "trade_date" in columns:
        order_cols.append(f"{table_alias}.trade_date DESC NULLS LAST")
    for column in ("updated_at", "created_at"):
        if column in columns:
            order_cols.append(f"{table_alias}.{column} DESC NULLS LAST")
    return ", ".join(order_cols) or f"{table_alias}.ts_code"


def _fetch_latest_close_map(trader: QMTSimTrader, codes: list[str]) -> dict[str, float]:
    """Fetch latest daily close prices as a quote outage fallback."""
    if not codes:
        return {}

    query_codes: set[str] = set()
    for code in codes:
        raw = str(code or "").strip().upper()
        if not raw:
            continue
        normalized = _normalize_code(raw)
        query_codes.add(raw)
        query_codes.add(normalized)
        if not raw.endswith((".SH", ".SZ")) and not raw.startswith(("SH", "SZ")):
            suffix = ".SH" if normalized.startswith("6") else ".SZ"
            query_codes.add(f"{normalized}{suffix}")

    if not query_codes:
        return {}

    try:
        with trader._connect() as conn:  # noqa: SLF001 - local script uses trader DB settings.
            with conn.cursor() as cur:
                if not _table_exists(cur, "public", "stock_daily"):
                    return {}
                cur.execute(
                    """
                    SELECT DISTINCT ON (ts_code) ts_code, close::float AS close
                    FROM public.stock_daily
                    WHERE ts_code = ANY(%s)
                      AND close IS NOT NULL
                      AND close > 0
                    ORDER BY ts_code, trade_date DESC
                    """,
                    (sorted(query_codes),),
                )
                prices: dict[str, float] = {}
                for row in cur.fetchall():
                    price = _safe_float(row.get("close"))
                    if price and price > 0:
                        prices[_normalize_code(str(row.get("ts_code", "")))] = price
                return prices
    except Exception as exc:
        logger.warning("latest close fallback 读取失败: %s", exc)
        return {}


def _fetch_index_3d_and_snapshot_date(cur) -> tuple[dict[str, float | None], str | None]:
    index_changes: dict[str, float | None] = {code: None for code in INDEX_CODES}
    latest_trade_date: str | None = None

    cur.execute(
        """
        SELECT ts_code, trade_date, close::float AS close
        FROM (
            SELECT ts_code,
                   trade_date,
                   close::float,
                   ROW_NUMBER() OVER (PARTITION BY ts_code ORDER BY trade_date DESC) AS rn
            FROM public.stock_index_daily
            WHERE ts_code = ANY(%s)
        ) latest
        WHERE rn <= 3
        ORDER BY ts_code, trade_date
        """,
        (list(INDEX_CODES),),
    )
    by_code: dict[str, list[tuple[str, float]]] = {code: [] for code in INDEX_CODES}
    for row in cur.fetchall():
        code = str(row["ts_code"])
        if code not in by_code:
            continue
        trade_day = _to_compact_date(row["trade_date"])
        if trade_day and (latest_trade_date is None or trade_day > latest_trade_date):
            latest_trade_date = trade_day
        close = _safe_float(row["close"])
        if close is None:
            continue
        by_code[code].append((trade_day or "", close))

    for code, samples in by_code.items():
        if len(samples) >= 3:
            latest = samples[-1][1]
            base = samples[-3][1]
            if base:
                index_changes[code] = (latest / base - 1.0) * 100.0
    return index_changes, latest_trade_date


def _fetch_limit_counts(cur, trade_date: str | None) -> tuple[int, int]:
    if not trade_date:
        return 0, 0
    if not _table_exists(cur, "public", "stock_limit_list"):
        return 0, 0

    cur.execute(
        """
        SELECT
            COUNT(*) FILTER (
                WHERE
                    lower(trim(coalesce(limit_type, ''))) = 'u'
                    OR lower(limit_type) IN ('up', 'lim_up', '涨停')
                    OR coalesce(pct_chg, 0) >= 9.5
            ) AS limit_up_count,
            COUNT(*) FILTER (
                WHERE
                    lower(trim(coalesce(limit_type, ''))) = 'd'
                    OR lower(limit_type) IN ('down', 'lim_down', '跌停')
                    OR coalesce(pct_chg, 0) <= -9.5
            ) AS limit_down_count
        FROM public.stock_limit_list
        WHERE trade_date = %s
        """,
        (trade_date,),
    )
    row = cur.fetchone()
    if not row:
        return 0, 0
    return int(_safe_float(row["limit_up_count"], 0) or 0), int(_safe_float(row["limit_down_count"], 0) or 0)


def _fetch_latest_market_snapshot(trader: QMTSimTrader) -> dict[str, Any]:
    """Read latest market context from DB and fallback gracefully when data lags/missing."""
    today = date.today().strftime("%Y%m%d")
    snapshot: dict[str, Any] = {
        "sentiment": "中性",
        "sentiment_label": "中性",
        "sentiment_score": 50,
        "sentiment_date": None,
        "trend_desc": "中性",
        "trend_score": None,
        "index_3d_change": 0.0,
        "index_3d_by_code": {code: None for code in INDEX_CODES},
        "index_snapshot_date": None,
        "limit_up_count": 0,
        "limit_down_count": 0,
        "account_state": {},
        "is_stale": False,
        "stale_message": None,
    }

    with trader._connect() as conn:  # noqa: SLF001 - local script uses trader DB settings.
        with conn.cursor() as cur:
            sentiment_cols = _fetch_table_columns(cur, "sf", "market_sentiment_daily")
            if sentiment_cols:
                if "created_at" in sentiment_cols:
                    cur.execute(
                        """
                        SELECT trade_date, sentiment_label, sentiment_score
                        FROM sf.market_sentiment_daily
                        ORDER BY trade_date DESC, created_at DESC NULLS LAST
                        LIMIT 1
                        """
                    )
                else:
                    cur.execute(
                        """
                        SELECT trade_date, sentiment_label, sentiment_score
                        FROM sf.market_sentiment_daily
                        ORDER BY trade_date DESC
                        LIMIT 1
                        """
                    )
                sentiment_row = cur.fetchone()
                if sentiment_row:
                    sentiment_date = _to_compact_date(sentiment_row["trade_date"])
                    snapshot["sentiment_date"] = sentiment_date
                    snapshot["sentiment_label"] = str(sentiment_row.get("sentiment_label") or "中性")
                    snapshot["sentiment"] = snapshot["sentiment_label"]
                    snapshot["sentiment_score"] = _safe_float(sentiment_row.get("sentiment_score"), 50) or 50
                    if sentiment_date and sentiment_date != today:
                        snapshot["is_stale"] = True
                        snapshot["stale_message"] = (
                            f"市场情绪最新数据为 {sentiment_date}，非当日 {today}"
                        )
                        logger.warning(snapshot["stale_message"])
                    else:
                        snapshot["is_stale"] = False

            direction_cols = _fetch_table_columns(cur, "public", "market_direction_daily")
            if direction_cols:
                trend_expr = (
                    "trend_desc"
                    if "trend_desc" in direction_cols
                    else "direction"
                    if "direction" in direction_cols
                    else "NULL"
                )
                score_expr = "trend_score::float" if "trend_score" in direction_cols else "NULL::float"
                probability_expr = "probability::float" if "probability" in direction_cols else "NULL::float"
                cur.execute(
                    f"""
                    SELECT trade_date,
                           COALESCE({trend_expr}, '中性') AS trend_desc,
                           {score_expr} AS raw_trend_score,
                           {probability_expr} AS direction_probability
                    FROM public.market_direction_daily
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """
                )
                direction_row = cur.fetchone()
                if direction_row:
                    snapshot["index_snapshot_date"] = _to_compact_date(direction_row["trade_date"])
                    snapshot["trend_desc"] = str(direction_row.get("trend_desc") or "中性")
                    raw_trend_score = _safe_float(direction_row.get("raw_trend_score"))
                    direction_probability = _safe_float(direction_row.get("direction_probability"))
                    trend_desc = snapshot["trend_desc"]
                    if direction_probability is not None and any(
                        token in trend_desc for token in ("看涨", "看多", "偏多", "强势", "上行")
                    ):
                        snapshot["trend_score"] = direction_probability
                    elif direction_probability is not None and any(
                        token in trend_desc for token in ("看跌", "看空", "偏空", "弱势", "下行")
                    ):
                        snapshot["trend_score"] = 100.0 - direction_probability
                    else:
                        snapshot["trend_score"] = raw_trend_score

            index_changes, index_snapshot_date = _fetch_index_3d_and_snapshot_date(cur)
            snapshot["index_3d_by_code"] = {
                code: None if value is None else round(value, 3)
                for code, value in index_changes.items()
            }
            available_changes = [value for value in index_changes.values() if value is not None]
            if available_changes:
                snapshot["index_3d_change"] = round(sum(available_changes) / len(available_changes), 3)
            snapshot["index_snapshot_date"] = index_snapshot_date or snapshot["index_snapshot_date"]
            limit_up_count, limit_down_count = _fetch_limit_counts(
                cur, snapshot["index_snapshot_date"]
            )
            snapshot["limit_up_count"] = limit_up_count
            snapshot["limit_down_count"] = limit_down_count

            logger.info(
                "市场快照: 情绪=%s(%s), 日期=%s, 指数3日均变=%s, 涨停=%s, 跌停=%s, 趋势描述=%s",
                snapshot["sentiment_label"],
                snapshot["sentiment_score"],
                snapshot["sentiment_date"] or "缺失",
                snapshot["index_3d_change"],
                snapshot["limit_up_count"],
                snapshot["limit_down_count"],
                snapshot["trend_desc"],
            )

    return snapshot


def is_trading_day(today: date | None = None) -> bool:
    """Trading-day gate using Tushare trade calendar with weekday fallback."""
    current = today or date.today()
    try:
        from skills.SupremeFormless.data.pipeline.update_tushare import is_trade_day
        if today is None:
            return is_trade_day()
        # is_trade_day() only checks today; for explicit dates use weekday fallback
        return current.weekday() < 5
    except Exception:
        return current.weekday() < 5


def _normalize_code(code: str) -> str:
    upper = code.strip().upper()
    if upper.endswith(".SH") or upper.endswith(".SZ"):
        return upper[:-3]
    if upper.startswith("SH") or upper.startswith("SZ"):
        return upper[2:]
    return upper


def parse_candidate_arg(raw_value: str | None) -> list[dict[str, Any]]:
    """Parse code[:name[:price]] comma-separated candidates."""
    if not raw_value:
        return []
    candidates: list[dict[str, Any]] = []
    for item in raw_value.split(","):
        parts = [part.strip() for part in item.split(":")]
        if not parts or not parts[0]:
            continue
        ts_code = parts[0].upper()
        name = parts[1] if len(parts) >= 2 and parts[1] else ts_code
        price = 0.0
        if len(parts) >= 3 and parts[2]:
            try:
                price = float(parts[2])
            except ValueError:
                price = 0.0
        candidates.append(
            {
                "ts_code": ts_code,
                "name": name,
                "current_price": price,
                "trend_score": 100,
                "pnl_score": 100,
                "bias_pct": 0,
                "vol_ratio": 1.2,
                "status": "pending",
                "signal_source": "cli",
            }
        )
    return candidates


def fetch_pending_candidates(trader: QMTSimTrader) -> list[dict[str, Any]]:
    """Read pending/waiting rows from sf.live_trading_pool only."""
    if trader.dry_run:
        try:
            return _fetch_pending_candidates_from_db(trader)
        except Exception as exc:
            logger.warning("dry_run 候选池读取失败，返回空候选: %s", exc)
            return []
    return _fetch_pending_candidates_from_db(trader)


def fetch_score_gate_candidates(
    trader: QMTSimTrader,
    limit: int = SCORE_GATE_LIMIT,
) -> list[dict[str, Any]]:
    """Read active recommended-pool stocks with their latest score dimensions."""
    rows: list[dict[str, Any]] = []
    with trader._connect() as conn:  # noqa: SLF001 - local script uses trader DB settings.
        with conn.cursor() as cur:
            if not _table_exists(cur, "public", "pool_recommend"):
                logger.info("public.pool_recommend 不存在，跳过 score_gate 来源")
                return []

            score_table = _resolve_stock_score_table(cur)
            if score_table:
                score_schema, score_name = score_table.split(".")
                score_columns = _fetch_table_columns(cur, score_schema, score_name)
                active_filter = "AND (ss.active IS NULL OR ss.active = TRUE)" if "active" in score_columns else ""
                score_join = f"""
                    LEFT JOIN LATERAL (
                        SELECT
                            {_resolve_score_select(score_columns, "ss", "three_dim_score", ("three_dim_score", "total_score", "score"))},
                            {_resolve_score_select(score_columns, "ss", "score_trend_score", ("trending_score", "trend_score", "tech_score", "total_score"))},
                            {_resolve_score_select(score_columns, "ss", "score_pnl_score", ("pnl_score", "fund_score", "total_score"))},
                            {_resolve_score_select(score_columns, "ss", "vol_ratio", ("vol_ratio",))},
                            ss.trade_date::text AS score_trade_date
                        FROM {score_table} ss
                        WHERE ss.ts_code = pr.ts_code
                          {active_filter}
                        ORDER BY {_latest_order_clause("ss", score_columns)}
                        LIMIT 1
                    ) score ON TRUE
                """
            else:
                score_join = """
                    LEFT JOIN LATERAL (
                        SELECT NULL::float AS three_dim_score,
                               NULL::float AS score_trend_score,
                               NULL::float AS score_pnl_score,
                               NULL::float AS vol_ratio,
                               NULL::text AS score_trade_date
                    ) score ON TRUE
                """

            if _table_exists(cur, "public", "stock_pattern_score_daily"):
                pattern_columns = _fetch_table_columns(cur, "public", "stock_pattern_score_daily")
                pattern_join = f"""
                    LEFT JOIN LATERAL (
                        SELECT
                            {_resolve_score_select(pattern_columns, "pat_src", "pattern_trend_score", ("pattern_score", "score", "trend_score"))},
                            pat_src.trade_date::text AS pattern_trade_date
                        FROM public.stock_pattern_score_daily pat_src
                        WHERE pat_src.ts_code = pr.ts_code
                        ORDER BY {_latest_order_clause("pat_src", pattern_columns)}
                        LIMIT 1
                    ) pat ON TRUE
                """
            else:
                pattern_join = """
                    LEFT JOIN LATERAL (
                        SELECT NULL::float AS pattern_trend_score,
                               NULL::text AS pattern_trade_date
                    ) pat ON TRUE
                """

            if _table_exists(cur, "public", "stock_pnl_score_daily"):
                pnl_columns = _fetch_table_columns(cur, "public", "stock_pnl_score_daily")
                pnl_join = f"""
                    LEFT JOIN LATERAL (
                        SELECT
                            {_resolve_score_select(pnl_columns, "pnl_src", "latest_pnl_score", ("score", "pnl_score"))},
                            pnl_src.trade_date::text AS pnl_trade_date
                        FROM public.stock_pnl_score_daily pnl_src
                        WHERE pnl_src.ts_code = pr.ts_code
                        ORDER BY {_latest_order_clause("pnl_src", pnl_columns)}
                        LIMIT 1
                    ) pnl ON TRUE
                """
            else:
                pnl_join = """
                    LEFT JOIN LATERAL (
                        SELECT NULL::float AS latest_pnl_score,
                               NULL::text AS pnl_trade_date
                    ) pnl ON TRUE
                """

            cur.execute(
                f"""
                SELECT pr.ts_code,
                       COALESCE(NULLIF(pr.name, ''), pr.ts_code) AS name,
                       0::float AS current_price,
                       0::int AS intent_shares,
                       'recommended' AS status,
                       'pool_recommend' AS signal_source,
                       0::float AS bias_pct,
                       COALESCE(pat.pattern_trend_score, score.score_trend_score, %s)::float AS trend_score,
                       COALESCE(pnl.latest_pnl_score, score.score_pnl_score, %s)::float AS pnl_score,
                       COALESCE(score.vol_ratio, %s)::float AS vol_ratio,
                       score.three_dim_score,
                       COALESCE(score.score_trade_date, pat.pattern_trade_date, pnl.pnl_trade_date) AS score_trade_date
                FROM public.pool_recommend pr
                {score_join}
                {pattern_join}
                {pnl_join}
                WHERE COALESCE(pr.active, TRUE) = TRUE
                ORDER BY score.three_dim_score DESC NULLS LAST,
                         COALESCE(pat.pattern_trend_score, score.score_trend_score, 0) DESC,
                         COALESCE(pnl.latest_pnl_score, score.score_pnl_score, 0) DESC,
                         pr.ts_code
                LIMIT %s
                """,
                (DEFAULT_TREND_SCORE, DEFAULT_PNL_SCORE, DEFAULT_VOL_RATIO, limit),
            )
            rows = [dict(row) for row in cur.fetchall()]

    selected: list[dict[str, Any]] = []
    for row in rows:
        ts_code = str(row.get("ts_code") or "").strip().upper()
        if not ts_code:
            continue
        row["ts_code"] = ts_code
        row["trend_score"] = _safe_float(row.get("trend_score"), DEFAULT_TREND_SCORE) or DEFAULT_TREND_SCORE
        row["pnl_score"] = _safe_float(row.get("pnl_score"), DEFAULT_PNL_SCORE) or DEFAULT_PNL_SCORE
        row["vol_ratio"] = _safe_float(row.get("vol_ratio"), DEFAULT_VOL_RATIO) or DEFAULT_VOL_RATIO
        row["bias_pct"] = _safe_float(row.get("bias_pct"), 0.0) or 0.0
        selected.append(row)

    logger.info("推荐池 score_gate 候选读取: %d 只", len(selected))
    return selected


def _fetch_pending_candidates_from_db(trader: QMTSimTrader) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with trader._connect() as conn:  # noqa: SLF001 - local script uses trader DB settings.
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('sf.live_trading_pool') AS table_name")
            table_row = cur.fetchone()
            if not table_row or table_row["table_name"] is None:
                return []
            live_columns = _fetch_table_columns(cur, "sf", "live_trading_pool")

            live_bias_expr = "COALESCE(ltp.bias20, 0)::float AS bias_pct"
            if "bias_pct" in live_columns:
                live_bias_expr = "COALESCE(ltp.bias20, ltp.bias_pct, 0)::float AS bias_pct"

            # Read scores from correct sources:
            #   trend_score → stock_pattern_score_daily.pattern_score (fallback stock_score.trending_score)
            #   pnl_score   → stock_pnl_score_daily.score
            #   vol_ratio   → stock_score if available
            has_pattern = _table_exists(cur, "public", "stock_pattern_score_daily")
            has_pnl = _table_exists(cur, "public", "stock_pnl_score_daily")
            score_table = _resolve_stock_score_table(cur)

            # Guard: when score_table is None, scoring data is incomplete; return empty
            if score_table is None:
                logger.warning("stock_score 表不可用（sf/stock_score 和 public/stock_score 均缺失），返回空候选")
                return []

            # Build trend score expression
            if has_pattern:
                trend_subq = """
                    LEFT JOIN LATERAL (
                        SELECT pattern_score::float AS trend_score, trade_date AS trend_trade_date
                        FROM public.stock_pattern_score_daily
                        WHERE ts_code = ltp.ts_code
                        ORDER BY trade_date DESC, created_at DESC NULLS LAST
                        LIMIT 1
                    ) pat ON TRUE
                """
                # Fallback chain: pattern_score → stock_score.trending_score
                if score_table:
                    trend_sel = "COALESCE(pat.trend_score, scores.trending_score, 0)::float AS trend_score"
                else:
                    trend_sel = "COALESCE(pat.trend_score, 0)::float AS trend_score"
            elif score_table:
                score_columns = _fetch_table_columns(cur, score_table.split(".")[0], "stock_score")
                trend_expr = _resolve_stock_score_expr(
                    score_columns, "trend_score",
                    ("trending_score", "trend_score", "tech_score", "total_score"),
                )
                trend_subq = ""
                trend_sel = trend_expr.replace("ss.", "scores.") if "." in trend_expr else trend_expr
            else:
                trend_subq = ""
                trend_sel = "0::float AS trend_score"

            # Build pnl score expression
            if has_pnl:
                pnl_subq = """
                    LEFT JOIN LATERAL (
                        SELECT score::float AS pnl_score, trade_date AS pnl_trade_date
                        FROM public.stock_pnl_score_daily
                        WHERE ts_code = ltp.ts_code
                        ORDER BY trade_date DESC, created_at DESC NULLS LAST
                        LIMIT 1
                    ) pnl ON TRUE
                """
                pnl_sel = "COALESCE(pnl.pnl_score, 0)::float AS pnl_score"
            elif score_table:
                score_columns = _fetch_table_columns(cur, score_table.split(".")[0], "stock_score")
                pnl_expr_raw = _resolve_stock_score_expr(
                    score_columns, "pnl_score",
                    ("pnl_score", "fund_score", "total_score"),
                )
                pnl_subq = ""
                pnl_sel = pnl_expr_raw.replace("ss.", "scores.") if "." in pnl_expr_raw else pnl_expr_raw
            else:
                pnl_subq = ""
                pnl_sel = "0::float AS pnl_score"

            # Build vol_ratio from stock_score if available
            if score_table:
                score_columns = _fetch_table_columns(cur, score_table.split(".")[0], "stock_score")
                vol_expr_raw = _resolve_stock_score_expr(score_columns, "vol_ratio", ("vol_ratio",))
                trend_expr_raw = _resolve_stock_score_expr(
                    score_columns,
                    "trending_score",
                    ("trending_score", "trend_score", "tech_score", "total_score"),
                )
                active_filter = "AND (ss.active IS NULL OR ss.active = TRUE)" if "active" in score_columns else ""
                vol_sel = vol_expr_raw.replace("ss.", "scores.") if "." in vol_expr_raw else vol_expr_raw
                score_join = f"""
                    LEFT JOIN LATERAL (
                        SELECT ss.trade_date AS score_trade_date,
                               {trend_expr_raw},
                               {vol_expr_raw.replace('ss.', 'ss.')}
                        FROM {score_table} ss
                        WHERE ss.ts_code = ltp.ts_code
                          {active_filter}
                        ORDER BY ss.trade_date DESC
                        LIMIT 1
                    ) scores ON TRUE
                """
            else:
                vol_sel = "NULL::float AS vol_ratio"
                score_join = ""

            cur.execute(
                f"""
                SELECT ltp.ts_code,
                       ltp.name,
                       COALESCE(ltp.current_price, ltp.cost_price, 0)::float AS current_price,
                       COALESCE(ltp.filled_shares, 0)::int AS intent_shares,
                       COALESCE(ltp.status, 'holding') AS status,
                       COALESCE(ltp.signal_source, 'pool') AS signal_source,
                       {live_bias_expr},
                       ltp.ma20,
                       ltp.ma60,
                       COALESCE(ltp.cost_price, 0)::float AS cost_price,
                       {trend_sel},
                       {pnl_sel},
                       {vol_sel},
                       COALESCE(scores.score_trade_date, pat.trend_trade_date, pnl.pnl_trade_date::date) AS score_trade_date
                FROM sf.live_trading_pool AS ltp
                {trend_subq}
                {pnl_subq}
                {score_join}
                WHERE COALESCE(ltp.status, 'holding') IN ('pending', 'waiting')
                ORDER BY ltp.updated_at DESC NULLS LAST, ltp.ts_code
                """
            )
            rows = [dict(row) for row in cur.fetchall()]

    selected: list[dict[str, Any]] = []
    skipped_count = 0
    for row in rows:
        ts_code = str(row.get("ts_code") or "").strip().upper()
        if not ts_code:
            logger.warning("跳过候选: ts_code 为空")
            skipped_count += 1
            continue

        trend_score = _safe_float(row.get("trend_score"), DEFAULT_TREND_SCORE)
        pnl_score = _safe_float(row.get("pnl_score"), DEFAULT_PNL_SCORE)
        vol_ratio = _safe_float(row.get("vol_ratio"), DEFAULT_VOL_RATIO)
        bias_pct = _safe_float(row.get("bias_pct"), 0.0)
        cost_price = _safe_float(row.get("cost_price"), 0.0) or 0.0
        score_date = row.get("score_trade_date")

        if row.get("trend_score") is None:
            logger.debug(
                "候选 %s: trend_score 缺失，使用默认值 %.2f（score_date=%s）",
                ts_code,
                trend_score,
                score_date,
            )
        if row.get("pnl_score") is None:
            logger.debug(
                "候选 %s: pnl_score 缺失，使用默认值 %.2f（score_date=%s）",
                ts_code,
                pnl_score,
                score_date,
            )
        if row.get("vol_ratio") is None:
            logger.debug(
                "候选 %s: vol_ratio 缺失，使用默认值 %.2f（score_date=%s）",
                ts_code,
                vol_ratio,
                score_date,
            )
        if (bias_pct is None or bias_pct == 0) and cost_price > 0:
            logger.info("跳过 %s: 已有持仓成本但 bias_pct 为空或为 0", ts_code)
            skipped_count += 1
            continue

        row["trend_score"] = trend_score
        row["pnl_score"] = pnl_score
        row["vol_ratio"] = vol_ratio
        row["bias_pct"] = 0.0 if bias_pct is None else bias_pct
        logger.info(
            "候选通过: %s trend=%.2f pnl=%.2f vol_ratio=%.2f bias=%.2f score_date=%s",
            ts_code,
            trend_score,
            pnl_score,
            vol_ratio,
            bias_pct,
            score_date,
        )
        selected.append(row)

    logger.info("候选筛选结果: 通过 %d 只，跳过 %d 只", len(selected), skipped_count)
    return selected


def enrich_with_quotes(
    candidates: list[dict[str, Any]],
    trader: QMTSimTrader | None = None,
) -> list[dict[str, Any]]:
    codes = [str(item["ts_code"]) for item in candidates if item.get("ts_code")]
    if not codes:
        return []
    try:
        quotes = get_realtime_quotes(codes)
    except Exception as exc:
        logger.warning("实时行情获取失败，使用候选自带价格: %s", exc)
        quotes = []
    quote_map = {_normalize_code(str(q.get("code", ""))): q for q in quotes}
    latest_close_map = _fetch_latest_close_map(trader, codes) if trader is not None else {}
    enriched: list[dict[str, Any]] = []
    for candidate in candidates:
        quote = quote_map.get(_normalize_code(str(candidate.get("ts_code", ""))), {})
        normalized_code = _normalize_code(str(candidate.get("ts_code", "")))
        price = float(
            quote.get("price")
            or candidate.get("current_price")
            or latest_close_map.get(normalized_code)
            or 0
        )
        if price <= 0:
            logger.warning("跳过无有效价格候选: %s", candidate.get("ts_code"))
            continue
        if not quote and latest_close_map.get(normalized_code):
            logger.info("候选 %s 使用 latest close 作为行情兜底: %.2f", candidate.get("ts_code"), price)
        enriched.append(
            {
                **candidate,
                "name": quote.get("name") or candidate.get("name") or candidate.get("ts_code"),
                "current_price": price,
                "price": price,
                "change_pct": quote.get("change_pct"),
            }
        )
    return enriched


def build_account_state(trader: QMTSimTrader, positions: list[dict[str, Any]], cash: float) -> dict[str, Any]:
    positions_value = sum(
        float(pos.get("current_price", 0) or 0) * int(pos.get("quantity", pos.get("shares", 0)) or 0)
        for pos in positions
    )
    return {
        "cash": cash,
        "positions_value": positions_value,
        "total_asset": cash + positions_value,
        "holding_count": len(positions),
        "max_drawdown_pct": float(trader._account_drawdown_pct(positions)),  # noqa: SLF001
    }


def run(dry_run: bool, candidate_arg: str | None) -> dict[str, Any]:
    if not is_trading_day():
        return {"status": "skipped", "reason": "非交易日", "orders": []}

    trader = QMTSimTrader(dry_run=dry_run)
    cli_candidates = parse_candidate_arg(candidate_arg)
    candidates = cli_candidates or fetch_pending_candidates(trader)
    score_gate_candidates = [] if cli_candidates else fetch_score_gate_candidates(trader)
    raw_candidate_count = len(candidates) + len(score_gate_candidates)
    if not candidates and not score_gate_candidates:
        return {"status": "ok", "reason": "无买入候选", "orders": []}

    market_data = _fetch_latest_market_snapshot(trader)
    if market_data["is_stale"]:
        logger.warning("市场快照存在时效问题: %s", market_data["stale_message"])

    pool_stocks = enrich_with_quotes(candidates, trader)
    score_gate_stocks = enrich_with_quotes(score_gate_candidates, trader)
    if not pool_stocks and not score_gate_stocks:
        return {"status": "ok", "reason": "候选无有效行情价格", "orders": []}

    positions = trader.query_positions()
    cash = float(trader.query_cash())
    account_state = build_account_state(trader, positions, cash)
    market_data["account_state"] = account_state

    # ---- P2-1: 四来源候选接入 ----
    held_codes = {str(pos.get("ts_code", "")).strip().upper() for pos in positions}
    # Currently only pool_pending source is available (hot_topic/learning_insight
    # sources can be expanded when data feeds are implemented)
    hot_topic_stocks = market_data.get("hot_topic_stocks", [])
    learning_matched_stocks = market_data.get("learning_matched_stocks", [])
    candidate_pool = build_candidate_pool(
        pool_stocks=pool_stocks,
        hot_topic_stocks=hot_topic_stocks,
        learning_matched_stocks=learning_matched_stocks,
        held_codes=held_codes,
        score_gate_stocks=score_gate_stocks,
    )
    if not candidate_pool:
        return {"status": "ok", "reason": "候选池经过 hard gate 后为空", "orders": []}

    buy_strategy = BuyStrategy()
    market_environment = buy_strategy.assess_market_environment(market_data)
    buy_signals = buy_strategy.generate_buy_signals(
        market_data=market_data,
        pool_stocks=candidate_pool,
        current_positions=positions,
        available_cash=cash,
        include_learning_insights=False,
        market_environment=market_environment,
    )
    if not buy_signals:
        logger.info(
            "买入信号为空（环境=%s，原因=%s）",
            market_environment.get("environment"),
            "; ".join(market_environment.get("reasons", [])),
        )

    # ---- 显式资金风控（P1-3） ----
    capital = CapitalManagement(max_holdings=max(4, len(buy_signals) or 1))
    risk_check = capital.check_risk_limits(account_state)
    if not risk_check["ok"]:
        logger.warning(
            "🚫 资金风控检查未通过，全仓跳过: %s",
            "; ".join(risk_check["reasons"])
        )
        print(
            f"🚫 资金风控检查未通过，全仓跳过:\n  "
            + "\n  ".join(risk_check["reasons"])
        )
        return {
            "status": "risk_blocked",
            "dry_run": dry_run,
            "candidate_count": raw_candidate_count,
            "signal_count": len(buy_signals),
            "order_count": 0,
            "market_environment": market_environment.get("environment", "neutral"),
            "market_sentiment_label": market_data.get("sentiment_label"),
            "market_sentiment_score": market_data.get("sentiment_score"),
            "market_sentiment_date": market_data.get("sentiment_date"),
            "index_3d_change": market_data.get("index_3d_change"),
            "index_3d_by_code": market_data.get("index_3d_by_code"),
            "risk_reasons": risk_check["reasons"],
            "orders": [],
        }

    allocations = capital.calculate_position_sizes(
        buy_signals=buy_signals,
        available_cash=cash,
        current_positions=positions,
        account_state=account_state,
        market_environment=market_environment.get("environment", "neutral"),
    )

    orders = []
    for signal in allocations:
        result = trader.buy(
            signal["ts_code"],
            signal.get("name", signal["ts_code"]),
            int(signal["shares"]),
            signal["price"],
            entry_trend_score=signal.get("trend_score"),
            entry_pnl_score=signal.get("pnl_score"),
        )
        orders.append(result.to_dict())

    return {
        "status": "ok",
        "dry_run": dry_run,
        "candidate_count": raw_candidate_count,
        "signal_count": len(buy_signals),
        "order_count": len(orders),
        "market_environment": market_environment.get("environment", "neutral"),
        "market_sentiment_label": market_data.get("sentiment_label"),
        "market_sentiment_score": market_data.get("sentiment_score"),
        "market_sentiment_date": market_data.get("sentiment_date"),
        "index_3d_change": market_data.get("index_3d_change"),
        "index_3d_by_code": market_data.get("index_3d_by_code"),
        "limit_up_count": market_data.get("limit_up_count"),
        "limit_down_count": market_data.get("limit_down_count"),
        "orders": orders,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run simulated morning buy flow.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write DB.")
    parser.add_argument("--candidates", help="Comma-separated code[:name[:price]] candidates.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    summary = run(dry_run=args.dry_run, candidate_arg=args.candidates)
    print("模拟买入摘要:")
    for key, value in summary.items():
        if key != "orders":
            print(f"- {key}: {value}")
    for order in summary.get("orders", []):
        print(
            f"- order: {order['action']} {order['ts_code']} "
            f"{order['quantity']} @ {order['price']} success={order['success']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
