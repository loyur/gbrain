from __future__ import annotations

import builtins

import pytest

from skills.SupremeFormless.core import realtime_quote


def test_load_tdx_api_class_reports_missing_pytdx(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "pytdx.hq":
            raise ModuleNotFoundError("No module named 'pytdx'", name="pytdx")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(
        realtime_quote.PytdxDependencyUnavailable,
        match="pytdx 未安装",
    ):
        realtime_quote._load_tdx_api_class()


def test_get_realtime_quotes_falls_back_when_pytdx_unavailable(
    monkeypatch,
    caplog,
):
    tencent_result = [{"code": "600519", "price": 1384.79}]

    def fake_load_tdx_api_class():
        raise realtime_quote.PytdxDependencyUnavailable("pytdx 未安装，跳过通达信行情")

    def fake_tencent_quotes(codes):
        assert codes == ["600519"]
        return tencent_result

    monkeypatch.setattr(realtime_quote, "_load_tdx_api_class", fake_load_tdx_api_class)
    monkeypatch.setattr(realtime_quote, "_tencent_realtime_quotes", fake_tencent_quotes)
    monkeypatch.delenv(realtime_quote.QUOTE_SOURCE_ENV, raising=False)
    monkeypatch.setattr(realtime_quote, "_last_pytdx_failure_log_at", 0.0)
    caplog.set_level("WARNING", logger=realtime_quote.logger.name)

    assert realtime_quote.get_realtime_quotes(["600519"]) == tencent_result

    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "pytdx 未安装" in messages
    assert "无法发现可用通达信服务器" not in messages


def test_get_realtime_quotes_falls_back_when_pytdx_quote_raises(monkeypatch):
    tencent_result = [{"code": "000858", "price": 123.45}]

    def fake_pytdx_quotes(codes):
        assert codes == ["000858"]
        raise RuntimeError("tdx quote failed")

    def fake_tencent_quotes(codes):
        assert codes == ["000858"]
        return tencent_result

    monkeypatch.setattr(realtime_quote, "_pytdx_realtime_quotes", fake_pytdx_quotes)
    monkeypatch.setattr(realtime_quote, "_tencent_realtime_quotes", fake_tencent_quotes)
    monkeypatch.delenv(realtime_quote.QUOTE_SOURCE_ENV, raising=False)
    monkeypatch.setattr(realtime_quote, "_last_pytdx_failure_log_at", 0.0)

    assert realtime_quote.get_realtime_quotes(["000858"]) == tencent_result


def test_get_realtime_quotes_can_force_tencent_source(monkeypatch):
    tencent_result = [{"code": "600519", "price": 1384.79}]

    def fail_pytdx_quotes(_codes):
        raise AssertionError("pytdx should not be called when source=tencent")

    def fake_tencent_quotes(codes):
        assert codes == ["600519"]
        return tencent_result

    monkeypatch.setenv(realtime_quote.QUOTE_SOURCE_ENV, "tencent")
    monkeypatch.setattr(realtime_quote, "_pytdx_realtime_quotes", fail_pytdx_quotes)
    monkeypatch.setattr(realtime_quote, "_tencent_realtime_quotes", fake_tencent_quotes)

    assert realtime_quote.get_realtime_quotes(["600519"]) == tencent_result


def test_get_realtime_quotes_can_force_pytdx_without_fallback(monkeypatch):
    def fake_pytdx_quotes(codes):
        assert codes == ["000858"]
        raise RuntimeError("tdx quote failed")

    def fail_tencent_quotes(_codes):
        raise AssertionError("tencent should not be called when source=pytdx")

    monkeypatch.setenv(realtime_quote.QUOTE_SOURCE_ENV, "pytdx")
    monkeypatch.setattr(realtime_quote, "_pytdx_realtime_quotes", fake_pytdx_quotes)
    monkeypatch.setattr(realtime_quote, "_tencent_realtime_quotes", fail_tencent_quotes)

    with pytest.raises(RuntimeError, match="tdx quote failed"):
        realtime_quote.get_realtime_quotes(["000858"])


def test_parse_tdx_server_pool_env_override():
    assert realtime_quote._parse_tdx_server_pool("1.1.1.1:7709, 2.2.2.2:7710") == [
        ("1.1.1.1", 7709),
        ("2.2.2.2", 7710),
    ]
