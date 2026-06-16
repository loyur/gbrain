from skills.SupremeFormless.data.crawlers import ip_pool


def _clear_proxy_env(monkeypatch):
    ip_pool.reset_dynamic_proxy_cache()
    monkeypatch.setattr(ip_pool, "_ENV_LOADED", True)
    for name in (
        "CRAWLER_IP_POOL",
        "CRAWLER_PROXY_LIST",
        "PROXY_LIST",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "CRAWLER_IP_POOL_SOURCE_URL",
        "CRAWLER_IP_POOL_AUTH_KEY",
        "CRAWLER_IP_POOL_AUTH_PASSWORD",
        "CRAWLER_IP_POOL_FAILURE_TTL_SECONDS",
        "CRAWLER_FREE_PROXY_SOURCES",
        "CRAWLER_FREE_PROXY_FAILURE_TTL_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_proxy_candidates_empty_pool_keeps_direct_mode(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))

    assert ip_pool.proxy_candidates() == []
    assert ip_pool.proxy_rotate_if_available() is None
    assert ip_pool.requests_proxy_mapping() is None
    assert ip_pool.httpx_proxy() is None


def test_proxy_candidates_read_file_and_normalize_bare_host(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    pool_file = tmp_path / "crawler_ip_pool.txt"
    pool_file.write_text(
        "\n".join(
            [
                "# comment",
                "127.0.0.1:7890",
                "http://user:pass@proxy.example.com:8080",
                "127.0.0.1:7890",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(pool_file))

    assert ip_pool.proxy_candidates() == [
        "http://127.0.0.1:7890",
        "http://user:pass@proxy.example.com:8080",
    ]


def test_proxy_candidates_include_env_pool(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL", "10.0.0.1:8000,https://proxy.example.com:8443")

    assert ip_pool.proxy_candidates() == [
        "http://10.0.0.1:8000",
        "https://proxy.example.com:8443",
    ]


def test_proxy_candidates_ignore_global_proxy_env(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("HTTP_PROXY", "http://global-proxy.example.com:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://global-proxy.example.com:8443")

    assert ip_pool.proxy_candidates() == []


def test_dynamic_proxy_returns_none_when_probe_fails(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL_SOURCE_URL", "https://pool.example/get")
    monkeypatch.setattr(ip_pool, "_fetch_dynamic_proxy", lambda: "http://127.0.0.1:7890")
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda _proxy: False)

    assert ip_pool.proxy_rotate_if_available() is None


def test_dynamic_proxy_uses_tested_source_proxy(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL_SOURCE_URL", "https://pool.example/get")
    monkeypatch.setattr(ip_pool, "_fetch_dynamic_proxy", lambda: "http://127.0.0.1:7890")
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda _proxy: True)

    assert ip_pool.proxy_rotate_if_available() == "http://127.0.0.1:7890"


def test_dynamic_proxy_adds_auth_to_provider_ip(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL_SOURCE_URL", "https://pool.example/get")
    monkeypatch.setenv("CRAWLER_IP_POOL_AUTH_KEY", "authkey")
    monkeypatch.setenv("CRAWLER_IP_POOL_AUTH_PASSWORD", "authpwd")
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda _proxy: True)

    class FakeResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size: int = -1) -> bytes:
            return b"1.2.3.4:5678"

    class FakeOpener:
        def open(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(ip_pool.urllib.request, "build_opener", lambda *_args, **_kwargs: FakeOpener())

    assert ip_pool.dynamic_proxy_if_available() == "http://authkey:authpwd@1.2.3.4:5678"


def test_dynamic_proxy_reads_provider_json_response(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL_SOURCE_URL", "https://pool.example/get")
    monkeypatch.setenv("CRAWLER_IP_POOL_AUTH_KEY", "authkey")
    monkeypatch.setenv("CRAWLER_IP_POOL_AUTH_PASSWORD", "authpwd")
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda _proxy: True)

    class FakeResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size: int = -1) -> bytes:
            return b'{"code":"SUCCESS","data":[{"proxy_ip":"1.2.3.4","server":"1.2.3.4:5678"}]}'

    class FakeOpener:
        def open(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(ip_pool.urllib.request, "build_opener", lambda *_args, **_kwargs: FakeOpener())

    assert ip_pool.dynamic_proxy_if_available() == "http://authkey:authpwd@1.2.3.4:5678"


def test_dynamic_proxy_ignores_provider_json_without_data(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setenv("CRAWLER_IP_POOL_SOURCE_URL", "https://pool.example/get")
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda _proxy: True)

    class FakeResponse:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _size: int = -1) -> bytes:
            return b'{"code":"FAIL","message":"no proxy"}'

    class FakeOpener:
        def open(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(ip_pool.urllib.request, "build_opener", lambda *_args, **_kwargs: FakeOpener())

    assert ip_pool.dynamic_proxy_if_available() is None


def test_httpx_proxy_does_not_use_free_pool_by_default(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setattr(ip_pool, "_fetch_dynamic_proxy", lambda: None)
    monkeypatch.setattr(ip_pool, "free_proxy_if_available", lambda **_kwargs: "http://free.example.com:8080")

    assert ip_pool.httpx_proxy() is None


def test_httpx_proxy_can_use_tested_free_pool_when_allowed(monkeypatch, tmp_path):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("CRAWLER_IP_POOL_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setattr(ip_pool, "_fetch_dynamic_proxy", lambda: None)
    monkeypatch.setattr(ip_pool, "_free_proxy_candidates", lambda: ["http://free.example.com:8080"])
    monkeypatch.setattr(ip_pool, "_proxy_passes_probe", lambda proxy, **_kwargs: proxy == "http://free.example.com:8080")

    assert ip_pool.httpx_proxy(allow_free_proxy=True, test_url="https://www.jiuyangongshe.com/") == "http://free.example.com:8080"
