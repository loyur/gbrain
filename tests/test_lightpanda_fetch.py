from __future__ import annotations

import subprocess
from unittest.mock import patch

from scripts import lightpanda_fetch


def test_resolve_lightpanda_bin_prefers_executable_explicit_path(tmp_path) -> None:
    binary = tmp_path / "lightpanda"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)

    assert lightpanda_fetch.resolve_lightpanda_bin(str(binary)) == str(binary)


def test_rejects_non_http_urls() -> None:
    try:
        lightpanda_fetch.fetch_url("file:///tmp/demo.html")
    except ValueError as exc:
        assert "http/https" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_domain_allowlist_blocks_unknown_domain() -> None:
    result = lightpanda_fetch.fetch_url(
        "https://example.com/page",
        allowed_domains=["allowed.example"],
        allow_static_fallback=False,
    )

    assert result.ok is False
    assert result.backend == "policy"
    assert result.error == "domain is not allowlisted"


def test_lightpanda_success_uses_fetch_command() -> None:
    completed = subprocess.CompletedProcess(
        args=["lightpanda"],
        returncode=0,
        stdout="# Title\n",
        stderr="",
    )

    with patch.object(lightpanda_fetch, "resolve_lightpanda_bin", return_value="/bin/lightpanda"), patch(
        "scripts.lightpanda_fetch.subprocess.run", return_value=completed
    ) as run:
        result = lightpanda_fetch.fetch_url(
            "https://example.com",
            dump="markdown",
            allow_static_fallback=False,
            wait_ms=250,
        )

    assert result.ok is True
    assert result.backend == "lightpanda"
    assert result.content == "# Title\n"
    command = run.call_args.args[0]
    assert command[:5] == ["/bin/lightpanda", "fetch", "https://example.com", "--dump", "markdown"]
    assert "--block-private-networks" in command
    assert "--obey-robots" in command
    assert "--wait-ms" in command
    assert run.call_args.kwargs["env"]["LIGHTPANDA_DISABLE_TELEMETRY"] == "true"


def test_lightpanda_failure_can_fallback_to_static_fetch() -> None:
    completed = subprocess.CompletedProcess(
        args=["lightpanda"],
        returncode=1,
        stdout="",
        stderr="network error",
    )
    static_result = lightpanda_fetch.FetchResult(
        ok=True,
        backend="urllib",
        url="https://example.com",
        final_url="https://example.com",
        status_code=200,
        dump="html",
        content="<html>ok</html>",
    )

    with patch.object(lightpanda_fetch, "resolve_lightpanda_bin", return_value="/bin/lightpanda"), patch(
        "scripts.lightpanda_fetch.subprocess.run", return_value=completed
    ), patch.object(lightpanda_fetch, "_static_fetch", return_value=static_result):
        result = lightpanda_fetch.fetch_url("https://example.com", dump="html", allow_static_fallback=True)

    assert result == static_result


def test_lightpanda_allowlist_preflight_blocks_cross_domain_redirect() -> None:
    with patch.object(lightpanda_fetch, "resolve_lightpanda_bin", return_value="/bin/lightpanda"), patch.object(
        lightpanda_fetch, "_resolve_final_http_url", return_value=("https://evil.example/page", None)
    ), patch("scripts.lightpanda_fetch.subprocess.run") as run:
        result = lightpanda_fetch.fetch_url(
            "https://example.com/page",
            allowed_domains=["example.com"],
            allow_static_fallback=False,
        )

    assert result.ok is False
    assert result.backend == "policy"
    assert result.url == "https://evil.example/page"
    run.assert_not_called()


def test_missing_lightpanda_without_fallback_reports_error() -> None:
    with patch.object(lightpanda_fetch, "resolve_lightpanda_bin", return_value=None):
        result = lightpanda_fetch.fetch_url("https://example.com", allow_static_fallback=False)

    assert result.ok is False
    assert result.backend == "lightpanda"
    assert result.error == "lightpanda binary not found"


def test_static_fetch_checks_robots_before_network_fetch() -> None:
    with patch.object(lightpanda_fetch, "_robots_allowed", return_value=(False, "robots denied")), patch.object(
        lightpanda_fetch._NO_REDIRECT_OPENER, "open"
    ) as open_no_redirect:
        result = lightpanda_fetch._static_fetch("https://example.com/private", 1.0, True, "agent", "html")

    assert result.ok is False
    assert result.error == "robots denied"
    open_no_redirect.assert_not_called()


def test_static_fetch_rejects_markdown_dump() -> None:
    result = lightpanda_fetch._static_fetch("https://example.com", 1.0, False, "agent", "markdown")

    assert result.ok is False
    assert result.backend == "urllib"
    assert result.error == "static fallback supports dump=html only"


def test_static_fetch_decodes_response() -> None:
    class Headers:
        def get_content_charset(self):
            return "utf-8"

    class Response:
        status = 200
        headers = Headers()

        def read(self):
            return "<html>ok</html>".encode("utf-8")

        def geturl(self):
            return "https://example.com/final"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    response = Response()

    with patch.object(lightpanda_fetch, "_robots_allowed", return_value=(True, None)), patch.object(
        lightpanda_fetch._NO_REDIRECT_OPENER, "open", return_value=response
    ):
        result = lightpanda_fetch._static_fetch("https://example.com", 1.0, True, "agent", "html")

    assert result.ok is True
    assert result.backend == "urllib"
    assert result.final_url == "https://example.com/final"
    assert result.content == "<html>ok</html>"


def test_static_fetch_blocks_cross_domain_redirect() -> None:
    class Headers:
        def get_content_charset(self):
            return "utf-8"

    class Response:
        status = 200
        headers = Headers()

        def read(self):
            return "<html>redirected</html>".encode("utf-8")

        def geturl(self):
            return "https://evil.example/final"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    with patch.object(lightpanda_fetch, "_robots_allowed", return_value=(True, None)), patch.object(
        lightpanda_fetch._NO_REDIRECT_OPENER, "open", return_value=Response()
    ):
        result = lightpanda_fetch._static_fetch(
            "https://example.com",
            1.0,
            True,
            "agent",
            "html",
            allowed_domains=["example.com"],
        )

    assert result.ok is False
    assert result.backend == "policy"
    assert result.final_url == "https://evil.example/final"
