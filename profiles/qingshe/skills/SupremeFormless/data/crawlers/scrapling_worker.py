#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Isolated Scrapling worker.

This script is intentionally dependency-light and is meant to run under a
separate Python environment that has Scrapling installed. The main
SupremeFormless venv should not import Scrapling directly.
"""

from __future__ import annotations

import json
import re
import sys
import time
from html.parser import HTMLParser
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin


class _ContentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title_parts: List[str] = []
        self.text_parts: List[str] = []
        self.links: List[Dict[str, str]] = []
        self._tag_stack: List[str] = []
        self._current_link: Optional[Dict[str, str]] = None

    def handle_starttag(self, tag: str, attrs: List[tuple[str, Optional[str]]]):
        self._tag_stack.append(tag)
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href:
                self._current_link = {"href": href, "text": ""}

    def handle_endtag(self, tag: str):
        if tag == "a" and self._current_link:
            self.links.append(self._current_link)
            self._current_link = None
        for idx in range(len(self._tag_stack) - 1, -1, -1):
            if self._tag_stack[idx] == tag:
                del self._tag_stack[idx:]
                break

    def handle_data(self, data: str):
        if not data or any(tag in {"script", "style", "noscript"} for tag in self._tag_stack):
            return
        text = data.strip()
        if not text:
            return
        if self._tag_stack and self._tag_stack[-1] == "title":
            self.title_parts.append(text)
        self.text_parts.append(text)
        if self._current_link is not None:
            prior = self._current_link.get("text", "")
            self._current_link["text"] = f"{prior} {text}".strip()


def _compact_text(parts: Iterable[str], limit: int = 5000) -> str:
    text = re.sub(r"\s+", " ", " ".join(part for part in parts if part)).strip()
    return text[:limit]


def _decode_body(page: Any) -> str:
    body = getattr(page, "body", b"") or b""
    if isinstance(body, bytes):
        encoding = getattr(page, "encoding", None) or "utf-8"
        return body.decode(str(encoding), errors="replace")
    return str(body)


def _extract_selector(page: Any, selector: Any, *, adaptive_default: bool = False) -> Any:
    if isinstance(selector, str):
        query = selector
        mode = "css"
        want_all = False
        adaptive = adaptive_default
        auto_save = False
        identifier = None
    elif isinstance(selector, dict):
        query = str(selector.get("query") or selector.get("selector") or "")
        mode = str(selector.get("mode") or "css").lower()
        want_all = bool(selector.get("all", False))
        adaptive = bool(selector.get("adaptive", adaptive_default))
        auto_save = bool(selector.get("auto_save", False))
        identifier = selector.get("identifier")
    else:
        return None

    if not query:
        return None

    kwargs: Dict[str, Any] = {}
    if adaptive:
        kwargs["adaptive"] = True
    if auto_save:
        kwargs["auto_save"] = True
    if identifier:
        kwargs["identifier"] = str(identifier)

    selected = page.xpath(query, **kwargs) if mode == "xpath" else page.css(query, **kwargs)
    if want_all:
        return [str(item) for item in selected.getall()]
    return str(selected.get(default=""))


def _fetch(payload: Dict[str, Any]) -> Dict[str, Any]:
    from scrapling.fetchers import DynamicFetcher, Fetcher, StealthyFetcher

    url = str(payload["url"])
    backend = str(payload.get("backend") or "static").lower()
    adaptive = bool(payload.get("adaptive", False))
    adaptive_domain = payload.get("adaptive_domain")

    fetcher_cls: Any
    if backend == "dynamic":
        fetcher_cls = DynamicFetcher
    elif backend == "stealthy":
        fetcher_cls = StealthyFetcher
    else:
        fetcher_cls = Fetcher
        backend = "static"

    selector_config: Dict[str, Any] = {"adaptive": adaptive}
    if adaptive_domain:
        selector_config["adaptive_domain"] = str(adaptive_domain)

    fetch_kwargs: Dict[str, Any] = {"selector_config": selector_config}
    timeout_ms = int(payload.get("timeout_ms") or 30000)
    if backend == "static":
        fetch_kwargs["timeout"] = max(1, int(timeout_ms / 1000))
        page = fetcher_cls.get(url, **fetch_kwargs)
    else:
        fetch_kwargs.update(
            {
                "timeout": timeout_ms,
                "headless": bool(payload.get("headless", True)),
                "disable_resources": bool(payload.get("disable_resources", True)),
            }
        )
        for key in ("wait_selector", "wait_selector_state", "proxy", "cdp_url"):
            if payload.get(key):
                fetch_kwargs[key] = payload[key]
        for key in ("network_idle", "real_chrome"):
            if key in payload:
                fetch_kwargs[key] = bool(payload[key])
        if backend == "stealthy":
            for key in ("block_webrtc", "hide_canvas", "solve_cloudflare"):
                if key in payload:
                    fetch_kwargs[key] = bool(payload[key])
        page = fetcher_cls.fetch(url, **fetch_kwargs)

    html = _decode_body(page)
    parser = _ContentParser()
    parser.feed(html)

    selectors = payload.get("selectors") or {}
    extracted = {
        str(name): _extract_selector(page, selector, adaptive_default=adaptive)
        for name, selector in selectors.items()
        if str(name).strip()
    }

    base_url = str(getattr(page, "url", None) or url)
    links = [
        {
            "url": urljoin(base_url, link["href"]),
            "text": re.sub(r"\s+", " ", link.get("text", "")).strip(),
        }
        for link in parser.links[: int(payload.get("link_limit") or 200)]
        if link.get("href")
    ]

    return {
        "success": True,
        "backend": f"scrapling:{backend}",
        "url": url,
        "final_url": base_url,
        "status": getattr(page, "status", None),
        "reason": getattr(page, "reason", ""),
        "title": _compact_text(parser.title_parts, limit=300),
        "text": _compact_text(parser.text_parts),
        "html": html[: int(payload.get("html_limit") or 200000)],
        "links": links,
        "selectors": extracted,
        "error": "",
    }


def main() -> int:
    started = time.time()
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not payload.get("url"):
            raise ValueError("missing url")
        result = _fetch(payload)
    except Exception as exc:
        result = {
            "success": False,
            "backend": "scrapling",
            "error": str(exc),
        }
    result["duration_sec"] = round(time.time() - started, 3)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
