from datetime import datetime, timezone, timedelta

from skills.SupremeFormless.monitor.dedup_store import DedupStore
from skills.SupremeFormless.monitor.kuaixun_client import FastNewsItem
from skills.SupremeFormless.monitor.kuaixun_monitor import IntradayKuaixunMonitor, is_trading_window
from skills.SupremeFormless.monitor.news_matcher import (
    StockRef,
    eastmoney_stock_to_ts_code,
    is_major_candidate,
    match_stock_pool,
)


def test_eastmoney_stock_to_ts_code():
    assert eastmoney_stock_to_ts_code("1.601360") == "601360.SH"
    assert eastmoney_stock_to_ts_code("0.002990") == "002990.SZ"
    assert eastmoney_stock_to_ts_code("2.430047") == "430047.BJ"
    assert eastmoney_stock_to_ts_code("601360") == ""


def test_match_stock_pool_by_stock_list_and_name():
    item = FastNewsItem(
        code="202605140001",
        real_sort="100",
        show_time="2026-05-14 10:00:00",
        title="某公司与拓普集团达成合作",
        stock_list=["1.601360"],
    )
    pool = {
        "601360.SH": StockRef("601360.SH", "三六零", {"portfolio"}),
        "601689.SH": StockRef("601689.SH", "拓普集团", {"trades"}),
    }
    hits = match_stock_pool(item, pool)
    assert [(hit.ts_code, hit.match_type) for hit in hits] == [
        ("601360.SH", "stockList"),
        ("601689.SH", "name"),
    ]


def test_dedup_store_first_run_and_filter_new(tmp_path):
    state = tmp_path / "state.json"
    store = DedupStore.load(state)
    assert store.is_first_run
    old = FastNewsItem(code="a", real_sort="100", show_time="", title="old")
    new = FastNewsItem(code="b", real_sort="101", show_time="", title="new")
    store.update_watermark([old])
    store.save()

    reloaded = DedupStore.load(state)
    assert not reloaded.is_first_run
    assert reloaded.filter_new([old, new]) == [new]


def test_major_candidate_rules():
    assert is_major_candidate(FastNewsItem(code="", real_sort="", show_time="", title="央行宣布降准"))
    assert is_major_candidate(FastNewsItem(code="", real_sort="", show_time="", title="普通快讯", title_color=3))
    assert not is_major_candidate(FastNewsItem(code="", real_sort="", show_time="", title="普通行业动态"))


def test_trading_window():
    cst = timezone(timedelta(hours=8))
    assert is_trading_window(datetime(2026, 5, 14, 13, 30, tzinfo=cst))
    assert not is_trading_window(datetime(2026, 5, 16, 13, 30, tzinfo=cst))
    assert not is_trading_window(datetime(2026, 5, 14, 8, 59, tzinfo=cst))


def test_monitor_first_run_records_watermark_without_push(tmp_path):
    class FakeClient:
        def fetch_latest(self, page_size=50):
            return [
                FastNewsItem(code="1", real_sort="100", show_time="", title="one"),
                FastNewsItem(code="2", real_sort="101", show_time="", title="two"),
            ]

    state = tmp_path / "state.json"
    monitor = IntradayKuaixunMonitor(state_path=state, client=FakeClient())
    summary = monitor.run_once(ignore_time=True)
    assert summary.first_run is True
    assert DedupStore.load(state).last_top_real_sort == "101"
