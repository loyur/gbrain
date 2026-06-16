#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EastMoney fast-news client for the np-weblist kuaixun API."""

from __future__ import annotations

import html
import json
import logging
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

LOGGER = logging.getLogger(__name__)

FAST_NEWS_URL = "https://np-weblist.eastmoney.com/comm/web/getFastNewsList"
DETAIL_URL_TEMPLATE = "https://finance.eastmoney.com/a/{code}.html"

DEFAULT_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://kuaixun.eastmoney.com/",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
}


@dataclass(frozen=True)
class FastNewsItem:
    """Normalized EastMoney fast-news row."""

    code: str
    real_sort: str
    show_time: str
    title: str
    summary: str = ""
    stock_list: list[str] = field(default_factory=list)
    title_color: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def detail_url(self) -> str:
        if not self.code:
            return ""
        return DETAIL_URL_TEMPLATE.format(code=self.code)

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "FastNewsItem":
        stock_list = raw.get("stockList") or raw.get("StockList") or []
        if isinstance(stock_list, str):
            stock_list = [part.strip() for part in stock_list.split(",") if part.strip()]
        if not isinstance(stock_list, list):
            stock_list = []

        title_color = raw.get("titleColor", raw.get("TitleColor"))
        try:
            normalized_title_color = int(title_color) if title_color is not None else None
        except (TypeError, ValueError):
            normalized_title_color = None

        return cls(
            code=str(raw.get("code") or raw.get("Code") or raw.get("newsid") or "").strip(),
            real_sort=str(raw.get("realSort") or raw.get("RealSort") or "").strip(),
            show_time=str(raw.get("showTime") or raw.get("ShowTime") or "").strip(),
            title=str(raw.get("title") or raw.get("Title") or "").strip(),
            summary=str(raw.get("summary") or raw.get("Summary") or "").strip(),
            stock_list=[str(item).strip() for item in stock_list if str(item).strip()],
            title_color=normalized_title_color,
            raw=raw,
        )


class EastMoneyKuaixunClient:
    """Small synchronous client for EastMoney kuaixun polling."""

    def __init__(self, timeout: float = 20.0, headers: dict[str, str] | None = None):
        self.timeout = timeout
        self.headers = {**DEFAULT_HEADERS, **(headers or {})}

    def fetch_page(self, *, sort_end: str = "", page_size: int = 20) -> tuple[list[FastNewsItem], str]:
        params = {
            "client": "web",
            "biz": "web_724",
            "fastColumn": "102",
            "sortEnd": sort_end,
            "pageSize": str(page_size),
            "req_trace": str(int(time.time() * 1000)),
        }
        url = f"{FAST_NEWS_URL}?{urllib.parse.urlencode(params)}"
        payload = self._get_json(url)
        data = payload.get("data") or {}
        rows = (
            data.get("fastNewsList")
            or data.get("newsList")
            or data.get("list")
            or []
        )
        if not isinstance(rows, list):
            rows = []
        items = [FastNewsItem.from_raw(row) for row in rows if isinstance(row, dict)]
        next_sort_end = str(data.get("sortEnd") or "").strip()
        return items, next_sort_end

    def fetch_latest(self, *, page_size: int = 20) -> list[FastNewsItem]:
        items, _ = self.fetch_page(page_size=page_size)
        return items

    def fetch_detail(self, code: str) -> str:
        code = str(code or "").strip()
        if not code:
            return ""
        url = DETAIL_URL_TEMPLATE.format(code=urllib.parse.quote(code, safe=""))
        try:
            text = self._get_text(url, headers={"Accept": "text/html,application/xhtml+xml"})
        except Exception as exc:
            LOGGER.warning("failed to fetch kuaixun detail code=%s: %s", code, exc)
            return ""
        return _extract_content_body(text)

    def _get_json(self, url: str) -> dict[str, Any]:
        text = self._get_text(url)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, flags=re.S)
            if not match:
                raise
            parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else {}

    def _get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        req = urllib.request.Request(url, headers={**self.headers, **(headers or {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def _extract_content_body(page_html: str) -> str:
    if not page_html:
        return ""
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(page_html, "html.parser")
        body = soup.select_one("#ContentBody")
        if body:
            return body.get_text("\n", strip=True)
    except Exception:
        LOGGER.debug("bs4 detail parsing failed; falling back to regex", exc_info=True)

    match = re.search(
        r"<(?P<tag>[^>\s]+)[^>]+id=[\"']ContentBody[\"'][^>]*>(?P<body>.*?)</(?P=tag)>",
        page_html,
        flags=re.I | re.S,
    )
    if not match:
        return ""
    body = re.sub(r"<br\s*/?>", "\n", match.group("body"), flags=re.I)
    body = re.sub(r"<[^>]+>", "", body)
    body = html.unescape(body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()
