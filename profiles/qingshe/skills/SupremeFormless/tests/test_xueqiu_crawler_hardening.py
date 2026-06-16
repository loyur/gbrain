from __future__ import annotations

import pytest

from skills.SupremeFormless.scripts.crawling import chrome_cdp_proxy
from skills.SupremeFormless.sentiment import xueqiu_sentiment as xueqiu


def test_wait_until_returns_true_after_condition_becomes_true(monkeypatch):
    values = iter([False, False, True])
    sleeps: list[float] = []

    monkeypatch.setattr(chrome_cdp_proxy.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(chrome_cdp_proxy.time, "monotonic", iter([0.0, 0.1, 0.2]).__next__)

    assert chrome_cdp_proxy._wait_until(
        lambda: next(values),
        timeout_seconds=1.0,
        interval_seconds=0.25,
    ) is True
    assert sleeps == [0.25, 0.25]


def test_wait_until_returns_false_on_timeout(monkeypatch):
    sleeps: list[float] = []
    clock = iter([0.0, 0.2, 0.5, 1.1])

    monkeypatch.setattr(chrome_cdp_proxy.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(chrome_cdp_proxy.time, "monotonic", clock.__next__)

    assert chrome_cdp_proxy._wait_until(
        lambda: False,
        timeout_seconds=1.0,
        interval_seconds=0.2,
    ) is False
    assert sleeps == [0.2, 0.2]


def test_scrape_stock_feeds_raises_structure_error_when_feed_selectors_absent(monkeypatch):
    monkeypatch.setattr(xueqiu, "_page_goto", lambda page, url, timeout_ms=20000: None)
    monkeypatch.setattr(xueqiu, "_check_login", lambda page: True)
    monkeypatch.setattr(xueqiu, "_page_diagnostics", lambda page: {"title": "雪球", "url": "https://xueqiu.com/S/SZ000001", "html_sha256": "abc123", "html_len": 0})
    monkeypatch.setattr(xueqiu, "random_sleep", lambda *args: None)

    # 模拟一个假的 page 对象
    class FakePage:
        def evaluate(self, js):
            return "[]"
        def query_selector_all(self, selector):
            return []
    fake_page = FakePage()

    with pytest.raises(xueqiu.CrawlerPageStructureError) as exc:
        xueqiu.scrape_stock_feeds(fake_page, "SZ000001", "平安银行")

    assert "feed selectors not found" in str(exc.value)
    assert exc.value.diagnostics["html_sha256"] == "abc123"


def test_scrape_stock_feeds_raises_structure_error_on_malformed_payload(monkeypatch):
    monkeypatch.setattr(xueqiu, "_page_goto", lambda page, url, timeout_ms=20000: None)
    monkeypatch.setattr(xueqiu, "_check_login", lambda page: True)
    monkeypatch.setattr(xueqiu, "_page_diagnostics", lambda page: {"title": "雪球", "url": "https://xueqiu.com/S/SZ000001", "html_sha256": "abc123", "html_len": 0})
    monkeypatch.setattr(xueqiu, "random_sleep", lambda *args: None)

    # 模拟一个假的 page 对象：selector 匹配成功，但 evaluate 返回非 JSON
    class FakePage:
        def wait_for_selector(self, selector, timeout=8000):
            return True  # selector 匹配成功
        def evaluate(self, js):
            return "not-json"
        def query_selector_all(self, selector):
            return [object()]  # 非空，表示 selector 找到了
    fake_page = FakePage()

    with pytest.raises(xueqiu.CrawlerPageStructureError) as exc:
        xueqiu.scrape_stock_feeds(fake_page, "SZ000001", "平安银行")

    assert "feed payload parse failed" in str(exc.value)
    assert exc.value.diagnostics["feed_payload_sample"] == "not-json"


def test_analyze_sentiment_uses_optional_vader_when_available(monkeypatch):
    monkeypatch.setattr(xueqiu, "_vader_compound", lambda text: 0.7)

    result = xueqiu.analyze_sentiment(
        "SZ000001",
        "平安银行",
        [xueqiu.FeedItem(user="u", content="平安银行 今天讨论热度不错", time_str="刚刚")],
    )

    assert result.bullish == 1
    assert result.bearish == 0
    assert result.score == 100.0
    assert result.label == "strongly_bullish"


def test_classify_run_status_marks_all_selector_failures_as_parse_error():
    status, error, note = xueqiu.classify_run_status(
        results=[],
        parse_errors=3,
        other_errors=0,
    )

    assert status == "parse_error"
    assert error == "feed selectors failed for 3 stocks"
    assert note is None


def test_classify_run_status_marks_partial_selector_failures():
    result = xueqiu.SentimentResult(
        ts_code="000001.SZ",
        name="平安银行",
        trade_date="2026-05-10",
        total=4,
        relevant=4,
        bullish=2,
        bearish=1,
        neutral=1,
        score=25.0,
        label="bullish",
        topics=[],
        sample_comments=[],
    )

    status, error, note = xueqiu.classify_run_status(
        results=[result],
        parse_errors=2,
        other_errors=0,
    )

    assert status == "partial"
    assert error is None
    assert note == "feed selectors failed for 2 stocks"
