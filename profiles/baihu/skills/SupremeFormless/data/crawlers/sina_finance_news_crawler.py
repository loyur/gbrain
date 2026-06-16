#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新浪财经新闻爬虫 - 通过 roll API 抓取财经滚动新闻。

v2: 异步化 (httpx.AsyncClient) + crawl4ai fallback
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

from skills.SupremeFormless.core.stock_matcher import parse_stock_codes
from skills.SupremeFormless.core.framework.base_crawler import BaseCrawler, CST
from skills.SupremeFormless.core.framework.models import CrawlerResult, NewsItem
from skills.SupremeFormless.data.crawlers.anti_crawl import (
    RateLimiter,
    async_random_delay,
    random_request_jitter,
    retry_async_call,
)

logger = logging.getLogger(__name__)

ROLL_API_URL = "https://feed.mix.sina.com.cn/api/roll/get"

_HEADERS = {
    "Referer": "https://finance.sina.com.cn/",
    "Accept": "application/json,text/plain,*/*",
}

_TIMEOUT = httpx.Timeout(30.0, connect=10.0, read=20.0)


@dataclass(frozen=True)
class FeedSpec:
    name: str
    pageid: str
    lid: str
    category: str


DEFAULT_FEEDS: Dict[str, FeedSpec] = {
    "roll": FeedSpec(
        name="roll",
        pageid="155",
        lid="1686",
        category="新浪财经滚动",
    )
}


class SinaFinanceNewsCrawler(BaseCrawler):
    def __init__(
        self,
        feeds: Optional[List[str]] = None,
        max_pages: int = 2,
        page_size: int = 20,
        fetch_details: bool = True,
        use_crawl4ai_fallback: bool = False,
        max_concurrency: int = 8,
        **kwargs,
    ):
        super().__init__(source_name="sina_finance", **kwargs)
        selected = feeds or list(DEFAULT_FEEDS.keys())
        self._feeds = [DEFAULT_FEEDS[name] for name in selected if name in DEFAULT_FEEDS]
        self._max_pages = max(1, max_pages)
        self._page_size = max(1, min(page_size, 50))
        self._fetch_details = fetch_details
        self._use_crawl4ai_fallback = use_crawl4ai_fallback
        self._max_concurrency = max(1, max_concurrency)
        self._rate_limiter = RateLimiter(max_calls=24, period_seconds=60.0)

    async def fetch_page(
        self, spec: FeedSpec, page: int = 1, client: Optional[httpx.AsyncClient] = None
    ) -> List[Dict[str, Any]]:
        params = {
            "pageid": spec.pageid,
            "lid": spec.lid,
            "num": self._page_size,
            "page": page,
        }
        async def _do(c: httpx.AsyncClient) -> List[Dict[str, Any]]:
            await self._rate_limiter.async_wait()
            await async_random_delay(1.5, 3.0)
            resp = await c.get(
                ROLL_API_URL,
                params=params,
                headers=random_request_jitter(_HEADERS),
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            payload = resp.json()
            return payload.get("result", {}).get("data", []) or []

        if client:
            return await retry_async_call(
                lambda: _do(client),
                max_retries=3,
                base_delay=2.0,
                max_delay=8.0,
                label=f"sina roll fetch_page {spec.name} page={page}",
            )
        async with httpx.AsyncClient(headers=random_request_jitter(_HEADERS), timeout=_TIMEOUT) as c:
            return await retry_async_call(
                lambda: _do(c),
                max_retries=3,
                base_delay=2.0,
                max_delay=8.0,
                label=f"sina roll fetch_page {spec.name} page={page}",
            )

    def _build_msg_id(self, raw: Dict[str, Any]) -> str:
        url = raw.get("url") or raw.get("wapurl") or ""
        ctime = str(raw.get("ctime") or raw.get("intime") or "")
        title = (raw.get("title") or "").strip()
        basis = url or f"{title}|{ctime}"
        return f"sina:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:32]}"

    @staticmethod
    def _parse_pub_date(raw: Dict[str, Any]) -> datetime:
        for key in ("ctime", "intime", "mtime"):
            value = raw.get(key)
            if not value:
                continue
            try:
                return datetime.fromtimestamp(int(str(value)), tz=CST)
            except Exception:
                continue
        return datetime.now(CST)

    def _build_stub_item(self, raw: Dict[str, Any], spec: FeedSpec) -> Optional[NewsItem]:
        title = (raw.get("title") or "").strip()
        if not title:
            return None

        url = (raw.get("url") or raw.get("wapurl") or "").strip()
        author = (raw.get("media_name") or "新浪财经").strip()
        pub_date = self._parse_pub_date(raw)
        keywords = (raw.get("keywords") or "").strip()
        summary = (raw.get("intro") or raw.get("ext5") or title).strip()

        return NewsItem(
            msg_id=self._build_msg_id(raw),
            title=title,
            content=summary,
            pub_date=pub_date,
            source="新浪财经",
            category=spec.category,
            author=author,
            url=url,
            stock_codes=[],
            title_hash=self.compute_hash(title),
            extra={
                "feed": spec.name,
                "pageid": spec.pageid,
                "lid": spec.lid,
                "keywords": keywords,
                "media_name": author,
                "raw": {
                    "channelid": raw.get("channelid"),
                    "categoryid": raw.get("categoryid"),
                    "docid": raw.get("docid"),
                    "ctime": raw.get("ctime"),
                    "intime": raw.get("intime"),
                },
            },
        )

    @staticmethod
    def _parse_markdown_document(text: str) -> Tuple[Dict[str, str], str]:
        raw = (text or "").lstrip("\ufeff")
        if not raw.startswith("---\n"):
            return {}, raw.strip()

        parts = raw.split("\n---\n", 1)
        if len(parts) != 2:
            return {}, raw.strip()

        frontmatter, body = parts
        meta: Dict[str, str] = {}
        for line in frontmatter.splitlines()[1:]:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip()
        return meta, body.strip()

    async def _fetch_article_markdown(
        self, url: str, client: httpx.AsyncClient
    ) -> Tuple[Dict[str, str], str]:
        md_url = url if url.endswith(".md") else f"{url}.md"
        async def _do() -> Tuple[Dict[str, str], str]:
            await self._rate_limiter.async_wait()
            resp = await client.get(md_url, headers=random_request_jitter(_HEADERS), timeout=_TIMEOUT)
            resp.raise_for_status()
            return self._parse_markdown_document(resp.text)
        return await retry_async_call(_do, max_retries=3, base_delay=2.0, max_delay=8.0, label="sina markdown detail")

    @staticmethod
    def _extract_html_content(soup: BeautifulSoup) -> str:
        selectors = [
            "#artibody",
            ".article",
            ".article-content",
            ".main-content",
            "article",
            "#article",
            "body",
        ]
        for selector in selectors:
            node = soup.select_one(selector)
            if not node:
                continue
            paragraphs = [p.get_text(" ", strip=True) for p in node.select("p")]
            text = "\n".join(part for part in paragraphs if part)
            if not text:
                text = node.get_text(" ", strip=True)
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) >= 40:
                return text[:5000]
        return ""

    async def _fetch_article_html(
        self, url: str, client: httpx.AsyncClient
    ) -> Dict[str, str]:
        async def _get_html() -> httpx.Response:
            await self._rate_limiter.async_wait()
            resp = await client.get(url, headers=random_request_jitter(_HEADERS), timeout=_TIMEOUT)
            resp.raise_for_status()
            return resp

        resp = await retry_async_call(_get_html, max_retries=3, base_delay=2.0, max_delay=8.0, label="sina html detail")
        soup = BeautifulSoup(resp.text, "html.parser")

        title = ""
        for selector in ("h1.main-title", "h1", "#artibodyTitle"):
            node = soup.select_one(selector)
            if node and node.get_text(strip=True):
                title = node.get_text(" ", strip=True)
                break
        if not title:
            meta_title = soup.select_one("meta[property='og:title']")
            if meta_title and meta_title.get("content"):
                title = str(meta_title.get("content")).strip()

        source = ""
        for selector in (".date-source a", ".source", ".article-editor"):
            node = soup.select_one(selector)
            if node and node.get_text(strip=True):
                source = node.get_text(" ", strip=True)
                break

        published_at = ""
        for selector in (
            "meta[property='article:published_time']",
            "meta[name='weibo: article:create_at']",
        ):
            node = soup.select_one(selector)
            if node and node.get("content"):
                published_at = str(node.get("content")).strip()
                break

        return {
            "title": title,
            "source": source,
            "datetime": published_at,
            "content": self._extract_html_content(soup),
        }

    async def _fetch_article_detail(
        self, url: str, client: httpx.AsyncClient
    ) -> Dict[str, str]:
        if not url:
            return {}

        # Try markdown first
        try:
            meta, body = await self._fetch_article_markdown(url, client)
            return {
                "title": meta.get("title", ""),
                "source": meta.get("source", ""),
                "datetime": meta.get("datetime", ""),
                "content": body,
            }
        except Exception as exc:
            logger.debug("fetch markdown failed for %s: %s", url, exc)

        # Fallback to HTML
        try:
            return await self._fetch_article_html(url, client)
        except Exception as exc:
            logger.warning("fetch article detail failed for %s: %s", url, exc)
            # Try crawl4ai fallback
            if self._use_crawl4ai_fallback:
                try:
                    from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import Crawl4AICrawler
                    c = Crawl4AICrawler()
                    result = await c._fetch_page_sync(url)
                    html = result.get("html") or ""
                    soup = BeautifulSoup(html, "html.parser")
                    return {
                        "title": soup.title.get_text(" ", strip=True) if soup.title else "",
                        "source": "新浪财经",
                        "datetime": "",
                        "content": self._extract_html_content(soup),
                    }
                except Exception as c4a_exc:
                    logger.warning("crawl4ai fallback also failed for %s: %s", url, c4a_exc)
            return {}

    @staticmethod
    def _parse_datetime(value: str) -> Optional[datetime]:
        if not value:
            return None
        text = value.strip()
        for fmt in ("%Y-%m-%dT%H:%M:%S+08:00", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)
                return parsed.replace(tzinfo=CST) if parsed.tzinfo is None else parsed
            except ValueError:
                continue
        return None

    async def _hydrate_item(
        self, stub: NewsItem, client: httpx.AsyncClient
    ) -> NewsItem:
        detail = await self._fetch_article_detail(stub.url, client) if self._fetch_details else {}
        content = detail.get("content") or stub.content or stub.title
        title = detail.get("title") or stub.title
        author = detail.get("source") or stub.author
        pub_date = self._parse_datetime(detail.get("datetime", "")) or stub.pub_date or datetime.now(CST)
        keywords = str(stub.extra.get("keywords") or "")
        stock_codes = parse_stock_codes(f"{title}\n{content}\n{keywords}")

        stub.title = title
        stub.content = content[:5000]
        stub.author = author
        stub.pub_date = pub_date
        stub.stock_codes = stock_codes
        return stub

    async def _run_async(self) -> CrawlerResult:
        logger.info("📡 Starting SinaFinanceNewsCrawler...")
        all_items: List[NewsItem] = []
        inserted_total = 0

        async with httpx.AsyncClient(
            headers=random_request_jitter(_HEADERS),
            timeout=_TIMEOUT,
            follow_redirects=True,
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=20),
        ) as client:
            try:
                for spec in self._feeds:
                    logger.info("  Processing feed: %s", spec.name)
                    for page in range(1, self._max_pages + 1):
                        raw_list = await self.fetch_page(spec, page=page, client=client)
                        if not raw_list:
                            break

                        stubs = [item for raw in raw_list if (item := self._build_stub_item(raw, spec))]
                        if not stubs:
                            continue

                        existing_ids = self._msg_id_exists_batch([item.msg_id for item in stubs])
                        fresh_stubs = [item for item in stubs if item.msg_id not in existing_ids]
                        if not fresh_stubs:
                            break

                        # Hydrate details concurrently
                        sem = asyncio.Semaphore(self._max_concurrency)
                        async def _hydrate(item: NewsItem) -> NewsItem:
                            async with sem:
                                return await self._hydrate_item(item, client)

                        fresh_items = await asyncio.gather(
                            *[_hydrate(item) for item in fresh_stubs],
                            return_exceptions=True,
                        )
                        fresh_items = [item for item in fresh_items if isinstance(item, NewsItem)]

                        inserted = self._save_news_batch(fresh_items)
                        inserted_total += inserted
                        all_items.extend(fresh_items)

                return CrawlerResult(
                    status="success",
                    items_crawled=inserted_total,
                    items=all_items,
                    source_name=self.source_name,
                )
            except Exception as exc:
                logger.exception("Sina finance crawler failed")
                return CrawlerResult(status="error", error=str(exc), source_name=self.source_name)

    def run(self) -> CrawlerResult:
        """同步入口（保持接口不变）。"""
        return asyncio.run(self._run_async())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    crawler = SinaFinanceNewsCrawler(max_pages=1, page_size=5)
    result = crawler.run()
    print(f"Result: {result.status}, items: {result.items_crawled}")
