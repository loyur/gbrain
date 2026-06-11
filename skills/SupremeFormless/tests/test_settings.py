from __future__ import annotations

import pytest

from skills.SupremeFormless.core import settings


def test_get_tushare_token_falls_back_to_keychain_for_placeholder_env(monkeypatch):
    keychain_token = "x" * 56
    monkeypatch.setenv("TUSHARE_TOKEN", "todo")
    monkeypatch.setattr(settings, "_read_tushare_token_from_keychain", lambda: keychain_token)

    assert settings.get_tushare_token() == keychain_token


def test_get_tushare_token_rejects_placeholder_without_keychain(monkeypatch):
    monkeypatch.setenv("TUSHARE_TOKEN", "todo")
    monkeypatch.setattr(settings, "_read_tushare_token_from_keychain", lambda: "")

    with pytest.raises(RuntimeError, match="配置值无效"):
        settings.get_tushare_token()
