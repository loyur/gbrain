import asyncio
import json
from types import ModuleType
import subprocess
import sys

from skills.SupremeFormless.data.crawlers import scrapling_adapter
from skills.SupremeFormless.data.crawlers import scrapling_worker
from skills.SupremeFormless.data.pipeline.crawler_manager import CrawlerManager


class _FakeSelection:
    def __init__(self, value="value"):
        self.value = value

    def get(self, default=""):
        return self.value or default

    def getall(self):
        return [self.value]


class _FakePage:
    body = b"<html><head><title>Example</title></head><body><h1>Headline</h1><a href='/a'>A</a></body></html>"
    encoding = "utf-8"
    url = "https://example.com/page"
    status = 200
    reason = "OK"

    def __init__(self, selector_calls):
        self.selector_calls = selector_calls

    def css(self, query, **kwargs):
        self.selector_calls.append(("css", query, kwargs))
        return _FakeSelection("Headline")

    def xpath(self, query, **kwargs):
        self.selector_calls.append(("xpath", query, kwargs))
        return _FakeSelection("Headline")


def _install_fake_scrapling(monkeypatch):
    fetch_calls = []
    selector_calls = []

    class FakeFetcher:
        @staticmethod
        def get(url, **kwargs):
            fetch_calls.append(("static", url, kwargs))
            return _FakePage(selector_calls)

    class FakeDynamicFetcher:
        @staticmethod
        def fetch(url, **kwargs):
            fetch_calls.append(("dynamic", url, kwargs))
            return _FakePage(selector_calls)

    class FakeStealthyFetcher:
        @staticmethod
        def fetch(url, **kwargs):
            fetch_calls.append(("stealthy", url, kwargs))
            return _FakePage(selector_calls)

    scrapling_mod = ModuleType("scrapling")
    fetchers_mod = ModuleType("scrapling.fetchers")
    fetchers_mod.Fetcher = FakeFetcher
    fetchers_mod.DynamicFetcher = FakeDynamicFetcher
    fetchers_mod.StealthyFetcher = FakeStealthyFetcher
    monkeypatch.setitem(sys.modules, "scrapling", scrapling_mod)
    monkeypatch.setitem(sys.modules, "scrapling.fetchers", fetchers_mod)
    return fetch_calls, selector_calls


def test_scrapling_fallback_skips_when_python_not_configured(monkeypatch):
    monkeypatch.delenv("SCRAPLING_PYTHON", raising=False)

    def fail_run(*_args, **_kwargs):
        raise AssertionError("subprocess should not run when SCRAPLING_PYTHON is unset")

    monkeypatch.setattr(scrapling_adapter.subprocess, "run", fail_run)

    assert scrapling_adapter.fetch_with_scrapling("https://example.com") is None


def test_scrapling_fallback_invokes_external_worker(monkeypatch):
    monkeypatch.setenv("SCRAPLING_PYTHON", sys.executable)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {
                    "success": True,
                    "backend": "scrapling:static",
                    "url": "https://example.com",
                    "status": 200,
                    "title": "Example",
                    "text": "Body",
                    "html": "<html></html>",
                    "links": [],
                    "selectors": {"headline": "Example"},
                    "error": "",
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(scrapling_adapter.subprocess, "run", fake_run)

    result = scrapling_adapter.fetch_with_scrapling(
        "https://example.com",
        selectors={"headline": "h1::text"},
        backend="dynamic",
        adaptive=True,
        adaptive_domain="example.com",
        wait_selector="h1",
        timeout_seconds=12,
    )

    assert result is not None
    assert result["selectors"]["headline"] == "Example"
    cmd, kwargs = calls[0]
    assert cmd == [sys.executable, str(scrapling_adapter.WORKER_PATH)]
    payload = json.loads(kwargs["input"])
    assert payload["backend"] == "dynamic"
    assert payload["adaptive"] is True
    assert payload["adaptive_domain"] == "example.com"
    assert payload["wait_selector"] == "h1"
    assert payload["timeout_ms"] == 12000


def test_scrapling_fallback_returns_none_on_worker_failure(monkeypatch):
    monkeypatch.setenv("SCRAPLING_PYTHON", sys.executable)

    def fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout=json.dumps({"success": False, "error": "scrapling missing"}),
            stderr="",
        )

    monkeypatch.setattr(scrapling_adapter.subprocess, "run", fake_run)

    assert scrapling_adapter.fetch_with_scrapling("https://example.com") is None


def test_crawler_manager_scrapling_fallback_applies_extract_func(monkeypatch):
    async def run():
        manager = CrawlerManager()

        def fake_fetch(url, **kwargs):
            assert url == "https://example.com"
            assert kwargs["backend"] == "static"
            return {"success": True, "text": "raw"}

        async def extract(result):
            return {"text": result["text"].upper()}

        monkeypatch.setattr(scrapling_adapter, "fetch_with_scrapling", fake_fetch)
        return await manager.run_scrapling_fallback(
            "https://example.com",
            extract_func=extract,
            backend="static",
        )

    assert asyncio.run(run()) == {"text": "RAW"}


def test_worker_dynamic_backend_omits_stealth_only_kwargs(monkeypatch):
    fetch_calls, _selector_calls = _install_fake_scrapling(monkeypatch)

    result = scrapling_worker._fetch(
        {
            "url": "https://example.com",
            "backend": "dynamic",
            "solve_cloudflare": False,
            "block_webrtc": True,
            "hide_canvas": True,
        }
    )

    assert result["success"] is True
    _backend, _url, kwargs = fetch_calls[0]
    assert "solve_cloudflare" not in kwargs
    assert "block_webrtc" not in kwargs
    assert "hide_canvas" not in kwargs


def test_worker_stealth_backend_keeps_stealth_kwargs(monkeypatch):
    fetch_calls, _selector_calls = _install_fake_scrapling(monkeypatch)

    scrapling_worker._fetch(
        {
            "url": "https://example.com",
            "backend": "stealthy",
            "solve_cloudflare": True,
            "block_webrtc": True,
            "hide_canvas": True,
        }
    )

    _backend, _url, kwargs = fetch_calls[0]
    assert kwargs["solve_cloudflare"] is True
    assert kwargs["block_webrtc"] is True
    assert kwargs["hide_canvas"] is True


def test_worker_string_selector_inherits_top_level_adaptive(monkeypatch):
    _fetch_calls, selector_calls = _install_fake_scrapling(monkeypatch)

    result = scrapling_worker._fetch(
        {
            "url": "https://example.com",
            "backend": "static",
            "adaptive": True,
            "selectors": {"headline": "h1::text"},
        }
    )

    assert result["selectors"]["headline"] == "Headline"
    _mode, _query, kwargs = selector_calls[0]
    assert kwargs["adaptive"] is True
