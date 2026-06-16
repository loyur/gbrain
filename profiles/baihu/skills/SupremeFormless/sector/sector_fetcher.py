"""Database fetcher for sector money flow, theme heat, and news heat."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

from skills.SupremeFormless.core.settings import get_db

from .models import SectorDailySnapshot, SectorDataset, SectorIdentity


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean_text(value: Any) -> str:
    return str(value or "").replace("\x00", "").strip()


def _trade_date_key(value: Any) -> str:
    return _clean_text(value).replace("-", "")[:8]


class SectorFetcher:
    """Read sector observations from PostgreSQL."""

    def __init__(self, conn_factory: Callable[[], Any] = get_db, lookback_days: int = 80, news_limit: int = 500):
        self.conn_factory = conn_factory
        self.lookback_days = lookback_days
        self.news_limit = news_limit

    def fetch(self, trade_date: str | None = None) -> list[SectorDataset]:
        conn = self.conn_factory()
        cur = conn.cursor()
        try:
            target_date = trade_date or self._latest_trade_date(cur)
            if not target_date:
                return []
            moneyflow_rows = self._fetch_moneyflow_rows(cur, target_date)
            datasets = self._build_datasets(moneyflow_rows, target_date)
            topic_map = self._fetch_topic_map(conn, cur, target_date)
            news_heat = self._fetch_news_heat(conn, cur, target_date, [item.identity.name for item in datasets])
            for dataset in datasets:
                topic = dict(topic_map.get(dataset.identity.code) or topic_map.get(dataset.identity.name) or {})
                topic["news_heat"] = float(news_heat.get(dataset.identity.name, 0))
                dataset.topic.update(topic)
            return datasets
        finally:
            try:
                cur.close()
            finally:
                close = getattr(conn, "close", None)
                if callable(close):
                    close()

    def _latest_trade_date(self, cur: Any) -> str | None:
        cur.execute("SELECT MAX(trade_date) FROM public.moneyflow_ind_dc")
        row = cur.fetchone()
        return _clean_text(row[0]) if row and row[0] else None

    def _fetch_moneyflow_rows(self, cur: Any, target_date: str) -> list[tuple[Any, ...]]:
        cur.execute(
            """
            SELECT trade_date, content_type, ts_code, name, close, pct_change,
                   net_amount, net_amount_rate, buy_elg_amount, buy_elg_amount_rate,
                   buy_lg_amount, buy_lg_amount_rate, buy_md_amount, buy_sm_amount
            FROM public.moneyflow_ind_dc
            WHERE trade_date <= %s
              AND content_type IN ('行业', '概念', '地域')
              AND trade_date >= to_char(to_date(%s, 'YYYYMMDD') - (%s || ' days')::interval, 'YYYYMMDD')
            ORDER BY ts_code, name, trade_date
            """,
            (target_date, target_date, self.lookback_days),
        )
        return list(cur.fetchall())

    def _build_datasets(self, rows: list[tuple[Any, ...]], target_date: str) -> list[SectorDataset]:
        grouped: dict[str, list[SectorDailySnapshot]] = defaultdict(list)
        identities: dict[str, SectorIdentity] = {}
        for row in rows:
            (
                trade_date,
                content_type,
                ts_code,
                name,
                close,
                pct_change,
                net_amount,
                net_amount_rate,
                buy_elg_amount,
                buy_elg_amount_rate,
                buy_lg_amount,
                buy_lg_amount_rate,
                buy_md_amount,
                buy_sm_amount,
            ) = row
            code = _clean_text(ts_code) or _clean_text(name)
            sector_name = _clean_text(name) or code
            if not code or not sector_name:
                continue
            identities[code] = SectorIdentity(
                code=code,
                name=sector_name,
                content_type=_clean_text(content_type) or "未知",
            )
            grouped[code].append(
                SectorDailySnapshot(
                    trade_date=_clean_text(trade_date),
                    close=_to_float(close),
                    pct_change=_to_float(pct_change),
                    net_amount=_to_float(net_amount),
                    net_amount_rate=_to_float(net_amount_rate),
                    buy_elg_amount=_to_float(buy_elg_amount),
                    buy_elg_amount_rate=_to_float(buy_elg_amount_rate),
                    buy_lg_amount=_to_float(buy_lg_amount),
                    buy_lg_amount_rate=_to_float(buy_lg_amount_rate),
                    buy_md_amount=_to_float(buy_md_amount),
                    buy_sm_amount=_to_float(buy_sm_amount),
                )
            )

        datasets: list[SectorDataset] = []
        for code, daily in grouped.items():
            daily = sorted(daily, key=lambda item: item.trade_date)
            if not daily or daily[-1].trade_date != target_date:
                continue
            datasets.append(
                SectorDataset(
                    identity=identities[code],
                    trade_date=target_date,
                    daily=daily,
                    topic={},
                )
            )
        return datasets

    def _fetch_topic_map(self, conn: Any, cur: Any, target_date: str) -> dict[str, dict[str, float]]:
        try:
            cur.execute(
                """
                SELECT theme_code, name, hot, strength, z_t_num
                FROM public.dc_concept
                WHERE left(replace(trade_date::text, '-', ''), 8) = %s::text
                """,
                (_trade_date_key(target_date),),
            )
            rows = cur.fetchall()
        except Exception:
            rollback = getattr(conn, "rollback", None)
            if callable(rollback):
                rollback()
            return {}

        result: dict[str, dict[str, float]] = {}
        for theme_code, name, hot, strength, z_t_num in rows:
            payload = {
                "hot": _to_float(hot) or 0.0,
                "strength": _to_float(strength) or 0.0,
                "z_t_num": _to_float(z_t_num) or 0.0,
            }
            code_key = _clean_text(theme_code)
            name_key = _clean_text(name)
            if code_key:
                result[code_key] = payload
            if name_key:
                result[name_key] = payload
        return result

    def _fetch_news_heat(self, conn: Any, cur: Any, target_date: str, sector_names: list[str]) -> dict[str, int]:
        names = [_clean_text(name) for name in sector_names if _clean_text(name)]
        if not names:
            return {}
        try:
            cur.execute(
                """
                SELECT COALESCE(title, ''), COALESCE(summary, ''), COALESCE(content, ''),
                       COALESCE(stock_names::text, '')
                FROM public.news_data
                WHERE COALESCE(pub_date::date, created_at::date) >= to_date(%s, 'YYYYMMDD') - interval '3 days'
                ORDER BY COALESCE(pub_date, created_at) DESC
                LIMIT %s
                """,
                (target_date, self.news_limit),
            )
            rows = cur.fetchall()
        except Exception:
            rollback = getattr(conn, "rollback", None)
            if callable(rollback):
                rollback()
            return {}

        heat = {name: 0 for name in names}
        for row in rows:
            text = " ".join(_clean_text(value) for value in row)
            for name in names:
                if name and name in text:
                    heat[name] += 1
        return heat
