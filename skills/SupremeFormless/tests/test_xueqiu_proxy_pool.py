import sys
from types import SimpleNamespace

from skills.SupremeFormless.sentiment import xueqiu_sentiment


def test_launch_browser_passes_ip_pool_proxy(monkeypatch):
    calls = {}
    browser = object()

    def fake_launch(**kwargs):
        calls.update(kwargs)
        return browser

    monkeypatch.setattr(xueqiu_sentiment, "proxy_rotate_if_available", lambda: "http://127.0.0.1:7890")
    monkeypatch.setitem(sys.modules, "cloakbrowser", SimpleNamespace(launch=fake_launch))

    assert xueqiu_sentiment._launch_browser() is browser
    assert calls["headless"] is True
    assert calls["humanize"] is True
    assert calls["proxy"] == "http://127.0.0.1:7890"
