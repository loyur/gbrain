from __future__ import annotations

from skills.SupremeFormless.sector.sector_fetcher import SectorFetcher


class FakeCursor:
    def __init__(self) -> None:
        self.kind = ""

    def execute(self, sql: str, params: tuple | None = None) -> None:
        if "MAX(trade_date)" in sql:
            self.kind = "latest"
        elif "FROM public.moneyflow_ind_dc" in sql:
            self.kind = "moneyflow"
        elif "FROM public.dc_concept" in sql:
            self.kind = "concept"
        elif "FROM public.news_data" in sql:
            self.kind = "news"
        else:
            self.kind = "unknown"

    def fetchone(self):
        return ("20260515",)

    def fetchall(self):
        if self.kind == "moneyflow":
            return [
                ("20260513", "概念", "BK1001", "AI算力", 100, 1.0, 1000, 2.0, 100, 1, 80, 1, 30, 20),
                ("20260514", "概念", "BK1001", "AI算力", 102, 2.0, 1200, 2.2, 110, 1, 90, 1, 35, 25),
                ("20260515", "概念", "BK1001", "AI算力", 105, 3.0, 1500, 3.0, 130, 1, 100, 1, 40, 25),
                ("20260514", "概念", "BK1002", "旧题材", 90, -1.0, -100, -1.0, -10, 0, -10, 0, 8, 9),
            ]
        if self.kind == "concept":
            return [("BK1001", "AI算力", 88, 82, 3)]
        if self.kind == "news":
            return [("AI算力政策落地", "AI算力持续升温", "", "")]
        return []

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self) -> None:
        self.cursor_obj = FakeCursor()
        self.closed = False

    def cursor(self) -> FakeCursor:
        return self.cursor_obj

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def test_sector_fetcher_groups_latest_sector_and_merges_topic_heat():
    conn = FakeConnection()
    fetcher = SectorFetcher(conn_factory=lambda: conn, lookback_days=10)

    datasets = fetcher.fetch()

    assert len(datasets) == 1
    dataset = datasets[0]
    assert dataset.identity.code == "BK1001"
    assert dataset.identity.name == "AI算力"
    assert dataset.trade_date == "20260515"
    assert len(dataset.daily) == 3
    assert dataset.topic["hot"] == 88
    assert dataset.topic["strength"] == 82
    assert dataset.topic["z_t_num"] == 3
    assert dataset.topic["news_heat"] == 1
    assert conn.closed is True
