# -*- coding: utf-8 -*-
"""通用数据访问骨架，默认支持纯内存行情。"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.backtest.core.dependencies import require_pandas


def _normalize_date(value: Any) -> str:
    if isinstance(value, str):
        return value
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    raise TypeError(f"unsupported trade date: {value!r}")


def create_demo_price_data() -> dict[str, dict[str, dict[str, float]]]:
    """创建最小可运行的内存行情样本。"""
    return {
        "AAA": {
            "2024-01-02": {"open": 10.0, "close": 10.0},
            "2024-01-03": {"open": 10.2, "close": 10.8},
            "2024-01-04": {"open": 10.9, "close": 11.2},
            "2024-01-05": {"open": 11.3, "close": 11.0},
            "2024-01-08": {"open": 11.0, "close": 10.6},
        },
        "BBB": {
            "2024-01-02": {"open": 8.0, "close": 8.0},
            "2024-01-03": {"open": 8.1, "close": 8.2},
            "2024-01-04": {"open": 8.4, "close": 8.7},
            "2024-01-05": {"open": 8.8, "close": 9.2},
            "2024-01-08": {"open": 9.3, "close": 9.6},
        },
        "CCC": {
            "2024-01-02": {"open": 12.0, "close": 12.0},
            "2024-01-03": {"open": 11.9, "close": 11.7},
            "2024-01-04": {"open": 11.5, "close": 11.1},
            "2024-01-05": {"open": 11.0, "close": 10.6},
            "2024-01-08": {"open": 10.5, "close": 10.1},
        },
    }


def _compact_date(value: Any) -> str:
    return _normalize_date(value).replace("-", "")


def _display_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
    return text or None


def _open_connection(conn: psycopg.Connection | None = None) -> tuple[psycopg.Connection, bool]:
    if conn is not None:
        return conn, False
    return psycopg.connect(get_db_url(), row_factory=dict_row, connect_timeout=5), True


def _fetch_adjusted_close(conn: psycopg.Connection, ts_code: str, trade_date: str | None) -> float | None:
    if not trade_date:
        return None

    compact_trade_date = _compact_date(trade_date)
    sql = """
        SELECT
            CASE
                WHEN d.close IS NULL THEN NULL
                ELSE d.close::float * COALESCE(a.adj_factor::float, 1.0)
            END AS adj_close
        FROM public.stock_daily d
        LEFT JOIN public.stock_adj_factor a
            ON a.ts_code = d.ts_code
           AND REPLACE(a.trade_date::text, '-', '') = REPLACE(d.trade_date::text, '-', '')
        WHERE d.ts_code = %s
          AND REPLACE(d.trade_date::text, '-', '') = %s
        LIMIT 1
    """

    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, (ts_code, compact_trade_date))
            row = cur.fetchone()
            value = row["adj_close"] if row else None
            return float(value) if value is not None else None
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
        if not _connection_healthy(conn):
            conn.rollback()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT close::float
                FROM public.stock_daily
                WHERE ts_code = %s
                  AND REPLACE(trade_date::text, '-', '') = %s
                LIMIT 1
                """,
                (ts_code, compact_trade_date),
            )
            row = cur.fetchone()
            if not row:
                return None
            value = row[0] if isinstance(row, tuple) else row.get("close")
            return float(value) if value is not None else None


def _connection_healthy(conn: psycopg.Connection) -> bool:
    """Return whether the connection can run a simple statement."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True
    except psycopg.Error:
        return False


def fetch_trading_dates(conn, base_date: str, n: int) -> str | None:
    """
    返回 base_date 之后第 n 个交易日的日期（字符串 YYYY-MM-DD）
    """

    if n < 0:
        raise ValueError("n 必须大于等于 0")
    if n == 0:
        return _display_date(base_date)

    db, should_close = _open_connection(conn)
    try:
        with db.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT trade_date
                FROM (
                    SELECT DISTINCT REPLACE(trade_date::text, '-', '') AS trade_date
                    FROM public.stock_daily
                    WHERE REPLACE(trade_date::text, '-', '') > %s
                ) trading_days
                ORDER BY trade_date ASC
                OFFSET %s
                LIMIT 1
                """,
                (_compact_date(base_date), n - 1),
            )
            row = cur.fetchone()
            return _display_date(row["trade_date"]) if row else None
    finally:
        if should_close:
            db.close()


def get_score_at_date(conn, ts_code: str, date: str) -> dict[str, float]:
    """
    查询某只股票在指定日期的评分快照
    返回 dict：{trend_score, pnl_score, total_score}
    """

    compact_trade_date = _compact_date(date)
    db, should_close = _open_connection(conn)
    try:
        with db.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                WITH score_row AS (
                    SELECT COALESCE(total_score, 50)::float AS total_score
                    FROM public.stock_score
                    WHERE ts_code = %s
                      AND REPLACE(trade_date::text, '-', '') <= %s
                    ORDER BY REPLACE(trade_date::text, '-', '') DESC, created_at DESC NULLS LAST
                    LIMIT 1
                ),
                pnl_row AS (
                    SELECT
                        pnl_score::float AS pnl_score,
                        CASE
                            WHEN components IS NULL THEN NULL
                            WHEN jsonb_typeof(components) = 'object'
                                THEN NULLIF(components ->> 'trend_score', '')::float
                            ELSE NULL
                        END AS trend_score
                    FROM public.stock_pnl_factor_daily
                    WHERE ts_code = %s
                      AND REPLACE(trade_date::text, '-', '') <= %s
                    ORDER BY REPLACE(trade_date::text, '-', '') DESC, created_at DESC NULLS LAST
                    LIMIT 1
                )
                SELECT
                    COALESCE(p.trend_score, 50)::float AS trend_score,
                    COALESCE(p.pnl_score, 50)::float AS pnl_score,
                    COALESCE(s.total_score, 50)::float AS total_score
                FROM (SELECT 1) anchor
                LEFT JOIN score_row s ON TRUE
                LEFT JOIN pnl_row p ON TRUE
                """,
                (ts_code, compact_trade_date, ts_code, compact_trade_date),
            )
            row = cur.fetchone() or {}
            return {
                "trend_score": float(row.get("trend_score", 50.0) or 50.0),
                "pnl_score": float(row.get("pnl_score", 50.0) or 50.0),
                "total_score": float(row.get("total_score", 50.0) or 50.0),
            }
    finally:
        if should_close:
            db.close()


def fetch_pool_and_prices(conn, start_date: str, end_date: str, periods: Iterable[int] = (10, 20, 30)):
    """
    从 pool_recommend + stock_daily + stock_score 查询：
    - 入池日基准价格（复权收盘价）
    - 10/20/30日后复权收盘价
    - 入池日趋势分、盈亏分、综合分
    返回 DataFrame，含列：ts_code, name, entry_date, trend_score, pnl_score, total_score,
                            ret_10d, ret_20d, ret_30d
    """

    pd = require_pandas("fetch_pool_and_prices")
    period_list = [int(item) for item in dict.fromkeys(periods) if int(item) > 0]
    ordered_columns = [
        "ts_code",
        "name",
        "entry_date",
        "trend_score",
        "pnl_score",
        "total_score",
        *[f"ret_{period}d" for period in period_list],
    ]

    db, should_close = _open_connection(conn)
    try:
        with db.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                WITH pool_rows AS (
                    SELECT
                        pr.ts_code,
                        COALESCE(NULLIF(pr.name, ''), pr.ts_code) AS name,
                        REPLACE(pr.created_at::date::text, '-', '') AS entry_date
                    FROM public.pool_recommend pr
                    WHERE pr.created_at::date BETWEEN %s::date AND %s::date
                )
                SELECT
                    p.ts_code,
                    p.name,
                    p.entry_date,
                    CASE
                        WHEN d.close IS NULL THEN NULL
                        ELSE d.close::float * COALESCE(a.adj_factor::float, 1.0)
                    END AS base_price,
                    COALESCE(pnl_row.trend_score, 50)::float AS trend_score,
                    COALESCE(pnl_row.pnl_score, 50)::float AS pnl_score,
                    COALESCE(score_row.total_score, 50)::float AS total_score
                FROM pool_rows p
                LEFT JOIN public.stock_daily d
                    ON d.ts_code = p.ts_code
                   AND REPLACE(d.trade_date::text, '-', '') = p.entry_date
                LEFT JOIN public.stock_adj_factor a
                    ON a.ts_code = p.ts_code
                   AND REPLACE(a.trade_date::text, '-', '') = p.entry_date
                LEFT JOIN LATERAL (
                    SELECT COALESCE(total_score, 50)::float AS total_score
                    FROM public.stock_score
                    WHERE ts_code = p.ts_code
                      AND REPLACE(trade_date::text, '-', '') <= p.entry_date
                    ORDER BY REPLACE(trade_date::text, '-', '') DESC, created_at DESC NULLS LAST
                    LIMIT 1
                ) score_row ON TRUE
                LEFT JOIN LATERAL (
                    SELECT
                        pnl_score::float AS pnl_score,
                        CASE
                            WHEN components IS NULL THEN NULL
                            WHEN jsonb_typeof(components) = 'object'
                                THEN NULLIF(components ->> 'trend_score', '')::float
                            ELSE NULL
                        END AS trend_score
                    FROM public.stock_pnl_factor_daily
                    WHERE ts_code = p.ts_code
                      AND REPLACE(trade_date::text, '-', '') <= p.entry_date
                    ORDER BY REPLACE(trade_date::text, '-', '') DESC, created_at DESC NULLS LAST
                    LIMIT 1
                ) pnl_row ON TRUE
                ORDER BY p.entry_date ASC, p.ts_code ASC
                """,
                (_display_date(start_date), _display_date(end_date)),
            )
            pool_rows = cur.fetchall()

        if not pool_rows:
            return pd.DataFrame(columns=ordered_columns)

        df = pd.DataFrame(pool_rows)
        if df.empty:
            return pd.DataFrame(columns=ordered_columns)

        df["entry_date"] = df["entry_date"].astype(str).str.replace("-", "", regex=False)
        df["base_price"] = pd.to_numeric(df["base_price"], errors="coerce")
        for column in ("trend_score", "pnl_score", "total_score"):
            df[column] = pd.to_numeric(df[column], errors="coerce")

        unique_entry_dates = pd.Index(sorted(df["entry_date"].dropna().astype(str).unique()))
        min_entry_date = unique_entry_dates.min() if len(unique_entry_dates) else None

        if period_list and min_entry_date:
            with db.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT DISTINCT REPLACE(trade_date::text, '-', '') AS trade_date
                    FROM public.stock_daily
                    WHERE REPLACE(trade_date::text, '-', '') > %s
                    ORDER BY trade_date ASC
                    """,
                    (min_entry_date,),
                )
                trading_days = pd.Index(str(row["trade_date"]) for row in cur.fetchall())

            if len(trading_days):
                base_positions = trading_days.searchsorted(unique_entry_dates, side="right")

                target_maps: list[pd.DataFrame] = []
                target_dates: set[str] = set()
                for period in period_list:
                    target_column = f"target_{period}d"
                    mapped_dates: list[str | None] = []
                    indexes = base_positions + period - 1
                    for idx in indexes:
                        if 0 <= idx < len(trading_days):
                            target_value = str(trading_days[idx])
                            mapped_dates.append(target_value)
                            target_dates.add(target_value)
                        else:
                            mapped_dates.append(None)
                    target_maps.append(
                        pd.DataFrame(
                            {
                                "entry_date": unique_entry_dates,
                                target_column: mapped_dates,
                            }
                        )
                    )

                for mapping in target_maps:
                    df = df.merge(mapping, on="entry_date", how="left")

                if target_dates:
                    with db.cursor(row_factory=dict_row) as cur:
                        cur.execute(
                            """
                            SELECT
                                d.ts_code,
                                REPLACE(d.trade_date::text, '-', '') AS trade_date,
                                CASE
                                    WHEN d.close IS NULL THEN NULL
                                    ELSE d.close::float * COALESCE(a.adj_factor::float, 1.0)
                                END AS adj_close
                            FROM public.stock_daily d
                            LEFT JOIN public.stock_adj_factor a
                                ON a.ts_code = d.ts_code
                               AND REPLACE(a.trade_date::text, '-', '') = REPLACE(d.trade_date::text, '-', '')
                            WHERE d.ts_code = ANY(%s)
                              AND REPLACE(d.trade_date::text, '-', '') = ANY(%s)
                            """,
                            (sorted(df["ts_code"].dropna().astype(str).unique()), sorted(target_dates)),
                        )
                        price_rows = cur.fetchall()

                    price_df = pd.DataFrame(price_rows)
                    if not price_df.empty:
                        price_df["trade_date"] = price_df["trade_date"].astype(str)
                        price_df["adj_close"] = pd.to_numeric(price_df["adj_close"], errors="coerce")

                        for period in period_list:
                            target_column = f"target_{period}d"
                            price_column = f"price_{period}d"
                            df = df.merge(
                                price_df.rename(
                                    columns={
                                        "trade_date": target_column,
                                        "adj_close": price_column,
                                    }
                                ),
                                on=["ts_code", target_column],
                                how="left",
                            )
                            column = f"ret_{period}d"
                            df[column] = (df[price_column] / df["base_price"] - 1.0) * 100.0
                            df.loc[df["base_price"].isna() | (df["base_price"] == 0) | df[price_column].isna(), column] = None
                    else:
                        for period in period_list:
                            df[f"ret_{period}d"] = None
                else:
                    for period in period_list:
                        df[f"ret_{period}d"] = None
            else:
                for period in period_list:
                    df[f"ret_{period}d"] = None

        df["entry_date"] = df["entry_date"].map(_display_date)
        return df.reindex(columns=ordered_columns)
    finally:
        if should_close:
            db.close()


class BacktestDataFetcher:
    """行情、交易日和扩展元数据访问器。"""

    def __init__(
        self,
        price_data: dict[str, dict[str, dict[str, float]]] | None = None,
        trading_dates: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.price_data = deepcopy(price_data or create_demo_price_data())
        self.metadata = deepcopy(metadata or {})
        self._prices_by_date = defaultdict(dict)

        for symbol, date_map in self.price_data.items():
            for trade_date, row in date_map.items():
                normalized = _normalize_date(trade_date)
                payload = dict(row)
                payload.setdefault("close", payload.get("price"))
                payload.setdefault("open", payload["close"])
                self._prices_by_date[normalized][symbol] = payload

        available_dates = sorted(self._prices_by_date)
        if trading_dates:
            available_dates = sorted({_normalize_date(item) for item in trading_dates} | set(available_dates))
        self.trading_dates = available_dates

    def get_trading_dates(self, start_date: str | None = None, end_date: str | None = None) -> list[str]:
        dates = list(self.trading_dates)
        if start_date:
            dates = [item for item in dates if item >= _normalize_date(start_date)]
        if end_date:
            dates = [item for item in dates if item <= _normalize_date(end_date)]
        return dates

    def get_price_row(self, symbol: str, trade_date: str) -> dict[str, float] | None:
        return deepcopy(self._prices_by_date.get(_normalize_date(trade_date), {}).get(symbol))

    def get_price(self, symbol: str, trade_date: str, field: str = "close") -> float | None:
        row = self.get_price_row(symbol, trade_date)
        if not row:
            return None
        value = row.get(field)
        return float(value) if value is not None else None

    def get_latest_price(self, symbol: str, trade_date: str, field: str = "close") -> float | None:
        target = _normalize_date(trade_date)
        for current_date in reversed(self.trading_dates):
            if current_date > target:
                continue
            value = self.get_price(symbol, current_date, field=field)
            if value is not None:
                return value
        return None

    def get_symbols(self, trade_date: str | None = None) -> list[str]:
        if trade_date is None:
            return sorted(self.price_data)
        return sorted(self._prices_by_date.get(_normalize_date(trade_date), {}))

    def get_market_snapshot(self, trade_date: str) -> dict[str, dict[str, float]]:
        return deepcopy(self._prices_by_date.get(_normalize_date(trade_date), {}))

    def get_metadata(self, key: str, default: Any = None) -> Any:
        return deepcopy(self.metadata.get(key, default))

    def set_metadata(self, key: str, value: Any) -> None:
        self.metadata[key] = deepcopy(value)

    @staticmethod
    def generate_weekday_dates(start_date: str, count: int) -> list[str]:
        base = datetime.strptime(start_date, "%Y-%m-%d")
        dates: list[str] = []
        current = base
        while len(dates) < count:
            if current.weekday() < 5:
                dates.append(current.strftime("%Y-%m-%d"))
            current += timedelta(days=1)
        return dates
