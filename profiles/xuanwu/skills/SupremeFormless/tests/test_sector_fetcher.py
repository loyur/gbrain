from __future__ import annotations

from skills.SupremeFormless.sector.sector_fetcher import SectorFetcher


class FakeCursor:
    def __init__(self) -> None:
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

    def fetchall(self):
        return []


class FakeConn:
    def __init__(self) -> None:
        self.rolled_back = False

    def rollback(self):
        self.rolled_back = True


def test_fetch_topic_map_compares_compact_trade_date_text():
    conn = FakeConn()
    cur = FakeCursor()

    result = SectorFetcher()._fetch_topic_map(conn, cur, "2026-05-15")

    assert result == {}
    sql, params = cur.calls[0]
    assert "left(replace(trade_date::text, '-', ''), 8) = %s::text" in sql
    assert params == ("20260515",)
