#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parallel-safe stock scoring implementation for three-dimension batch scoring."""

from __future__ import annotations

import json
import math
import os
import re
import sys
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.realtime_quote import get_realtime_quotes
from skills.SupremeFormless.core.llm.caller import call_llm


DEFAULT_DB_CONN = "postgresql://postgres@127.0.0.1:5432/supremeformless"
NEWS_BONUS_LOOKBACK_DAYS = 14
NEWS_BONUS_LIMIT = 8
NEWS_BONUS_NEUTRAL_MIN_SCORE = 45.0
NEWS_BONUS_NEUTRAL_MAX_SCORE = 55.0
# ── YAML 驱动的可调参数（向后兼容 fallback） ──
from skills.SupremeFormless.scoring.config import (
    get_tech_weight as _yaml_tech_weight,
    get_fund_weight as _yaml_fund_weight,
    get_data_weight as _yaml_data_weight,
    get_factor_weight_default as _yaml_factor_weight_default,
)

_BASE_TECH_WEIGHT = _yaml_tech_weight()
_BASE_FUND_WEIGHT = _yaml_fund_weight()
_BASE_DATA_WEIGHT = _yaml_data_weight()
_DEFAULT_FACTOR_WEIGHT = _yaml_factor_weight_default()

# ── 旧的模块级常量（保留供外部引用，值已从 YAML 读取） ──
BASE_TECH_WEIGHT = _BASE_TECH_WEIGHT
BASE_FUND_WEIGHT = _BASE_FUND_WEIGHT
BASE_DATA_WEIGHT = _BASE_DATA_WEIGHT
DEFAULT_FACTOR_WEIGHT = _DEFAULT_FACTOR_WEIGHT
NEWS_BONUS_SYSTEM_PROMPT = (
    "你是A股股票消息面评分器。只判断近期新闻对指定股票短线交易的影响。"
    "必须输出JSON对象，不要输出额外文本。sentiment只能是bullish、bearish、neutral；"
    "score范围-40到40，利好为正、利空为负、中性为0；reasoning用一句中文说明。"
)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, float(value)))


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _trade_date_key(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    return str(value or "").replace("-", "")[:8]


def _canonical_ts_code(ts_code: str) -> str:
    return normalize_ts_code(ts_code) or str(ts_code or "").strip().upper()


def _quote_trade_date_key(value: Any) -> str | None:
    quote = value if isinstance(value, dict) else None
    text = str(quote.get("time") if quote else value or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) >= 8 and digits[:4].startswith("20"):
        return digits[:8]
    if quote:
        date_text = str(quote.get("date") or "").strip()
        date_digits = "".join(ch for ch in date_text if ch.isdigit())
        if len(date_digits) >= 8 and date_digits[:4].startswith("20"):
            return date_digits[:8]

        price = _safe_float(quote.get("price"))
        prev_close = _safe_float(quote.get("prev_close"))
        open_price = _safe_float(quote.get("open"))
        high_price = _safe_float(quote.get("high"))
        low_price = _safe_float(quote.get("low"))
        if (
            price is not None
            and prev_close is not None
            and open_price is not None
            and high_price is not None
            and low_price is not None
            and math.isclose(price, prev_close, rel_tol=0.0, abs_tol=1e-9)
            and math.isclose(open_price, high_price, rel_tol=0.0, abs_tol=1e-9)
            and math.isclose(open_price, low_price, rel_tol=0.0, abs_tol=1e-9)
        ):
            return None
    if datetime.now().weekday() >= 5:
        return None
    return datetime.now().strftime("%Y%m%d")


class ParallelStockScoring:
    """Score one stock using local PostgreSQL data and no mutable global state."""

    def __init__(self, db_conn: str = None):
        self.db_conn = (
            db_conn
            or os.environ.get("SUPREMEFORMLESS_DB_CONN")
            or os.environ.get("DATABASE_URL")
            or DEFAULT_DB_CONN
        )
        self._stock_rows_cache: dict[str, list[dict[str, Any]]] = {}
        self._stock_name_cache: dict[str, str] = {}

    def get_stock_name(self, ts_code: str) -> str:
        ts_code = _canonical_ts_code(ts_code)
        if ts_code in self._stock_name_cache:
            return self._stock_name_cache[ts_code]
        try:
            with psycopg.connect(self.db_conn) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT name
                        FROM public.stock_basic
                        WHERE ts_code = %s
                        LIMIT 1
                        """,
                        (ts_code,),
                    )
                    row = cur.fetchone()
        except Exception:
            return ts_code
        name = str(row[0]) if row and row[0] else ts_code
        self._stock_name_cache[ts_code] = name
        return name

    def prefetch_stock_names(self, ts_codes: list[str]) -> None:
        """Batch-load stock names so pool scoring does not query stock_basic per stock."""
        unique_codes = [
            code
            for code in dict.fromkeys(_canonical_ts_code(item) for item in ts_codes if item)
            if code and code not in self._stock_name_cache
        ]
        if not unique_codes:
            return

        try:
            with psycopg.connect(self.db_conn) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT ts_code, name
                        FROM public.stock_basic
                        WHERE ts_code = ANY(%s)
                        """,
                        (unique_codes,),
                    )
                    for row in cur.fetchall():
                        code = _canonical_ts_code(str(row[0]))
                        self._stock_name_cache[code] = str(row[1]) if row and row[1] else code
        except Exception:
            return

        for code in unique_codes:
            self._stock_name_cache.setdefault(code, code)

    def calculate_market_sentiment(self) -> float:
        try:
            with psycopg.connect(self.db_conn, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        WITH latest_days AS (
                            SELECT DISTINCT trade_date
                            FROM public.stock_daily
                            WHERE trade_date IS NOT NULL
                            ORDER BY trade_date DESC
                            LIMIT 2
                        ),
                        ranked_days AS (
                            SELECT trade_date,
                                   ROW_NUMBER() OVER (ORDER BY trade_date DESC) AS rn
                            FROM latest_days
                        ),
                        prices AS (
                            SELECT
                                d.ts_code,
                                rd.rn,
                                d.close,
                                d.vol,
                                COALESCE(a.adj_factor, 1) AS adj_factor
                            FROM public.stock_daily d
                            JOIN ranked_days rd ON rd.trade_date = d.trade_date
                            LEFT JOIN public.stock_adj_factor a
                              ON a.ts_code = d.ts_code
                             AND a.trade_date = d.trade_date
                            WHERE d.close IS NOT NULL
                        ),
                        paired AS (
                            SELECT
                                p1.ts_code,
                                p1.vol AS latest_vol,
                                p1.close * p1.adj_factor / NULLIF(p1.adj_factor, 0) AS latest_close,
                                p2.close * p2.adj_factor / NULLIF(p1.adj_factor, 0) AS prev_close
                            FROM prices p1
                            JOIN prices p2 ON p2.ts_code = p1.ts_code AND p2.rn = 2
                            WHERE p1.rn = 1
                        )
                        SELECT
                            AVG((latest_close - prev_close) / NULLIF(prev_close, 0)) AS avg_return,
                            AVG(CASE WHEN latest_close > prev_close THEN 1.0 ELSE 0.0 END) AS positive_ratio
                        FROM paired
                        WHERE COALESCE(latest_vol, 0) > 0
                          AND prev_close IS NOT NULL
                          AND prev_close <> 0
                        """
                    )
                    row = cur.fetchone()
        except Exception:
            return 50.0

        if not row:
            return 50.0
        avg_return = _safe_float(row.get("avg_return"))
        positive_ratio = _safe_float(row.get("positive_ratio"))
        if avg_return is None or positive_ratio is None:
            return 50.0

        score = 50.0 + math.tanh(avg_return / 0.025) * 18.0 + (positive_ratio - 0.5) * 24.0
        return round(_clamp(score), 2)

    def calculate_total_score(
        self,
        ts_code: str,
        market_sentiment: float = 50.0,
        use_realtime: bool = False,
        factor_score: float | None = None,
        factor_weight: float = DEFAULT_FACTOR_WEIGHT,
    ) -> dict:
        ts_code = _canonical_ts_code(ts_code)
        self._current_market_sentiment = _clamp(market_sentiment)
        realtime_meta = {
            "used_realtime_quote": False,
            "realtime_quote_time": None,
            "realtime_dimensions": [],
            "historical_dimensions": ["tech", "news", "fund", "data"],
        }

        original_rows: list[dict[str, Any]] | None = None
        if use_realtime:
            original_rows = self._fetch_stock_rows(ts_code)
            merged_rows = self._merge_realtime_latest_row(original_rows, ts_code)
            realtime_meta = getattr(self, "_last_realtime_quote_meta", realtime_meta)
            self._stock_rows_cache[ts_code] = merged_rows

        try:
            tech_score = self._dimension_score(lambda: self._calculate_tech_score(ts_code), ts_code, "tech")
            news_score, news_sentiment_present = self._news_dimension_score(ts_code)
            fund_score = self._dimension_score(lambda: self._calculate_fund_score(ts_code), ts_code, "fund")
            data_score = self._dimension_score(lambda: self._calculate_data_score(ts_code), ts_code, "data")
            factor_score_raw = _safe_float(factor_score) if factor_score is not None else None
            factor_score_value = 50.0 if factor_score_raw is None else _clamp(factor_score_raw)
        finally:
            if use_realtime and original_rows is not None:
                self._stock_rows_cache[ts_code] = original_rows

        configured_factor_w = _safe_float(factor_weight)
        if configured_factor_w is None or not 0.0 <= configured_factor_w <= 1.0:
            raise ValueError("factor_weight must be between 0 and 1")
        factor_w = configured_factor_w if factor_score_raw is not None else 0.0
        tech_w = BASE_TECH_WEIGHT
        fund_w = BASE_FUND_WEIGHT
        data_w = BASE_DATA_WEIGHT
        weight_sum = tech_w + fund_w + data_w + factor_w
        tech_w /= weight_sum
        fund_w /= weight_sum
        data_w /= weight_sum
        factor_w /= weight_sum
        base_score = (
            tech_score * tech_w
            + fund_score * fund_w
            + data_score * data_w
            + factor_score_value * factor_w
        )
        news_bonus = self._calculate_news_bonus(ts_code)
        news_bonus_score = _safe_float(news_bonus.get("score")) or 0.0
        # news_bonus 影响衰减到 1/3
        news_bonus_effective = news_bonus_score * 0.33
        total_score = max(0.0, min(100.0, base_score + news_bonus_effective))
        return {
            "tech_score": tech_score,
            "news_score": news_score,
            "news_sentiment_present": news_sentiment_present,
            "data_score": data_score,
            "fund_score": fund_score,
            "factor_score": round(factor_score_value, 2),
            "factor_weight_effective": round(factor_w, 4),
            "market_sentiment": self._current_market_sentiment,
            "news_bonus": news_bonus,
            "total_score": round(_clamp(total_score), 2),
            "used_tushare_fallback": False,
            **realtime_meta,
        }

    def _dimension_score(self, calculator, ts_code: str = "", dimension: str = "") -> float:
        try:
            value = _safe_float(calculator())
        except Exception as exc:
            print(
                "[three_dimension] dimension_score fallback "
                f"ts_code={ts_code or '-'} dimension={dimension or '-'} "
                f"error={type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            value = None
        if value is None:
            print(
                "[three_dimension] dimension_score fallback "
                f"ts_code={ts_code or '-'} dimension={dimension or '-'} "
                "reason=value_is_none",
                file=sys.stderr,
                flush=True,
            )
            return 50.0
        return round(_clamp(value), 2)

    def _news_dimension_score(self, ts_code: str) -> tuple[float, bool]:
        try:
            value, has_data = self._calculate_news_score_detail(ts_code)
        except Exception as exc:
            print(
                "[three_dimension] dimension_score fallback "
                f"ts_code={ts_code or '-'} dimension=news "
                f"error={type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            value = None
            has_data = False
        if value is None:
            print(
                "[three_dimension] dimension_score fallback "
                f"ts_code={ts_code or '-'} dimension=news "
                "reason=value_is_none",
                file=sys.stderr,
                flush=True,
            )
            return 50.0, False
        return round(_clamp(value), 2), has_data

    def _fetch_stock_rows(self, ts_code: str) -> list[dict[str, Any]]:
        ts_code = _canonical_ts_code(ts_code)
        if ts_code in self._stock_rows_cache:
            return self._stock_rows_cache[ts_code]

        with psycopg.connect(self.db_conn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH daily_window AS (
                        SELECT *
                        FROM public.stock_daily
                        WHERE ts_code = %s
                        ORDER BY trade_date DESC
                        LIMIT 60
                    )
                    SELECT
                        d.trade_date::text AS trade_date,
                        d.open,
                        d.high,
                        d.low,
                        d.close,
                        d.vol,
                        d.amount,
                        a.adj_factor,
                        b.turnover_rate,
                        b.volume_ratio,
                        b.pe_ttm,
                        b.pb,
                        b.total_mv,
                        b.circ_mv,
                        b.dv_ratio,
                        m.buy_sm_amount,
                        m.sell_sm_amount,
                        m.net_mf_amount AS net_amount_main,
                        m.buy_elg_amount,
                        m.sell_elg_amount,
                        ss.sentiment_score,
                        ss.bullish,
                        ss.bearish,
                        ss.relevant_posts
                    FROM daily_window d
                    LEFT JOIN public.stock_adj_factor a
                      ON a.ts_code = d.ts_code
                     AND a.trade_date = d.trade_date
                    LEFT JOIN public.stock_daily_basic b
                      ON b.ts_code = d.ts_code
                     AND b.trade_date = d.trade_date
                    LEFT JOIN public.moneyflow m
                      ON m.ts_code = d.ts_code
                     AND to_char(m.trade_date, 'YYYYMMDD') = d.trade_date
                    LEFT JOIN LATERAL (
                        SELECT
                            AVG(sentiment_score) AS sentiment_score,
                            SUM(bullish) AS bullish,
                            SUM(bearish) AS bearish,
                            SUM(relevant_posts) AS relevant_posts
                        FROM sf.stock_social_sentiment s
                        WHERE s.ts_code = d.ts_code
                          AND s.trade_date = to_date(replace(d.trade_date::text, '-', ''), 'YYYYMMDD')
                    ) ss ON TRUE
                    ORDER BY d.trade_date ASC
                    """,
                    (ts_code,),
                )
                rows = [dict(row) for row in cur.fetchall()]

        self._stock_rows_cache[ts_code] = rows
        return rows

    def prefetch_stock_rows(self, ts_codes: list[str]) -> None:
        """Batch-load 60-day scoring windows for a pool before threaded scoring."""
        unique_codes = [
            code
            for code in dict.fromkeys(_canonical_ts_code(item) for item in ts_codes if item)
            if code and code not in self._stock_rows_cache
        ]
        if not unique_codes:
            return

        rows_by_code: dict[str, list[dict[str, Any]]] = {code: [] for code in unique_codes}
        try:
            with psycopg.connect(self.db_conn, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        WITH target AS (
                            SELECT unnest(%s::text[]) AS ts_code
                        )
                        SELECT
                            d.ts_code,
                            d.trade_date::text AS trade_date,
                            d.open,
                            d.high,
                            d.low,
                            d.close,
                            d.vol,
                            d.amount,
                            a.adj_factor,
                            b.turnover_rate,
                            b.volume_ratio,
                            b.pe_ttm,
                            b.pb,
                            b.total_mv,
                            b.circ_mv,
                            b.dv_ratio,
                            m.buy_sm_amount,
                            m.sell_sm_amount,
                            m.net_mf_amount AS net_amount_main,
                            m.buy_elg_amount,
                            m.sell_elg_amount,
                            ss.sentiment_score,
                            ss.bullish,
                            ss.bearish,
                            ss.relevant_posts
                        FROM target t
                        JOIN LATERAL (
                            SELECT *
                            FROM public.stock_daily sd
                            WHERE sd.ts_code = t.ts_code
                              AND sd.trade_date IS NOT NULL
                            ORDER BY sd.trade_date DESC
                            LIMIT 60
                        ) d ON TRUE
                        LEFT JOIN public.stock_adj_factor a
                          ON a.ts_code = d.ts_code
                         AND a.trade_date = d.trade_date
                        LEFT JOIN public.stock_daily_basic b
                          ON b.ts_code = d.ts_code
                         AND b.trade_date = d.trade_date
                        LEFT JOIN public.moneyflow m
                          ON m.ts_code = d.ts_code
                         AND to_char(m.trade_date, 'YYYYMMDD') = d.trade_date
                        LEFT JOIN LATERAL (
                            SELECT
                                AVG(sentiment_score) AS sentiment_score,
                                SUM(bullish) AS bullish,
                                SUM(bearish) AS bearish,
                                SUM(relevant_posts) AS relevant_posts
                            FROM sf.stock_social_sentiment s
                            WHERE s.ts_code = d.ts_code
                              AND s.trade_date = to_date(replace(d.trade_date::text, '-', ''), 'YYYYMMDD')
                        ) ss ON TRUE
                        ORDER BY d.ts_code, d.trade_date ASC
                        """,
                        (unique_codes,),
                    )
                    for row in cur.fetchall():
                        item = dict(row)
                        code = _canonical_ts_code(str(item.pop("ts_code")))
                        rows_by_code.setdefault(code, []).append(item)
        except Exception:
            return

        self._stock_rows_cache.update(rows_by_code)

    def _merge_realtime_latest_row(
        self,
        rows: list[dict[str, Any]],
        ts_code: str,
    ) -> list[dict[str, Any]]:
        meta = {
            "used_realtime_quote": False,
            "realtime_quote_time": None,
            "realtime_dimensions": [],
            "historical_dimensions": ["tech", "news", "fund", "data"],
        }
        self._last_realtime_quote_meta = meta

        code_without_suffix = _canonical_ts_code(ts_code).split(".", 1)[0]
        try:
            quotes = get_realtime_quotes([code_without_suffix])
        except Exception as exc:
            print(
                "[three_dimension] realtime quote fallback "
                f"ts_code={ts_code} error={type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return list(rows)

        quote = quotes[0] if quotes else None
        price = _safe_float(quote.get("price")) if quote else None
        if quote is None or price is None or price <= 0:
            return list(rows)

        merged_rows = [dict(row) for row in rows]
        quote_time = quote.get("time")
        quote_date = _quote_trade_date_key(quote)
        if quote_date is None:
            return list(rows)
        latest_date = _trade_date_key(merged_rows[-1].get("trade_date")) if merged_rows else ""

        open_price = _safe_float(quote.get("open")) or price
        high_price = _safe_float(quote.get("high")) or max(open_price, price)
        low_price = _safe_float(quote.get("low")) or min(open_price, price)
        volume = _safe_float(quote.get("volume")) or 0.0
        amount = _safe_float(quote.get("amount")) or 0.0

        realtime_dimensions = ["tech"]
        if merged_rows and quote_date == latest_date:
            latest = dict(merged_rows[-1])
            if _safe_float(latest.get("net_amount_main")) is not None:
                realtime_dimensions.append("fund")
            latest.update({
                "close": price,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "vol": volume,
                "amount": amount,
            })
            merged_rows[-1] = latest
        elif not latest_date or quote_date > latest_date:
            latest_adj = (
                _safe_float(merged_rows[-1].get("adj_factor"))
                if merged_rows else None
            ) or 1.0
            merged_rows.append({
                "trade_date": quote_date,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": price,
                "vol": volume,
                "amount": amount,
                "adj_factor": latest_adj,
                "turnover_rate": None,
                "volume_ratio": None,
                "pe_ttm": None,
                "pb": None,
                "total_mv": None,
                "circ_mv": None,
                "dv_ratio": None,
                "buy_sm_amount": None,
                "sell_sm_amount": None,
                "net_amount_main": None,
                "sentiment_score": None,
                "bullish": None,
                "bearish": None,
                "relevant_posts": None,
            })
        else:
            return merged_rows

        meta = {
            "used_realtime_quote": True,
            "realtime_quote_time": str(quote_time or ""),
            "realtime_dimensions": realtime_dimensions,
            "historical_dimensions": [
                dimension
                for dimension in ("tech", "news", "fund", "data")
                if dimension not in realtime_dimensions
            ],
        }
        self._last_realtime_quote_meta = meta
        return merged_rows

    def _adjusted_closes(self, rows: list[dict[str, Any]]) -> list[tuple[str, float, float]]:
        latest_adj = next(
            (
                _safe_float(row.get("adj_factor"))
                for row in reversed(rows)
                if _safe_float(row.get("adj_factor")) not in (None, 0.0)
            ),
            None,
        )
        if latest_adj is None or abs(latest_adj) < 1e-12:
            latest_adj = 1.0

        values: list[tuple[str, float, float]] = []
        for row in rows:
            close = _safe_float(row.get("close"))
            if close is None:
                continue
            adj = _safe_float(row.get("adj_factor")) or latest_adj
            adjusted = close * adj / latest_adj
            vol = _safe_float(row.get("vol")) or 0.0
            values.append((_trade_date_key(row.get("trade_date")), adjusted, vol))
        return values

    # ── Technical factor helpers ─────────────────────────────────────────
    @staticmethod
    def _calc_rsi(closes, period=6):
        if len(closes) < period + 1:
            return 50.0
        gains = losses = 0.0
        for i in range(-period, 0):
            diff = closes[i] - closes[i - 1]
            if diff > 0:
                gains += diff
            else:
                losses -= diff
        avg_gain = gains / period
        avg_loss = losses / period
        if avg_loss == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)

    @staticmethod
    def _calc_ema(data, period):
        if len(data) < period:
            return None
        multiplier = 2.0 / (period + 1)
        ema = float(data[0])
        for price in data[1:]:
            ema = (price - ema) * multiplier + ema
        return ema

    def _calc_macd_signal(self, closes):
        if len(closes) < 35:
            return 0.0
        ema12 = self._calc_ema(closes[-30:], 12)
        ema26 = self._calc_ema(closes[-35:], 26)
        if ema12 is None or ema26 is None:
            return 0.0
        dif = ema12 - ema26
        prev_ema12 = self._calc_ema(closes[-31:-1], 12)
        prev_ema26 = self._calc_ema(closes[-36:-1], 26)
        if prev_ema12 and prev_ema26:
            prev_dif = prev_ema12 - prev_ema26
            if dif > 0 and prev_dif <= 0:
                return 1.0   # 金叉
            if dif < 0 and prev_dif >= 0:
                return -1.0  # 死叉
            if dif > 0 and dif > prev_dif:
                return 0.5   # 红柱放大
            if dif < 0 and dif < prev_dif:
                return -0.5  # 绿柱放大
        return 0.0

    @staticmethod
    def _calc_bollinger_position(closes, period=20):
        if len(closes) < period:
            return 0.5
        recent = closes[-period:]
        ma = sum(recent) / period
        variance = sum((x - ma) ** 2 for x in recent) / period
        std = variance ** 0.5
        if std == 0:
            return 0.5
        bb_lower = ma - 2 * std
        bb_upper = ma + 2 * std
        position = (closes[-1] - bb_lower) / (bb_upper - bb_lower)
        return max(0.0, min(1.0, position))

    @staticmethod
    def _calc_volume_divergence(closes, volumes, lookback=5):
        if len(closes) < lookback + 1 or len(volumes) < lookback + 1:
            return 0.0
        avg_vol = sum(volumes[-lookback - 1:-1]) / lookback
        if avg_vol == 0:
            return 0.0
        recent_vol_shrink = volumes[-1] < avg_vol * 0.7
        recent_price_down = closes[-1] < closes[-lookback]
        recent_price_up = closes[-1] > closes[-lookback]
        if recent_price_down and recent_vol_shrink:
            return 1.0   # 底背离
        if recent_price_up and recent_vol_shrink:
            return -1.0  # 顶背离
        return 0.0

    def _calculate_tech_score(self, ts_code: str) -> float:
        rows = self._fetch_stock_rows(ts_code)
        prices = self._adjusted_closes(rows)
        trading_prices = [item for item in prices if item[2] > 0]
        if len(trading_prices) < 6:
            return 50.0

        latest_date, latest_close, latest_vol = trading_prices[-1]
        if latest_close <= 0 or latest_vol <= 0:
            return 50.0

        closes = [item[1] for item in trading_prices]
        vols = [item[2] for item in trading_prices]
        ret_5 = latest_close / closes[-6] - 1.0
        ret_20 = latest_close / closes[-21] - 1.0 if len(closes) >= 21 else ret_5
        ma20 = sum(closes[-20:]) / min(len(closes), 20)
        avg_vol20 = sum(vols[-20:]) / min(len(vols), 20)
        volume_ratio = latest_vol / avg_vol20 if avg_vol20 > 0 else 1.0

        momentum = 0.65 * math.tanh(ret_20 / 0.18) + 0.35 * math.tanh(ret_5 / 0.08)
        trend = math.tanh(((latest_close / ma20) - 1.0) / 0.08) if ma20 > 0 else 0.0
        activity = math.tanh((volume_ratio - 1.0) / 1.5)
        score = 50.0 + momentum * 22.0 + trend * 12.0 + activity * 6.0

        # ── Factor 1: RSI-6 超买超卖 ──
        rsi = self._calc_rsi(closes, 6)
        if rsi < 30:
            rsi_factor = (30 - rsi) / 30          # 0~1, 超卖加分
        elif rsi > 70:
            rsi_factor = -(rsi - 70) / 30          # -1~0, 超买减分
        else:
            rsi_factor = 0.0
        rsi_score = rsi_factor * 8.0               # ±8分

        # ── Factor 2: MACD 金叉/死叉 ──
        macd_signal = self._calc_macd_signal(closes)
        macd_score = macd_signal * 6.0             # ±6分

        # ── Factor 3: 布林带位置 ──
        bb_pos = self._calc_bollinger_position(closes)
        if bb_pos < 0.2:
            bb_score = (0.2 - bb_pos) / 0.2 * 5.0
        elif bb_pos > 0.8:
            bb_score = -(bb_pos - 0.8) / 0.2 * 5.0
        else:
            bb_score = 0.0

        # ── Factor 4: 量价背离 ──
        divergence = self._calc_volume_divergence(closes, vols)
        divergence_score = divergence * 4.0         # ±4分

        score = score + rsi_score + macd_score + bb_score + divergence_score
        return _clamp(score)

    def _calculate_news_bonus(self, ts_code: str) -> dict[str, Any]:
        ts_code = _canonical_ts_code(ts_code)
        try:
            news_rows = self._fetch_recent_news_for_bonus(ts_code)
        except Exception as exc:
            return self._neutral_news_bonus(
                f"读取近期新闻失败: {type(exc).__name__}: {exc}",
                fallback=True,
            )
        if not news_rows:
            return self._neutral_news_bonus("无近期相关新闻", news_count=0)
        if self._news_rows_are_neutralish(news_rows):
            return self._neutral_news_bonus(
                "近期新闻已有情绪分均为中性，跳过LLM消息加减分",
                news_count=len(news_rows),
                model="neutral-news-filter",
            )

        try:
            stock_name = self.get_stock_name(ts_code)
        except Exception:
            stock_name = ts_code

        response: dict[str, Any] = {}
        try:
            response = call_llm(
                self._build_news_bonus_prompt(ts_code, stock_name, news_rows),
                system_prompt=NEWS_BONUS_SYSTEM_PROMPT,
                max_tokens=700,
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            if not response.get("ok"):
                return self._neutral_news_bonus(
                    f"LLM调用失败: {response.get('error') or 'unknown'}",
                    news_count=len(news_rows),
                    fallback=True,
                    model=str(response.get("model") or ""),
                )
            parsed = self._parse_news_bonus_response(str(response.get("content") or ""))
            bonus = self._coerce_news_bonus(parsed)
            bonus.update({
                "news_count": len(news_rows),
                "model": str(response.get("model") or ""),
                "fallback": False,
            })
            return bonus
        except Exception as exc:
            return self._neutral_news_bonus(
                f"LLM消息加减分失败: {type(exc).__name__}: {exc}",
                news_count=len(news_rows),
                fallback=True,
                model=str(response.get("model") or "") if isinstance(response, dict) else "",
            )

    def _neutral_news_bonus(
        self,
        reasoning: str,
        *,
        news_count: int = 0,
        fallback: bool = False,
        model: str = "",
    ) -> dict[str, Any]:
        return {
            "sentiment": "neutral",
            "score": 0.0,
            "reasoning": reasoning[:200],
            "news_count": int(news_count),
            "model": model,
            "fallback": fallback,
        }

    def _news_rows_are_neutralish(self, news_rows: list[dict[str, Any]]) -> bool:
        """Skip LLM when upstream L1/L2 sentiment already says all news is neutral."""
        if not news_rows:
            return False

        scored: list[float] = []
        for row in news_rows:
            sentiment = str(row.get("sentiment") or "neutral").strip().lower()
            if sentiment in {"positive", "bullish", "利好", "看多"}:
                return False
            if sentiment in {"negative", "bearish", "利空", "看空"}:
                return False

            score = _safe_float(row.get("sentiment_score"))
            if score is not None:
                scored.append(score)
                if score < NEWS_BONUS_NEUTRAL_MIN_SCORE or score > NEWS_BONUS_NEUTRAL_MAX_SCORE:
                    return False

        if not scored:
            return True
        avg_score = sum(scored) / len(scored)
        return NEWS_BONUS_NEUTRAL_MIN_SCORE <= avg_score <= NEWS_BONUS_NEUTRAL_MAX_SCORE

    def _fetch_recent_news_for_bonus(self, ts_code: str) -> list[dict[str, Any]]:
        symbol = _canonical_ts_code(ts_code).split(".", 1)[0]
        with psycopg.connect(self.db_conn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        title,
                        source,
                        COALESCE(l2_sentiment, sentiment, 'neutral') AS sentiment,
                        COALESCE(l2_score, score)::float AS sentiment_score,
                        COALESCE(pub_date, created_at, updated_at) AS effective_time,
                        content
                    FROM public.news_data
                    WHERE COALESCE(pub_date, created_at, updated_at) >= (
                        NOW() - (%s::int * INTERVAL '1 day')
                    )
                      AND title IS NOT NULL
                      AND title <> ''
                      AND (
                            %s = ANY(COALESCE(stock_codes, ARRAY[]::text[]))
                         OR stock_codes::text LIKE %s
                         OR stocks::text LIKE %s
                         OR stocks::text LIKE %s
                      )
                    ORDER BY COALESCE(pub_date, created_at, updated_at) DESC,
                             updated_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    (
                        NEWS_BONUS_LOOKBACK_DAYS,
                        ts_code,
                        f"%{ts_code}%",
                        f"%{ts_code}%",
                        f"%{symbol}%",
                        NEWS_BONUS_LIMIT,
                    ),
                )
                return [dict(row) for row in cur.fetchall()]

    def _build_news_bonus_prompt(
        self,
        ts_code: str,
        stock_name: str,
        news_rows: list[dict[str, Any]],
    ) -> str:
        items = []
        for index, row in enumerate(news_rows):
            title = str(row.get("title") or "").strip()
            content = re.sub(r"\s+", " ", str(row.get("content") or "").strip())
            items.append({
                "index": index,
                "title": title[:160],
                "source": str(row.get("source") or "")[:40],
                "time": str(row.get("effective_time") or "")[:32],
                "existing_sentiment": str(row.get("sentiment") or "neutral")[:30],
                "existing_score": _safe_float(row.get("sentiment_score")),
                "summary": content[:260],
            })
        return (
            "请根据以下近期新闻判断消息面对该股票的短线利好/利空程度，并给出加减分。\n"
            "评分锚点：强利好+40，中等利好+20，轻微利好+5，中性0，"
            "轻微利空-5，中等利空-20，强利空-40。\n"
            '返回JSON格式：{"sentiment":"bullish","score":20,"reasoning":"一句话理由"}。\n'
            f"股票：{ts_code} {stock_name}\n"
            f"新闻：{json.dumps(items, ensure_ascii=False)}"
        )

    def _parse_news_bonus_response(self, content: str) -> dict[str, Any]:
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content, flags=re.S)
            if not match:
                return {}
            try:
                payload = json.loads(match.group(0))
            except json.JSONDecodeError:
                return {}
        return payload if isinstance(payload, dict) else {}

    def _coerce_news_bonus(self, payload: dict[str, Any]) -> dict[str, Any]:
        score = _safe_float(payload.get("score"))
        if score is None:
            score = 0.0
        score = max(-40.0, min(40.0, score))

        sentiment = str(payload.get("sentiment") or "").strip().lower()
        if sentiment not in {"bullish", "bearish", "neutral"}:
            if score >= 1.0:
                sentiment = "bullish"
            elif score <= -1.0:
                sentiment = "bearish"
            else:
                sentiment = "neutral"
        if sentiment == "bullish":
            score = abs(score)
        elif sentiment == "bearish":
            score = -abs(score)
        else:
            score = 0.0

        reasoning = str(payload.get("reasoning") or payload.get("reason") or "").strip()
        if not reasoning:
            reasoning = "LLM未提供明确理由"
        return {
            "sentiment": sentiment,
            "score": round(score, 2),
            "reasoning": reasoning[:200],
        }

    def _calculate_news_score_detail(self, ts_code: str) -> tuple[float, bool]:
        rows = self._fetch_stock_rows(ts_code)
        sentiment_rows = []
        for index, row in enumerate(rows):
            sentiment = _safe_float(row.get("sentiment_score"))
            bullish = _safe_float(row.get("bullish"))
            bearish = _safe_float(row.get("bearish"))
            posts = _safe_float(row.get("relevant_posts")) or 0.0

            bullish = max(bullish or 0.0, 0.0)
            bearish = max(bearish or 0.0, 0.0)
            directional_total = bullish + bearish
            if directional_total <= 0 and posts <= 0:
                # 爬虫抓到了这只股票（行存在），但无方向性数据：若 sentiment_score 有值，
                # 视为有效信号；否则确认无数据，跳过。
                if sentiment is None:
                    continue
                # sentiment_score 有值（含 0=中性）→ 视为有效数据点
            if directional_total > 0:
                bb_score = bullish / directional_total * 100.0
                if directional_total < 3.0 or bullish == 0.0 or bearish == 0.0:
                    one_sided = bullish == 0.0 or bearish == 0.0
                    effective_total = min(directional_total, 2.0) if one_sided else directional_total
                    confidence = min(1.0, effective_total / 3.0)
                    sentiment = 50.0 + (bb_score - 50.0) * confidence
                else:
                    sentiment = bb_score
            elif sentiment is not None and sentiment < 0.0:
                # 负分（看空情绪）映射到 50 以下
                sentiment = (sentiment + 100.0) / 2.0
            elif sentiment is not None and sentiment > 0.0:
                # 正分（看多情绪）映射到 50 以上；sentiment_score 范围约 [0,100]
                sentiment = 50.0 + sentiment / 2.0
            else:
                # sentiment == 0.0：已确认有行（爬虫覆盖），视为中性有效数据
                sentiment = 50.0
            sentiment_rows.append((index, _clamp(sentiment), max(posts, 0.0)))

        if not sentiment_rows:
            return 50.0, False

        last_index = max(item[0] for item in sentiment_rows)
        weighted_sum = 0.0
        total_weight = 0.0
        for index, sentiment, posts in sentiment_rows[-20:]:
            age = last_index - index
            recency_weight = max(0.35, 1.0 - age / 20.0)
            post_weight = 1.0 + min(math.sqrt(posts), 8.0) / 8.0
            weight = recency_weight * post_weight
            weighted_sum += sentiment * weight
            total_weight += weight
        return (weighted_sum / total_weight if total_weight else 50.0), True

    def _calculate_fund_score(self, ts_code: str) -> float:
        rows = self._fetch_stock_rows(ts_code)
        flow_rows = []
        elg_data = []  # (elg_net, total_amount) per day
        closes = []
        vols = []
        for row in rows:
            net_main = _safe_float(row.get("net_amount_main"))
            amount = _safe_float(row.get("amount"))
            vol = _safe_float(row.get("vol")) or 0.0
            close = _safe_float(row.get("close"))
            if net_main is None or amount is None or amount <= 0 or vol <= 0:
                continue
            flow_rows.append(net_main / amount * 100.0)
            # 特大单净流入
            buy_elg = _safe_float(row.get("buy_elg_amount"))
            sell_elg = _safe_float(row.get("sell_elg_amount"))
            if buy_elg is not None and sell_elg is not None:
                elg_data.append((buy_elg - sell_elg, amount))
            # 收盘价和成交量（量价配合用）
            if close is not None:
                closes.append(close)
            vols.append(vol)

        if not flow_rows:
            return 50.0

        recent = flow_rows[-5:]
        avg_main_pct = sum(recent) / len(recent)
        last_main_pct = recent[-1]
        positive_ratio = sum(1 for value in recent if value > 0) / len(recent)
        fund_raw = (
            50.0
            + math.tanh(avg_main_pct / 8.0) * 24.0
            + math.tanh(last_main_pct / 10.0) * 10.0
            + (positive_ratio - 0.5) * 16.0
        )

        # ── 因子 1：特大单净流入占比（权重约 fund_score 的 15%）──
        try:
            if elg_data:
                last_elg_net, last_total_amount = elg_data[-1]
                if last_elg_net is not None and last_total_amount and last_total_amount > 0:
                    elg_ratio = last_elg_net / last_total_amount
                    elg_factor = math.tanh(elg_ratio / 0.1)  # 标准化
                    fund_raw += elg_factor * 8.0  # ±8 分
        except Exception:
            pass

        # ── 因子 2：量价配合（权重约 fund_score 的 10%）──
        try:
            if len(closes) >= 2 and len(vols) >= 2:
                close_today = closes[-1]
                close_prev = closes[-2]
                vol_today = vols[-1]
                vol_prev = vols[-2]
                if close_prev and vol_prev and vol_prev > 0:
                    price_up = close_today > close_prev
                    vol_up = vol_today > vol_prev * 1.2  # 放量 20%+
                    price_down = close_today < close_prev
                    vol_down_shrink = vol_today < vol_prev * 0.8  # 缩量 20%+

                    if price_up and vol_up:
                        vp_score = 6.0   # 放量上涨：强势
                    elif price_down and vol_down_shrink:
                        vp_score = 3.0   # 缩量下跌：抛压减弱
                    elif price_down and vol_up:
                        vp_score = -6.0  # 放量下跌：弱势
                    elif price_up and not vol_up:
                        vp_score = -3.0  # 缩量上涨：跟风不足
                    else:
                        vp_score = 0.0
                    fund_raw += vp_score
        except Exception:
            pass

        return _clamp(fund_raw)

    def _calculate_data_score(self, ts_code: str) -> float:
        market_data_score = self._calculate_market_data_score(ts_code)
        return market_data_score

    def _calculate_market_data_score(self, ts_code: str) -> float:
        rows = self._fetch_stock_rows(ts_code)
        basic_rows = [
            row for row in rows
            if any(row.get(key) is not None for key in ("turnover_rate", "volume_ratio", "pe_ttm", "pb", "total_mv", "circ_mv", "dv_ratio"))
        ]
        if not basic_rows:
            return 50.0

        latest = basic_rows[-1]
        components: list[float] = []

        turnover = _safe_float(latest.get("turnover_rate"))
        volume_ratio = _safe_float(latest.get("volume_ratio"))
        if turnover is not None or volume_ratio is not None:
            liquidity = 50.0
            if turnover is not None:
                liquidity += math.tanh((turnover - 2.0) / 4.0) * 15.0
            if volume_ratio is not None:
                liquidity += math.tanh((volume_ratio - 1.0) / 1.5) * 10.0
            components.append(_clamp(liquidity))

        valuation_parts: list[float] = []
        pe_ttm = _safe_float(latest.get("pe_ttm"))
        pb = _safe_float(latest.get("pb"))
        dv_ratio = _safe_float(latest.get("dv_ratio"))
        if pe_ttm is not None and pe_ttm > 0:
            valuation_parts.append(_clamp(72.0 - abs(pe_ttm - 25.0) * 0.8))
        if pb is not None and pb > 0:
            valuation_parts.append(_clamp(68.0 - abs(pb - 2.5) * 5.0))
        if dv_ratio is not None and dv_ratio > 0:
            valuation_parts.append(_clamp(50.0 + min(dv_ratio, 5.0) * 5.0))
        if valuation_parts:
            components.append(sum(valuation_parts) / len(valuation_parts))

        total_mv = _safe_float(latest.get("total_mv"))
        circ_mv = _safe_float(latest.get("circ_mv"))
        market_value = circ_mv if circ_mv is not None else total_mv
        if market_value is not None and market_value > 0:
            components.append(_clamp(50.0 + math.tanh((math.log10(market_value) - 5.0) / 1.2) * 10.0))

        return sum(components) / len(components) if components else 50.0

    def _calculate_fundamental_quality_score(self, ts_code: str) -> float | None:
        ts_code = _canonical_ts_code(ts_code)
        try:
            rows = self._fetch_financial_quality_rows(ts_code)
        except Exception as exc:
            print(
                "[three_dimension] financial_quality fallback "
                f"ts_code={ts_code} error={type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            return None
        if not rows:
            return None

        latest = rows[0]
        components: list[float] = []

        roe = _safe_float(latest.get("roe"))
        if roe is not None:
            components.append(_clamp(50.0 + math.tanh((roe - 8.0) / 10.0) * 22.0))

        net_margin = _safe_float(latest.get("netprofit_margin"))
        if net_margin is not None:
            components.append(_clamp(50.0 + math.tanh((net_margin - 8.0) / 12.0) * 16.0))

        gross_margin = _safe_float(latest.get("grossprofit_margin"))
        if gross_margin is not None:
            components.append(_clamp(50.0 + math.tanh((gross_margin - 25.0) / 20.0) * 12.0))

        year_ago = self._same_period_year_ago(rows, latest)
        if year_ago:
            revenue_yoy = self._growth_pct(latest.get("revenue"), year_ago.get("revenue"))
            profit_yoy = self._growth_pct(latest.get("n_income"), year_ago.get("n_income"))
            if revenue_yoy is not None:
                components.append(_clamp(50.0 + math.tanh(revenue_yoy / 25.0) * 20.0))
            if profit_yoy is not None:
                components.append(_clamp(50.0 + math.tanh(profit_yoy / 30.0) * 24.0))

        total_assets = _safe_float(latest.get("total_assets"))
        total_liab = _safe_float(latest.get("total_liab"))
        if total_assets is not None and total_assets > 0 and total_liab is not None:
            debt_ratio = total_liab / total_assets
            components.append(_clamp(50.0 + math.tanh((0.62 - debt_ratio) / 0.25) * 14.0))

        cfo = _safe_float(latest.get("n_cashflow_act"))
        profit = _safe_float(latest.get("n_income"))
        if cfo is not None and profit is not None and profit > 0:
            components.append(_clamp(50.0 + math.tanh((cfo / profit - 0.8) / 1.0) * 14.0))

        return sum(components) / len(components) if components else None

    def _fetch_financial_quality_rows(self, ts_code: str) -> list[dict[str, Any]]:
        with psycopg.connect(self.db_conn, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH income_rows AS (
                        SELECT
                            ts_code,
                            left(replace(end_date::text, '-', ''), 8) AS end_date_key,
                            revenue,
                            COALESCE(n_income_attr_p, n_income) AS n_income
                        FROM public.income
                        WHERE ts_code = %s
                          AND end_date IS NOT NULL
                    )
                    SELECT
                        i.end_date_key AS end_date,
                        i.revenue,
                        i.n_income,
                        fi.roe,
                        fi.netprofit_margin,
                        fi.grossprofit_margin,
                        b.total_assets,
                        b.total_liab,
                        NULL::numeric AS n_cashflow_act
                    FROM income_rows i
                    LEFT JOIN public.stock_fina_indicator fi
                      ON fi.ts_code = i.ts_code
                     AND left(replace(fi.end_date::text, '-', ''), 8) = i.end_date_key
                    LEFT JOIN public.balancesheet b
                      ON b.ts_code = i.ts_code
                     AND left(replace(b.end_date::text, '-', ''), 8) = i.end_date_key
                    ORDER BY i.end_date_key DESC
                    LIMIT 12
                    """,
                    (ts_code,),
                )
                return [dict(row) for row in cur.fetchall()]

    def _same_period_year_ago(self, rows: list[dict[str, Any]], latest: dict[str, Any]) -> dict[str, Any] | None:
        latest_end = str(latest.get("end_date") or "")
        if len(latest_end) < 8 or not latest_end[:4].isdigit():
            return None
        target = f"{int(latest_end[:4]) - 1}{latest_end[4:]}"
        for row in rows[1:]:
            if str(row.get("end_date") or "") == target:
                return row
        return None

    def _growth_pct(self, current: Any, previous: Any) -> float | None:
        current_v = _safe_float(current)
        previous_v = _safe_float(previous)
        if current_v is None or previous_v is None or previous_v <= 0:
            return None
        return (current_v / previous_v - 1.0) * 100.0
