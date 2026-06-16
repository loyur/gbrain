#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional proxy/IP pool for content crawlers.

The pool is deliberately passive: if no proxy is configured, callers get
``None`` and continue with direct network access.
"""

from __future__ import annotations

import json
import os
import random
import shlex
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_POOL_PATH = WORKSPACE_ROOT / "skills/SupremeFormless/config/crawler_ip_pool.txt"
DEFAULT_TEST_URL = "https://test.ipw.cn"
MAX_SOURCE_RESPONSE_BYTES = 16 * 1024
MAX_FREE_SOURCE_RESPONSE_BYTES = 256 * 1024
DEFAULT_FREE_PROXY_SOURCES = (
    "https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/protocols/http/data.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/dpangestuw/Free-Proxy/main/http_proxies.txt",
)
_ENV_LOADED = False
_DYNAMIC_PROXY: tuple[str, float] | None = None
_DYNAMIC_FAILURE_UNTIL = 0.0
_FREE_PROXY: tuple[str, float] | None = None
_FREE_FAILURE_UNTIL = 0.0


def _load_env_once() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    for path in (
        WORKSPACE_ROOT / ".env",
        WORKSPACE_ROOT / "skills/SupremeFormless/.env",
    ):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            try:
                parsed = shlex.split(line, comments=True, posix=True)
            except ValueError:
                parsed = [line]
            key, _, value = (parsed[0] if parsed else line).partition("=")
            key = key.strip()
            value = value.strip()
            if key and key not in os.environ:
                os.environ[key] = value
    _ENV_LOADED = True


def _normalize_proxy(raw: str) -> str:
    proxy = raw.strip()
    if not proxy or proxy.startswith("#"):
        return ""
    if "://" not in proxy:
        proxy = f"http://{proxy}"
    return proxy


def _with_proxy_auth(proxy: str) -> str:
    auth_key = os.environ.get("CRAWLER_IP_POOL_AUTH_KEY", "").strip()
    auth_password = os.environ.get("CRAWLER_IP_POOL_AUTH_PASSWORD", "").strip()
    if not auth_key or not auth_password:
        return proxy
    parts = urlsplit(proxy)
    if not parts.hostname or "@" in parts.netloc:
        return proxy
    host = parts.hostname
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    netloc = f"{auth_key}:{auth_password}@{host}"
    return urlunsplit((parts.scheme or "http", netloc, parts.path, parts.query, parts.fragment))


def _split_env_list(raw: str) -> list[str]:
    proxies: list[str] = []
    for item in raw.replace("\n", ",").split(","):
        proxy = _normalize_proxy(item)
        if proxy:
            proxies.append(proxy)
    return proxies


def _read_pool_file(path: Path) -> list[str]:
    try:
        text = path.expanduser().read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    proxies: list[str] = []
    for line in text.splitlines():
        proxy = _normalize_proxy(line)
        if proxy:
            proxies.append(proxy)
    return proxies


def proxy_candidates() -> list[str]:
    """Return configured proxy candidates in deterministic priority order."""
    _load_env_once()
    candidates: list[str] = []
    pool_file = os.environ.get("CRAWLER_IP_POOL_FILE", "").strip()
    file_paths = [Path(pool_file).expanduser()] if pool_file else [DEFAULT_POOL_PATH]

    for path in file_paths:
        candidates.extend(_read_pool_file(path))

    for env_name in ("CRAWLER_IP_POOL", "CRAWLER_PROXY_LIST", "PROXY_LIST"):
        candidates.extend(_split_env_list(os.environ.get(env_name, "")))

    deduped: list[str] = []
    seen: set[str] = set()
    for proxy in candidates:
        if proxy not in seen:
            seen.add(proxy)
            deduped.append(proxy)
    return deduped


def _read_int_env(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _fetch_url_text(url: str, *, timeout_env: str, default_timeout: int, max_bytes: int) -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=_read_int_env(timeout_env, default_timeout, 1)) as resp:
        content_length = resp.headers.get("Content-Length")
        if content_length and int(content_length) > max_bytes:
            return ""
        body = resp.read(max_bytes + 1)
        if len(body) > max_bytes:
            return ""
        return body.decode("utf-8", "replace")


def _fetch_dynamic_proxy() -> str | None:
    url = os.environ.get("CRAWLER_IP_POOL_SOURCE_URL", "").strip()
    if not url:
        return None
    try:
        text = _fetch_url_text(
            url,
            timeout_env="CRAWLER_IP_POOL_SOURCE_TIMEOUT",
            default_timeout=15,
            max_bytes=MAX_SOURCE_RESPONSE_BYTES,
        )
    except (TimeoutError, urllib.error.URLError, OSError, ValueError):
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            for row in data:
                if not isinstance(row, dict):
                    continue
                item = str(row.get("server") or "").strip()
                if not item:
                    ip = str(row.get("proxy_ip") or "").strip()
                    port = str(row.get("port") or "").strip()
                    item = f"{ip}:{port}" if ip and port else ""
                proxy = _normalize_proxy(item)
                if proxy:
                    return _with_proxy_auth(proxy)
        return None

    for item in text.replace("<br>", "\n").replace("\r", "\n").splitlines():
        proxy = _normalize_proxy(item)
        if proxy:
            return _with_proxy_auth(proxy)
    return None


def _proxy_passes_probe(proxy: str, *, test_url: str | None = None, timeout: int | None = None) -> bool:
    test_url = (test_url or os.environ.get("CRAWLER_IP_POOL_TEST_URL", DEFAULT_TEST_URL)).strip()
    if not test_url:
        return True
    timeout = timeout or _read_int_env("CRAWLER_IP_POOL_TEST_TIMEOUT", 12, 1)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    try:
        with opener.open(test_url, timeout=timeout):
            return True
    except (TimeoutError, urllib.error.URLError, OSError):
        return False


def dynamic_proxy_if_available() -> str | None:
    """Return a tested dynamic proxy from the configured source URL, or ``None``."""
    global _DYNAMIC_FAILURE_UNTIL, _DYNAMIC_PROXY
    _load_env_once()
    now = time.time()
    if _DYNAMIC_PROXY and _DYNAMIC_PROXY[1] > now:
        return _DYNAMIC_PROXY[0]
    if _DYNAMIC_FAILURE_UNTIL > now:
        return None

    proxy = _fetch_dynamic_proxy()
    if not proxy or not _proxy_passes_probe(proxy):
        _DYNAMIC_PROXY = None
        _DYNAMIC_FAILURE_UNTIL = now + _read_int_env("CRAWLER_IP_POOL_FAILURE_TTL_SECONDS", 300, 0)
        return None

    ttl = _read_int_env("CRAWLER_IP_POOL_TTL_SECONDS", 21600, 60)
    # Keep a small margin below provider TTL.
    _DYNAMIC_PROXY = (proxy, now + max(60, ttl - 300))
    _DYNAMIC_FAILURE_UNTIL = 0.0
    return proxy


def _free_proxy_source_urls() -> list[str]:
    raw = os.environ.get("CRAWLER_FREE_PROXY_SOURCES", "").strip()
    if not raw:
        return list(DEFAULT_FREE_PROXY_SOURCES)
    return [item.strip() for item in raw.replace("\n", ",").split(",") if item.strip()]


def _free_proxy_candidates() -> list[str]:
    candidates: list[str] = []
    for url in _free_proxy_source_urls():
        try:
            text = _fetch_url_text(
                url,
                timeout_env="CRAWLER_FREE_PROXY_SOURCE_TIMEOUT",
                default_timeout=8,
                max_bytes=MAX_FREE_SOURCE_RESPONSE_BYTES,
            )
        except (TimeoutError, urllib.error.URLError, OSError, ValueError):
            continue
        candidates.extend(_split_env_list(text))

    deduped: list[str] = []
    seen: set[str] = set()
    for proxy in candidates:
        if proxy not in seen:
            seen.add(proxy)
            deduped.append(proxy)
    random.shuffle(deduped)
    return deduped[: _read_int_env("CRAWLER_FREE_PROXY_MAX_CANDIDATES", 12, 1)]


def free_proxy_if_available(*, test_url: str | None = None) -> str | None:
    """Return a tested free public proxy, intended only for unauthenticated public pages."""
    global _FREE_FAILURE_UNTIL, _FREE_PROXY
    _load_env_once()
    now = time.time()
    if _FREE_PROXY and _FREE_PROXY[1] > now:
        return _FREE_PROXY[0]
    if _FREE_FAILURE_UNTIL > now:
        return None

    timeout = _read_int_env("CRAWLER_FREE_PROXY_TEST_TIMEOUT", 5, 1)
    for proxy in _free_proxy_candidates():
        if _proxy_passes_probe(proxy, test_url=test_url, timeout=timeout):
            ttl = _read_int_env("CRAWLER_FREE_PROXY_TTL_SECONDS", 600, 60)
            _FREE_PROXY = (proxy, now + ttl)
            _FREE_FAILURE_UNTIL = 0.0
            return proxy

    _FREE_PROXY = None
    _FREE_FAILURE_UNTIL = now + _read_int_env("CRAWLER_FREE_PROXY_FAILURE_TTL_SECONDS", 300, 0)
    return None


def proxy_rotate_if_available(*, allow_free_proxy: bool = False, test_url: str | None = None) -> str | None:
    """Return one proxy URL from the IP pool, or ``None`` when the pool is empty."""
    proxies = proxy_candidates()
    if proxies:
        return random.choice(proxies)
    proxy = dynamic_proxy_if_available()
    if proxy:
        return proxy
    if allow_free_proxy:
        return free_proxy_if_available(test_url=test_url)
    return None


def reset_dynamic_proxy_cache() -> None:
    """Clear cached dynamic proxy; intended for tests and manual retry hooks."""
    global _DYNAMIC_FAILURE_UNTIL, _DYNAMIC_PROXY, _FREE_FAILURE_UNTIL, _FREE_PROXY
    _DYNAMIC_PROXY = None
    _DYNAMIC_FAILURE_UNTIL = 0.0
    _FREE_PROXY = None
    _FREE_FAILURE_UNTIL = 0.0


def requests_proxy_mapping() -> dict[str, str] | None:
    proxy = proxy_rotate_if_available()
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def httpx_proxy(*, allow_free_proxy: bool = False, test_url: str | None = None) -> str | None:
    """Return one proxy URL suitable for httpx.Client(proxy=...)."""
    return proxy_rotate_if_available(allow_free_proxy=allow_free_proxy, test_url=test_url)
