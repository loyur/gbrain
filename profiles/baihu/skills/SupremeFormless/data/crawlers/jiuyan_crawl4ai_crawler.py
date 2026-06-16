#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""韭研公社 crawl4ai 爬虫。

通过复用已登录的 Chrome CDP 会话，使用 crawl4ai 统一抓取列表页与详情页，
减少与 zsxq Browser Relay 并行维护两套原始 websocket 导航逻辑。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from typing import Any, Dict, List, Optional

import requests

_CRAWL4AI_IMPORT_ERROR: Exception | None = None
try:
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
except Exception as exc:  # crawl4ai 部分版本在 Python<3.10 会因依赖类型注解导入失败
    AsyncWebCrawler = BrowserConfig = CacheMode = CrawlerRunConfig = None  # type: ignore[assignment]
    _CRAWL4AI_IMPORT_ERROR = exc

from skills.SupremeFormless.data.crawlers.http_safety import COOLDOWN_RANGE, COOLDOWN_REQUESTS, DETAIL_DELAY_RANGE, LIST_DELAY_RANGE
from skills.SupremeFormless.data.crawlers.jiuyan_crawler import (
    JiuYanCrawler,
    _extract_detail_from_html,
    _extract_list_from_html,
    _extract_list_from_nuxt_page,
)

logger = logging.getLogger(__name__)


def resolve_cdp_ws_url() -> str:
    raw = (os.environ.get("CDP_URL") or os.environ.get("ZSXQ_CDP_URL") or "").strip()
    if raw.startswith(("ws://", "wss://")):
        return raw
    if raw.startswith(("http://", "https://")):
        try:
            resp = requests.get(raw, timeout=5)
            resp.raise_for_status()
            ws = resp.json().get("webSocketDebuggerUrl")
        except requests.RequestException as exc:
            raise RuntimeError(f"CDP endpoint 不可用: {raw}: {exc}") from exc
        if not ws:
            raise RuntimeError(f"CDP endpoint 未返回 webSocketDebuggerUrl: {raw}")
        return ws

    host = os.environ.get("CDP_HOST", "127.0.0.1")
    port = int(os.environ.get("CDP_PORT") or os.environ.get("ZSXQ_CDP_PORT") or 9222)
    endpoint = f"http://{host}:{port}/json/version"
    try:
        resp = requests.get(endpoint, timeout=5)
        resp.raise_for_status()
        ws = resp.json().get("webSocketDebuggerUrl")
    except requests.RequestException as exc:
        raise RuntimeError(f"CDP endpoint 不可用: {endpoint}: {exc}") from exc
    if not ws:
        raise RuntimeError(f"无法从 http://{host}:{port}/json/version 获取 CDP websocket")
    return ws


class JiuYanCrawl4AICrawler(JiuYanCrawler):
    """基于 crawl4ai + CDP 的韭研公社爬虫。

    抓取链路切到 crawl4ai，但沿用 HTTP 版 `JiuYanCrawler` 的
    入库/去重/股票池写入逻辑，避免回退到早期 browser 版的旧 schema。
    """

    def __init__(self, config_path: Optional[str] = None):
        super().__init__(config_path=config_path)
        if _CRAWL4AI_IMPORT_ERROR is not None:
            raise RuntimeError(f"crawl4ai 组件不可用: {_CRAWL4AI_IMPORT_ERROR}") from _CRAWL4AI_IMPORT_ERROR
        cdp_url = resolve_cdp_ws_url()
        self.browser_config = BrowserConfig(
            browser_type="chromium",
            headless=False,
            use_managed_browser=False,
            cdp_url=cdp_url,
            verbose=False,
        )
        self.run_config = {
            "cache_mode": CacheMode.BYPASS,
            "page_timeout": 45000,
            "wait_until": "domcontentloaded",
            "word_count_threshold": 1,
            "verbose": False,
        }
        self._crawl4ai_request_count = 0

    async def _fetch_html(self, crawler: AsyncWebCrawler, url: str, scroll_rounds: int = 0, *, is_detail: bool = False) -> str:
        js_code = []
        for _ in range(max(0, scroll_rounds)):
            js_code.extend(
                [
                    "window.scrollTo(0, document.body.scrollHeight);",
                    "await new Promise(r => setTimeout(r, 800));",
                ]
            )

        lower, upper = DETAIL_DELAY_RANGE if is_detail else LIST_DELAY_RANGE
        await asyncio.sleep(random.uniform(lower, upper))
        config = CrawlerRunConfig(
            **self.run_config,
            js_code=js_code or None,
            delay_before_return_html=1.2 if is_detail else 0.8,
        )
        result = await crawler.arun(url=url, config=config)
        self._crawl4ai_request_count += 1
        if self._crawl4ai_request_count % COOLDOWN_REQUESTS == 0:
            await asyncio.sleep(random.uniform(*COOLDOWN_RANGE))
        if not getattr(result, "success", False):
            raise RuntimeError(getattr(result, "error_message", "crawl4ai 抓取失败"))
        return (getattr(result, "html", "") or "").strip()

    async def _crawl_list_page(self, crawler: AsyncWebCrawler, path: str) -> List[Dict[str, Any]]:
        url = f"{self.base_url}{path}"
        logger.info("jiuyan list -> %s", url)
        html = await self._fetch_html(crawler, url, scroll_rounds=2, is_detail=False)
        return _extract_list_from_nuxt_page(html, page_key=path.lstrip("/")) or _extract_list_from_html(html)

    async def _crawl_article_detail(
        self,
        crawler: AsyncWebCrawler,
        article_id: str,
    ) -> Optional[Dict[str, Any]]:
        url = f"{self.base_url}/a/{article_id}"
        html = await self._fetch_html(crawler, url, scroll_rounds=0, is_detail=True)
        return _extract_detail_from_html(html, article_id, url)

    async def _async_run(self) -> Dict[str, Any]:
        logger.info("🌿 韭研公社 crawl4ai 爬虫启动")
        all_articles: List[Dict[str, Any]] = []
        saved_news = 0
        saved_stocks = 0

        async with AsyncWebCrawler(config=self.browser_config) as crawler:
            for page_cfg in self.config.get("list_pages", []):
                path = page_cfg["path"]
                name = page_cfg["name"]
                logger.info("抓取列表页: %s (%s)", name, path)
                articles = await self._crawl_list_page(crawler, path)
                logger.info("列表页 %s 获取 %d 条", name, len(articles))
                all_articles.extend(articles)

            if not all_articles:
                return {"status": "empty", "items_crawled": 0}

            seen_ids = set()
            unique_articles = []
            for article in all_articles:
                article_id = article.get("article_id")
                if not article_id or article_id in seen_ids:
                    continue
                seen_ids.add(article_id)
                unique_articles.append(article)

            articles_to_detail = unique_articles[: self.detail_pages_per_run]
            logger.info("抓取详情页: %d 篇", len(articles_to_detail))

            for article in articles_to_detail:
                article_id = article["article_id"]
                try:
                    detail = await self._crawl_article_detail(crawler, article_id)
                except Exception as exc:
                    logger.warning("详情页抓取失败 %s: %s", article_id, exc)
                    continue

                if not detail:
                    continue

                article.update(detail)
                article["content_text"] = detail.get("content_text", "")
                article["stock_list"] = detail.get("stock_list", article.get("stock_list", []))

                if self._save_news(article):
                    saved_news += 1

                stocks = article.get("stock_list", [])
                if stocks:
                    reason = article.get("title", "")[:50]
                    saved_stocks += self._save_stocks_to_pool(stocks, reason)

        return {
            "status": "success",
            "items_crawled": saved_news,
            "stocks_saved": saved_stocks,
            "articles_processed": len(articles_to_detail),
            "strategy": "crawl4ai_cdp",
        }

    def run(self) -> Dict[str, Any]:
        return asyncio.run(self._async_run())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    crawler = JiuYanCrawl4AICrawler()
    print(json.dumps(crawler.run(), ensure_ascii=False, indent=2))
