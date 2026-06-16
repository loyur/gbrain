from __future__ import annotations

import time
from typing import Any

import pandas as pd
import pytest

from skills.SupremeFormless.data.akshare_client import AKShareClient, AKShareError
from skills.SupremeFormless.data import source_registry


def test_stock_zh_a_hist_normalizes_to_stock_daily_fields():
    client = AKShareClient(max_retries=0)

    rows = client.standardize(
        "stock_zh_a_hist",
        [
            {
                "日期": "2026-05-12",
                "开盘": "10.1",
                "最高": "10.8",
                "最低": "9.9",
                "收盘": "10.5",
                "成交量": "12345",
                "成交额": "678900",
                "涨跌幅": "2.34",
            }
        ],
        ts_code="000001.SZ",
    )

    assert rows == [
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260512",
            "open": 10.1,
            "high": 10.8,
            "low": 9.9,
            "close": 10.5,
            "pre_close": None,
            "pct_chg": 2.34,
            "vol": 12345.0,
            "amount": 678900.0,
            "turnover_rate": None,
            "data_source": "akshare",
            "data_source_tier": "T2",
            "source_api": "stock_zh_a_hist",
        }
    ]


def test_source_registry_falls_back_to_akshare_when_tushare_empty(monkeypatch):
    monkeypatch.setattr(source_registry, "_fetch_tushare_rows", lambda _mapping, **_kwargs: [])
    monkeypatch.setattr(
        source_registry,
        "_fetch_akshare_rows",
        lambda _mapping, **_kwargs: [
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260512",
                "close": 10.5,
                "data_source": "akshare",
            }
        ],
    )

    rows = source_registry.get_data("public.stock_daily", ts_code="000001.SZ")

    assert rows[0]["data_source"] == "akshare"
    assert source_registry.registered_fallbacks()["public.stock_daily"]["primary"] == "daily"
    assert source_registry.registered_fallbacks()["public.stock_daily"]["fallback"] == "stock_zh_a_hist"


def test_akshare_call_raw_retries_retryable_errors(monkeypatch):
    attempts = []
    sleeps = []

    class FakeAKModule:
        @staticmethod
        def stock_zh_a_hist(**_kwargs):
            attempts.append("call")
            if len(attempts) < 3:
                raise ConnectionError("temporary connection reset")
            return pd.DataFrame([{"日期": "2026-05-12", "收盘": 10.5}])

    client = AKShareClient(timeout=1, max_retries=2)
    monkeypatch.setattr(client, "_akshare_module", lambda: FakeAKModule)
    monkeypatch.setattr("skills.SupremeFormless.data.akshare_client.time.sleep", lambda seconds: sleeps.append(seconds))

    raw = client.call_raw("stock_zh_a_hist", symbol="000001")

    assert len(attempts) == 3
    assert sleeps == [1.0, 2.0]
    assert raw.to_dict("records") == [{"日期": "2026-05-12", "收盘": 10.5}]


def test_akshare_call_raw_times_out():
    class FakeAKModule:
        @staticmethod
        def stock_zh_a_hist(**_kwargs):
            time.sleep(0.1)
            return []

    client = AKShareClient(timeout=0.01, max_retries=0)
    client._akshare_module = lambda: FakeAKModule  # type: ignore[method-assign]

    with pytest.raises(AKShareError, match="超时"):
        client.call_raw("stock_zh_a_hist", symbol="000001")


def test_source_registry_raises_combined_error_when_tushare_and_akshare_fail(monkeypatch):
    mapping = source_registry.resolve_mapping("public.stock_daily")

    def fake_tushare(_mapping, **_kwargs):
        raise RuntimeError("tushare down")

    def fake_akshare(_mapping, **_kwargs):
        raise AKShareError("akshare down")

    monkeypatch.setattr(source_registry, "_fetch_tushare_rows", fake_tushare)
    monkeypatch.setattr(source_registry, "_fetch_akshare_rows", fake_akshare)

    with pytest.raises(RuntimeError, match="Tushare 和 AKShare 均失败: tushare down; akshare down"):
        source_registry.get_data(mapping.table, ts_code="000001.SZ")


class FakeCursor:
    def __init__(self, conn: "FakeConnection") -> None:
        self.conn = conn
        self.rowcount = 0
        self._fetchall: list[tuple[str]] = []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> None:
        self.conn.queries.append(query)
        normalized_query = " ".join(query.split()).lower()
        self.rowcount = 0
        if normalized_query.startswith("select trade_date"):
            self._fetchall = [(date,) for date in sorted(self.conn.existing_dates)]
            return
        if normalized_query.startswith("insert into public.stock_daily"):
            assert params is not None
            trade_date = str(params[1])
            self.conn.inserted_dates.append(trade_date)
            self.rowcount = 1

    def fetchall(self) -> list[tuple[str]]:
        return self._fetchall


class FakeConnection:
    def __init__(self) -> None:
        self.existing_dates = {"20260510"}
        self.inserted_dates: list[str] = []
        self.queries: list[str] = []
        self.commits = 0

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def close(self) -> None:
        pass


class FakeAKClient:
    def fetch_stock_daily(self, *_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
        return [
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260510",
                "open": 1,
                "high": 1,
                "low": 1,
                "close": 1,
                "vol": 1,
                "amount": 1,
                "source_api": "stock_zh_a_hist",
            },
            {
                "ts_code": "000001.SZ",
                "trade_date": "20260511",
                "open": 2,
                "high": 2,
                "low": 2,
                "close": 2,
                "vol": 2,
                "amount": 2,
                "source_api": "stock_zh_a_hist",
            },
        ]


def test_fill_stock_daily_gaps_inserts_only_missing_dates():
    conn = FakeConnection()

    inserted = source_registry.fill_stock_daily_gaps(
        "000001.SZ",
        start_date="20260510",
        end_date="20260511",
        conn=conn,
        client=FakeAKClient(),  # type: ignore[arg-type]
    )

    assert inserted == 1
    assert conn.inserted_dates == ["20260511"]
    assert any("CREATE TABLE IF NOT EXISTS sf.data_source_health" in query for query in conn.queries)
