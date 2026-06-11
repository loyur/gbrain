#!/usr/bin/env python3
"""Refresh Perplexity cookies from an already-running Chrome via Playwright CDP.

Reads Chrome's DevToolsActivePort file, connects to the existing Chrome via
Playwright CDP, extracts cookies for https://www.perplexity.ai, and writes them
to ~/.hermes/perplexity_cookies.json.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

DEVTOOLS_ACTIVE_PORT = Path(
    "~/Library/Application Support/Google/Chrome/DevToolsActivePort"
).expanduser()
COOKIE_PATH = Path("~/.hermes/perplexity_cookies.json").expanduser()
PERPLEXITY_URL = "https://www.perplexity.ai"
SESSION_COOKIE_NAME = "__Secure-next-auth.session-token"


class CookieRefreshError(RuntimeError):
    """Raised when cookies cannot be refreshed from Chrome."""


def eprint(message: str) -> None:
    print(message, file=sys.stderr)


def load_playwright() -> tuple[Callable[[], Any], type[Exception]]:
    """Import Playwright lazily so missing dependency gets a clean message."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:
        if exc.name == "playwright":
            raise CookieRefreshError(
                "Playwright 未安装。请先安装：python3 -m pip install playwright"
            ) from exc
        raise
    return sync_playwright, PlaywrightError


def read_devtools_endpoint(path: Path = DEVTOOLS_ACTIVE_PORT) -> str:
    """Return the Chrome CDP WebSocket endpoint from DevToolsActivePort."""
    if not path.exists():
        raise CookieRefreshError(
            "未找到 Chrome DevToolsActivePort 文件。请确认 Chrome 正在运行，"
            "且已启用远程调试。"
        )

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise CookieRefreshError(f"无法读取 DevToolsActivePort：{path}: {exc}") from exc

    if len(lines) < 2 or not lines[0].strip().isdigit() or not lines[1].strip():
        raise CookieRefreshError(
            f"DevToolsActivePort 格式异常：{path}。应包含第一行端口、第二行 WS 路径。"
        )

    port = lines[0].strip()
    ws_path = lines[1].strip()
    if ws_path.startswith(("ws://", "wss://")):
        return ws_path
    if not ws_path.startswith("/"):
        ws_path = f"/{ws_path}"
    return f"ws://127.0.0.1:{port}{ws_path}"


def extract_perplexity_cookies(ws_endpoint: str) -> list[dict[str, Any]]:
    """Connect to Chrome over CDP and return cookies for Perplexity."""
    sync_playwright, PlaywrightError = load_playwright()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(ws_endpoint)
            try:
                if not browser.contexts:
                    raise CookieRefreshError(
                        "Chrome CDP 已连接，但没有可用浏览器上下文。请确认普通 Chrome 窗口已打开。"
                    )
                for ctx in browser.contexts:
                    cookies = ctx.cookies(PERPLEXITY_URL)
                    if any(
                        c.get("name") == SESSION_COOKIE_NAME
                        and "perplexity.ai" in c.get("domain", "")
                        for c in cookies
                    ):
                        return cookies
                raise CookieRefreshError(
                    "未在任一 Chrome Profile 的上下文中找到 Perplexity 登录 cookie。"
                    "请确认 Chrome 中已登录 Perplexity。"
                )
            finally:
                browser.close()
    except CookieRefreshError:
        raise
    except PlaywrightError as exc:
        message = str(exc)
        lowered = message.lower()
        if "403" in message or "forbidden" in lowered:
            raise CookieRefreshError(
                "连接 Chrome CDP 返回 403 Forbidden：需要用户在 Chrome 中授权，"
                "或当前远程调试端口不允许访问。"
            ) from exc
        if "econnrefused" in lowered or "connection refused" in lowered:
            raise CookieRefreshError(
                "无法连接 Chrome 远程调试端口：请确认 Chrome 正在运行且远程调试已启用。"
            ) from exc
        raise CookieRefreshError(f"连接 Chrome CDP 失败：{exc}") from exc


def validate_cookies(cookies: list[dict[str, Any]]) -> None:
    if not cookies:
        raise CookieRefreshError(
            "未提取到 perplexity.ai cookies。请先在 Chrome 中打开并登录 Perplexity。"
        )

    if not any(cookie.get("name") == SESSION_COOKIE_NAME for cookie in cookies):
        raise CookieRefreshError(
            f"已提取 {len(cookies)} 个 cookie，但缺少 {SESSION_COOKIE_NAME}。"
            "请确认 Chrome 中已登录 Perplexity Pro。"
        )


def save_cookies(cookies: list[dict[str, Any]], path: Path = COOKIE_PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cookies, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(path, 0o600)
    except OSError as exc:
        raise CookieRefreshError(f"无法写入 Cookie 文件：{path}: {exc}") from exc


def refresh_cookies() -> Path:
    ws_endpoint = read_devtools_endpoint()
    cookies = extract_perplexity_cookies(ws_endpoint)
    validate_cookies(cookies)
    save_cookies(cookies)
    return COOKIE_PATH


def main() -> int:
    try:
        path = refresh_cookies()
    except CookieRefreshError as exc:
        eprint(f"错误：{exc}")
        return 1

    print(f"已刷新 Perplexity cookies：{path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
