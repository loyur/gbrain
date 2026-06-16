#!/usr/bin/env python3
"""sf.core 单元测试。"""

try:
    import pytest
except ImportError:
    pytest = None


# ── exceptions ──────────────────────────────────────────────────────────
def test_exceptions_hierarchy():
    from skills.SupremeFormless.core.framework.exceptions import (
        DxwxError, DataNotFoundError, InvalidCodeError,
        ConfigError, CrawlerError, ScoringError, DatabaseError,
    )
    assert issubclass(DataNotFoundError, DxwxError)
    assert issubclass(InvalidCodeError, DxwxError)
    assert issubclass(ConfigError, DxwxError)
    assert issubclass(CrawlerError, DxwxError)
    assert issubclass(ScoringError, DxwxError)
    assert issubclass(DatabaseError, DxwxError)


def test_data_not_found_error():
    from skills.SupremeFormless.core.framework.exceptions import DataNotFoundError
    err = DataNotFoundError("Stock", "600519.SH")
    assert "600519.SH" in str(err)
    assert err.entity == "Stock"
    assert err.key == "600519.SH"
    assert err.code == "DataNotFoundError"


def test_invalid_code_error():
    from skills.SupremeFormless.core.framework.exceptions import InvalidCodeError
    err = InvalidCodeError("XXX")
    assert "XXX" in str(err)
    assert err.raw_code == "XXX"


def test_database_error_with_original():
    from skills.SupremeFormless.core.framework.exceptions import DatabaseError
    orig = RuntimeError("connection lost")
    err = DatabaseError("db down", original=orig)
    assert err.original is orig


# ── models ──────────────────────────────────────────────────────────────
def test_stock_exchange_auto():
    from skills.SupremeFormless.core.framework.models import Stock
    s = Stock(ts_code="600519.SH")
    assert s.exchange == "SH"
    s2 = Stock(ts_code="000001.SZ")
    assert s2.exchange == "SZ"


def test_stock_no_exchange_for_invalid():
    from skills.SupremeFormless.core.framework.models import Stock
    s = Stock(ts_code="NOPE")
    assert s.exchange == ""


def test_holding_is_profitable():
    from skills.SupremeFormless.core.framework.models import Holding
    h = Holding(ts_code="600519.SH", profit=100.0)
    assert h.is_profitable is True
    h2 = Holding(ts_code="600519.SH", profit=-50.0)
    assert h2.is_profitable is False


def test_score_result_to_dict():
    from skills.SupremeFormless.core.framework.models import ScoreResult
    sr = ScoreResult(ts_code="600519.SH", name="贵州茅台", total_score=85.5)
    d = sr.to_dict()
    assert d["ts_code"] == "600519.SH"
    assert d["total_score"] == 85.5


def test_page_result_has_next():
    from skills.SupremeFormless.core.framework.models import PageResult
    pr = PageResult(items=[1, 2, 3], total=100, page=1, page_size=20)
    assert pr.has_next is True
    pr2 = PageResult(items=[1], total=1, page=1, page_size=20)
    assert pr2.has_next is False


# ── utils ───────────────────────────────────────────────────────────────
def test_normalize_ts_code_passthrough():
    from skills.SupremeFormless.core.framework.utils import normalize_ts_code
    assert normalize_ts_code("600519.SH") == "600519.SH"
    assert normalize_ts_code("000001.SZ") == "000001.SZ"
    assert normalize_ts_code("600519") == "600519.SH"
    assert normalize_ts_code("000001") == "000001.SZ"
    assert normalize_ts_code("SH600519") == "600519.SH"
    assert normalize_ts_code("430047.BJ") == "430047.BJ"
    assert normalize_ts_code("BJ430047") == "430047.BJ"
    assert normalize_ts_code("430047") == "430047.BJ"
    assert normalize_ts_code("830799") == "830799.BJ"
    assert normalize_ts_code(None) is None  # type: ignore[arg-type]
    assert normalize_ts_code("GARBAGE") is None


def test_normalize_codes_dedup():
    from skills.SupremeFormless.core.framework.utils import normalize_codes
    result = normalize_codes(["600519", "600519.SH", "INVALID", "000001"])
    assert result == ["600519.SH", "000001.SZ"]


def test_retry_decorator():
    from skills.SupremeFormless.core.framework.utils import retry

    call_count = 0

    @retry(max_attempts=3, delay=0.01)
    def flaky():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("not yet")
        return "ok"

    assert flaky() == "ok"
    assert call_count == 3


def test_retry_exhausted():
    from skills.SupremeFormless.core.framework.utils import retry

    @retry(max_attempts=2, delay=0.01)
    def always_fail():
        raise RuntimeError("boom")

    if pytest is not None:
        with pytest.raises(RuntimeError, match="boom"):
            always_fail()
    else:
        try:
            always_fail()
            assert False, "should have raised"
        except RuntimeError:
            pass


# ── top-level import smoke test ─────────────────────────────────────────
def test_top_level_import():
    from skills.SupremeFormless.core import models, exceptions  # noqa: F401
    # Should not raise
    assert True
