from __future__ import annotations

import inspect
import subprocess

from skills.SupremeFormless.core import settings
from skills.SupremeFormless.sentiment import evening_report_fused as report


class _FakeCursor:
    def __init__(self, row):
        self.row = row
        self.sql = ""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        self.sql = sql
        self.params = params

    def fetchone(self):
        return self.row


class _FakeConn:
    def __init__(self, row):
        self.cursor_obj = _FakeCursor(row)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return self.cursor_obj


def test_xueqiu_freshness_queries_latest_batch_coverage():
    source = inspect.getsource(report._has_fresh_sentiment_batch)
    assert "crawl_date" not in source
    assert "stock_social_sentiment" not in source
    assert "sentiment_crawl_batch" in source
    assert "expected_count" in source
    assert "success_count" in source
    assert "coverage" in source


def test_xueqiu_daily_stock_coverage_uses_trade_date():
    source = inspect.getsource(report._xueqiu_daily_stock_coverage)
    assert "stock_social_sentiment" in source
    assert "trade_date" in source
    assert "crawl_date" not in source


def test_xueqiu_freshness_accepts_80_percent_daily_coverage(monkeypatch):
    """When daily coverage >= 80%, xueqiu freshness is True."""
    monkeypatch.setattr(report, "_xueqiu_daily_stock_coverage", lambda: 0.8)
    monkeypatch.setattr(settings, "get_db_url", lambda: "postgresql://test")
    monkeypatch.setattr(
        report.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConn(("batch-1", "partial", 10, 8, 0.8)),
    )

    assert report._has_fresh_xueqiu_sentiment() is True


def test_xueqiu_freshness_rejects_under_80_percent_daily_coverage(monkeypatch):
    """When daily coverage < 80% and no running batch, xueqiu freshness is False."""
    monkeypatch.setattr(report, "_xueqiu_daily_stock_coverage", lambda: 0.7)
    monkeypatch.setattr(settings, "get_db_url", lambda: "postgresql://test")
    monkeypatch.setattr(
        report.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConn(("batch-1", "completed", 10, 7, 0.7)),
    )

    assert report._has_fresh_xueqiu_sentiment() is False


def test_xueqiu_freshness_waits_for_running_latest_batch(monkeypatch):
    monkeypatch.setattr(settings, "get_db_url", lambda: "postgresql://test")
    monkeypatch.setattr(
        report.psycopg,
        "connect",
        lambda *args, **kwargs: _FakeConn(("batch-1", "running", 10, 0, 0.0)),
    )

    assert report._has_fresh_xueqiu_sentiment() is True


def test_jiuyan_freshness_uses_same_batch_gate(monkeypatch):
    monkeypatch.setattr(settings, "get_db_url", lambda: "postgresql://test")
    conn = _FakeConn(("batch-1", "completed", 10, 10, 1.0))
    monkeypatch.setattr(report.psycopg, "connect", lambda *args, **kwargs: conn)

    assert report._has_fresh_jiuyan_sentiment() is True
    assert conn.cursor_obj.params == ("jiuyan",)


def test_xueqiu_fallback_uses_on_demand_wrapper(monkeypatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(report.subprocess, "run", fake_run)

    assert report._run_xueqiu_sentiment_fallback("/ignored/python") is True
    assert captured["args"][0] == "bash"
    assert captured["args"][1].endswith("scripts/crawling/run_xueqiu.sh")
    assert captured["kwargs"]["env"]["XUEQIU_RANDOM_SLEEP_MAX_SECONDS"] == "0"
    assert captured["kwargs"]["env"]["XUEQIU_PRE_RUN_COOLDOWN_SECONDS"] == "0"


def test_xueqiu_fallback_timeout_uses_env(monkeypatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["timeout"] = kwargs["timeout"]
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setenv("XUEQIU_FALLBACK_TIMEOUT", "12.5")
    monkeypatch.setattr(report.subprocess, "run", fake_run)

    assert report._run_xueqiu_sentiment_fallback("/ignored/python") is True
    assert captured["timeout"] == 12.5
