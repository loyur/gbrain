#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""crawl4ai 通用爬虫模块。

用途:
- 替代历史 scrapling_crawler 的浏览器抓取能力
- 通过 crawl4ai 抓取列表页 HTML，再提取财经新闻链接/标题
- 保持与旧调度逻辑接近的 run()/save_to_db() 形态
"""

from __future__ import annotations

import asyncio
import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urljoin

import psycopg
from bs4 import BeautifulSoup

_CRAWL4AI_IMPORT_ERROR: Exception | None = None
try:
    from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
except Exception as exc:  # crawl4ai 部分版本在 Python<3.10 会因依赖类型注解导入失败
    AsyncWebCrawler = BrowserConfig = CacheMode = CrawlerRunConfig = None  # type: ignore[assignment]
    _CRAWL4AI_IMPORT_ERROR = exc

# 添加工作区根目录到路径
WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.stock_identity import build_stock_json_from_codes
from skills.SupremeFormless.core.stock_matcher import parse_stock_codes
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item
from skills.SupremeFormless.data.crawlers.postgres_text import remove_nul_bytes, sanitize_postgres_text



@dataclass(frozen=True)
class SourceSpec:
    name: str
    source_label: str
    urls: List[str]
    link_patterns: List[str]
    min_title_len: int = 6


SOURCE_SPECS: Dict[str, SourceSpec] = {
    "eastmoney": SourceSpec(
        name="eastmoney",
        source_label="东方财富",
        urls=[
            "https://finance.eastmoney.com/a/cdfsd_1.html",
            "https://finance.eastmoney.com/a/czqyw.html",
            "https://stock.eastmoney.com/",
        ],
        link_patterns=[
            r"https?://finance\.eastmoney\.com/a/(?!c[a-z]+(?:_\d+)?\.html)[^/?#]+\.html",
            r"https?://finance\.eastmoney\.com/news,",
        ],
    ),
    "xueqiu": SourceSpec(
        name="xueqiu",
        source_label="雪球",
        urls=[
            "https://xueqiu.com/today",
            "https://xueqiu.com/hq",
        ],
        link_patterns=[
            r"https?://xueqiu\.com/S/[^/]+/\d+",
        ],
    ),
    "ths": SourceSpec(
        name="ths",
        source_label="同花顺",
        urls=[
            "https://www.10jqka.com.cn/",
        ],
        link_patterns=[
            r"https?://news\.10jqka\.com\.cn/\d+/c\d+\.shtml",
        ],
    ),
}


class Crawl4AICrawler:
    """基于 crawl4ai 的轻量浏览器爬虫。"""

    def __init__(self):
        if _CRAWL4AI_IMPORT_ERROR is not None:
            raise RuntimeError(f"crawl4ai 组件不可用: {_CRAWL4AI_IMPORT_ERROR}") from _CRAWL4AI_IMPORT_ERROR
        self.browser_config = BrowserConfig(
            headless=True,
            verbose=False,
            memory_saving_mode=True,
            max_pages_before_recycle=80,
            light_mode=True,
            text_mode=False,
            extra_args=[
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-background-networking",
                "--no-sandbox",
                "--single-process",
                "--js-flags=--max-old-space-size=128",
            ],
        )
        self.run_config = CrawlerRunConfig(
            cache_mode=CacheMode.ENABLED,
            word_count_threshold=1,
            page_timeout=30000,
            wait_until="domcontentloaded",
            delay_before_return_html=0.1,
            exclude_all_images=True,
            verbose=False,
        )
        self._crawler: Optional[AsyncWebCrawler] = None

    async def _fetch_result(self, url: str) -> Dict[str, Any]:
        if self._crawler is None:
            raise RuntimeError("crawl4ai browser session 未初始化")

        result = await self._crawler.arun(url=url, config=self.run_config)
        markdown = result.markdown
        if not isinstance(markdown, str):
            markdown = getattr(markdown, "raw_markdown", str(markdown or ""))

        return {
            "url": url,
            "success": bool(getattr(result, "success", False)),
            "status": getattr(result, "status_code", None),
            "html": (getattr(result, "html", "") or ""),
            "cleaned_html": (getattr(result, "cleaned_html", "") or ""),
            "markdown": markdown or "",
            "error": (getattr(result, "error_message", "") or "").strip(),
        }

    def fetch_page(self, url: str, selectors: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        return asyncio.run(self._fetch_page_sync(url, selectors=selectors))

    async def _fetch_page_sync(self, url: str, selectors: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        async with AsyncWebCrawler(config=self.browser_config) as crawler:
            self._crawler = crawler
            try:
                data = await self._fetch_result(url)
            finally:
                self._crawler = None

        soup = BeautifulSoup(data.get("html") or "", "html.parser")
        if selectors:
            for key, selector in selectors.items():
                elem = soup.select_one(selector)
                data[key] = self._extract_node_text(elem) if elem else None
        else:
            data["title"] = self._normalize_text(soup.title.get_text(" ", strip=True) if soup.title else "")
            data["text"] = self._extract_text(soup)
        return data

    def _extract_text(self, soup: BeautifulSoup) -> str:
        selectors = [
            "article",
            "main",
            ".article-content",
            ".content",
            ".main",
            ".newsContent",
            ".news_content",
            "body",
        ]
        for selector in selectors:
            node = soup.select_one(selector)
            if not node:
                continue
            text = self._normalize_text(node.get_text(" ", strip=True))
            if len(text) >= 80:
                return text[:5000]
        return ""

    def _extract_node_text(self, node: Any) -> str:
        if node is None:
            return ""
        return self._normalize_text(node.get_text(" ", strip=True))

    def _normalize_text(self, text: str) -> str:
        return re.sub(r"\s+", " ", (text or "")).strip()

    # -----------------------------------------------------------------------
    # Detail-page content extraction (2a)
    # -----------------------------------------------------------------------
    async def _fetch_article_content(self, url: str) -> str:
        """Fetch a single article page and return the cleaned body text."""
        if self._crawler is None:
            return ""
        try:
            data = await self._fetch_result(url)
        except Exception:
            return ""
        html = data.get("html") or ""
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")
        # Try common article body selectors first
        article_selectors = [
            "article",
            ".article-content",
            ".content",
            ".main",
            ".newsContent",
            ".news_content",
            ".article-body",
            ".articleBody",
            "#ContentBody",
            ".detail-body",
            ".article_body",
            ".text",
        ]
        for selector in article_selectors:
            node = soup.select_one(selector)
            if not node:
                continue
            text = self._normalize_text(node.get_text("\n", strip=True))
            if len(text) >= 80:
                return text[:5000]
        # Fallback: use markdown if available
        md = data.get("markdown", "")
        if isinstance(md, str) and len(md) >= 80:
            return md[:5000]
        # Last resort: body text
        body = soup.select_one("body")
        if body:
            text = self._normalize_text(body.get_text("\n", strip=True))
            if len(text) >= 80:
                return text[:5000]
        return ""

    def _build_msg_id(self, news: Dict[str, Any]) -> str:
        raw = "|".join(
            [
                "crawl4ai",
                news.get("source", ""),
                news.get("url", ""),
                news.get("title", "")[:120],
            ]
        )
        return "c4a:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _extract_links(
        self,
        html: str,
        base_url: str,
        link_patterns: Iterable[str],
        min_title_len: int,
        limit: int,
        source_label: str,
    ) -> List[Dict[str, Any]]:
        soup = BeautifulSoup(html or "", "html.parser")
        patterns = [re.compile(p) for p in link_patterns]

        items: List[Dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        for anchor in soup.select("a[href]"):
            href = (anchor.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript:", "mailto:")):
                continue

            url = urljoin(base_url, href)
            title = self._normalize_text(anchor.get_text(" ", strip=True) or anchor.get("title") or "")
            if len(title) < min_title_len:
                continue
            if not any(pattern.search(url) for pattern in patterns):
                continue

            key = (title, url)
            if key in seen:
                continue
            seen.add(key)

            items.append(
                {
                    "source": source_label,
                    "title": title[:200],
                    "content": "",
                    "url": url,
                    "pub_date": datetime.now(),
                }
            )
            if len(items) >= limit:
                break

        return items

    async def _crawl_source_async(self, spec: SourceSpec, limit: int = 20, fetch_detail: bool = True) -> List[Dict[str, Any]]:
        all_news: List[Dict[str, Any]] = []
        seen_urls: set[str] = set()

        for url in spec.urls:
            data = await self._fetch_result(url)
            html = data.get("html") or ""
            if not html:
                continue

            items = self._extract_links(
                html=html,
                base_url=url,
                link_patterns=spec.link_patterns,
                min_title_len=spec.min_title_len,
                limit=limit,
                source_label="东方财富-东方视点" if "/cdfsd_" in url else spec.source_label,
            )

            for item in items:
                if item["url"] in seen_urls:
                    continue
                seen_urls.add(item["url"])
                all_news.append(item)
                if len(all_news) >= limit:
                    break
            if len(all_news) >= limit:
                break

        # Fetch detail-page content for each item (2a)
        if fetch_detail and all_news:
            detail_limit = min(len(all_news), 20)  # cap to avoid runaway
            for idx, item in enumerate(all_news[:detail_limit]):
                try:
                    detail_content = await self._fetch_article_content(item["url"])
                    if detail_content:
                        item["content"] = detail_content
                    else:
                        # Preserve existing content (e.g. list-page summary) and mark empty
                        if item.get("content"):
                            pass  # keep existing summary
                        else:
                            item["_content_empty"] = True
                except Exception:
                    if not item.get("content"):
                        item["_content_empty"] = True
                if idx % 5 == 4:
                    print(f"  已抓取 {idx+1}/{detail_limit} 条详情页...")

        return all_news

    def enrich_news(self, news: Dict[str, Any]) -> Dict[str, Any]:
        title = news.get("title", "")
        content = news.get("content", "")
        stock_codes = parse_stock_codes(title + " " + content[:500])

        sentiment = "neutral"
        positive_words = ["涨", "利好", "突破", "增持", "看涨", "上涨", "创新高", "涨停"]
        negative_words = ["跌", "利空", "减持", "看跌", "下跌", "跌停", "风险", "警示"]

        text = title + content
        pos_count = sum(1 for word in positive_words if word in text)
        neg_count = sum(1 for word in negative_words if word in text)
        if pos_count > neg_count:
            sentiment = "positive"
        elif neg_count > pos_count:
            sentiment = "negative"

        stocks = build_stock_json_from_codes(stock_codes)
        news["stocks"] = stocks
        news["stock_codes"] = [stock["ts_code"] for stock in stocks]
        news["stock_names"] = [stock["name"] for stock in stocks]
        news["sentiment"] = sentiment
        news["msg_id"] = self._build_msg_id(news)
        return news

    def save_to_db(self, news_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Save news items to DB with conservative upsert strategy.

        Returns a dict with keys: inserted, updated, existing, content_empty, total.
        """
        if not news_list:
            return {"inserted": 0, "updated": 0, "existing": 0, "content_empty": 0, "total": 0}

        inserted = 0
        updated = 0
        existing = 0
        content_empty = 0
        errors = 0

        try:
            with psycopg.connect(get_db_url()) as conn:
                with conn.cursor() as cur:
                    for news in news_list:
                        try:
                            news = sanitize_postgres_text(news)
                            msg_id = news.get("msg_id") or self._build_msg_id(news)
                            item = NewsItem(
                                msg_id=msg_id,
                                title=remove_nul_bytes(news.get("title", "")),
                                content=remove_nul_bytes(news.get("content", "")),
                                pub_date=news.get("pub_date"),
                                source=remove_nul_bytes(news.get("source", "")),
                                category=remove_nul_bytes(news.get("source", "")),
                                url=remove_nul_bytes(news.get("url", "")),
                                stock_codes=sanitize_postgres_text(news.get("stock_codes", [])),
                                extra={
                                    "stocks": news.get("stocks", []),
                                    "stock_names": news.get("stock_names", []),
                                    "sentiment": remove_nul_bytes(news.get("sentiment", "neutral")),
                                },
                            )
                            preprocess_news_item(item, source_name="crawl4ai")
                            item.stock_codes = sanitize_postgres_text(item.stock_codes or [])
                            item.extra = sanitize_postgres_text(item.extra or {})
                            if item.stock_codes and item.stock_codes != news.get("stock_codes", []):
                                stocks = build_stock_json_from_codes(item.stock_codes)
                                news["stocks"] = stocks
                                news["stock_codes"] = [stock["ts_code"] for stock in stocks]
                                news["stock_names"] = [stock["name"] for stock in stocks]
                                item.extra["stocks"] = news["stocks"]
                                item.extra["stock_names"] = news["stock_names"]
                            news = sanitize_postgres_text(news)
                            item.extra = sanitize_postgres_text(item.extra or {})

                            new_content = remove_nul_bytes(news.get("content", ""))
                            has_new_content = bool(new_content.strip())

                            if not has_new_content:
                                content_empty += 1

                            # Conservative upsert (2b):
                            # - If new content is non-empty: update only when existing content is empty/shorter
                            # - If new content is empty: DO NOTHING (preserve existing content)
                            if has_new_content:
                                # Use RETURNING ctid IS NOT NULL AND xmax = 0 to detect insert vs update
                                # ctid IS NOT NULL AND xmax = 0 means new row (insert), otherwise update
                                cur.execute(
                                    """
                                    INSERT INTO news_data
                                    (msg_id, source, title, content, url, pub_date, stocks, stock_codes, stock_names, sentiment, created_at, extended_fields)
                                    VALUES (%s, %s, %s::text, %s::text, %s, %s, %s::jsonb, %s::text[], %s::text[], %s, %s, %s)
                                    ON CONFLICT (msg_id) DO UPDATE SET
                                        content = CASE
                                            WHEN news_data.content IS NULL OR TRIM(news_data.content) = '' THEN EXCLUDED.content
                                            WHEN LENGTH(COALESCE(news_data.content, '')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.content
                                            ELSE news_data.content
                                        END,
                                        extended_fields = CASE
                                            WHEN news_data.content IS NULL OR TRIM(news_data.content) = '' THEN EXCLUDED.extended_fields
                                            WHEN LENGTH(COALESCE(news_data.content, '')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.extended_fields
                                            ELSE news_data.extended_fields
                                        END,
                                        stock_codes = CASE
                                            WHEN news_data.content IS NULL OR TRIM(news_data.content) = '' THEN EXCLUDED.stock_codes
                                            WHEN LENGTH(COALESCE(news_data.content, '')) < LENGTH(EXCLUDED.content) THEN EXCLUDED.stock_codes
                                            ELSE news_data.stock_codes
                                        END,
                                        updated_at = CASE
                                            WHEN news_data.content IS NULL OR TRIM(news_data.content) = '' THEN NOW()
                                            WHEN LENGTH(COALESCE(news_data.content, '')) < LENGTH(EXCLUDED.content) THEN NOW()
                                            ELSE news_data.updated_at
                                        END
                                    RETURNING (xmax = 0)::int AS is_insert
                                    """,
                                    (
                                        msg_id,
                                        remove_nul_bytes(news.get("source", "")),
                                        remove_nul_bytes(news.get("title", "")),
                                        new_content,
                                        remove_nul_bytes(news.get("url", "")),
                                        news.get("pub_date", datetime.now()),
                                        json.dumps(news.get("stocks", []), ensure_ascii=False),
                                        sanitize_postgres_text(news.get("stock_codes", [])),
                                        sanitize_postgres_text(news.get("stock_names", [])),
                                        remove_nul_bytes(news.get("sentiment", "neutral")),
                                        datetime.now(),
                                        psycopg.types.json.Jsonb(item.extra),
                                    ),
                                )
                                row = cur.fetchone()
                                is_insert = bool(row[0]) if row else False
                            else:
                                # No new content — insert only if msg_id doesn't exist yet
                                cur.execute(
                                    """
                                    INSERT INTO news_data
                                    (msg_id, source, title, content, url, pub_date, stocks, stock_codes, stock_names, sentiment, created_at, extended_fields)
                                    VALUES (%s, %s, %s::text, %s::text, %s, %s, %s::jsonb, %s::text[], %s::text[], %s, %s, %s)
                                    ON CONFLICT (msg_id) DO NOTHING
                                    RETURNING (xmax = 0)::int AS is_insert
                                    """,
                                    (
                                        msg_id,
                                        remove_nul_bytes(news.get("source", "")),
                                        remove_nul_bytes(news.get("title", "")),
                                        new_content,
                                        remove_nul_bytes(news.get("url", "")),
                                        news.get("pub_date", datetime.now()),
                                        json.dumps(news.get("stocks", []), ensure_ascii=False),
                                        sanitize_postgres_text(news.get("stock_codes", [])),
                                        sanitize_postgres_text(news.get("stock_names", [])),
                                        remove_nul_bytes(news.get("sentiment", "neutral")),
                                        datetime.now(),
                                        psycopg.types.json.Jsonb(item.extra),
                                    ),
                                )

                            if cur.rowcount == 1:
                                if has_new_content:
                                    if is_insert:
                                        inserted += 1
                                    else:
                                        updated += 1
                                else:
                                    inserted += 1
                            else:
                                existing += 1
                        except Exception as exc:
                            errors += 1
                            print(f"保存新闻失败: {exc}")
        except Exception as exc:
            print(f"数据库连接失败: {exc}")

        return {
            "inserted": inserted,
            "updated": updated,
            "existing": existing,
            "content_empty": content_empty,
            "errors": errors,
            "total": len(news_list),
        }

    async def _run_async(self, sources: Optional[List[str]] = None, limit_per_source: int = 20) -> Dict[str, Any]:
        sources = sources or ["eastmoney", "xueqiu", "ths"]
        all_news: List[Dict[str, Any]] = []
        source_stats: Dict[str, Dict[str, Any]] = {}

        async with AsyncWebCrawler(config=self.browser_config) as crawler:
            self._crawler = crawler
            try:
                for source in sources:
                    print(f"正在抓取 {source}...")
                    spec = SOURCE_SPECS.get(source)
                    if not spec:
                        source_stats[source] = {"fetched": 0, "saved": 0, "error": f"未知来源: {source}"}
                        continue

                    try:
                        news = await self._crawl_source_async(spec, limit=limit_per_source)
                        for item in news:
                            self.enrich_news(item)
                        all_news.extend(news)
                        source_stats[source] = {"fetched": len(news), "saved": 0}
                        print(f"  获取 {len(news)} 条新闻")
                    except Exception as exc:
                        source_stats[source] = {"fetched": 0, "saved": 0, "error": str(exc)}
                        print(f"  爬取失败: {exc}")
            finally:
                self._crawler = None

        save_result = self.save_to_db(all_news)
        total_saved = save_result["inserted"] + save_result["updated"]

        remaining_saved = total_saved
        for source in sources:
            stat = source_stats.get(source, {})
            fetched = int(stat.get("fetched", 0) or 0)
            source_saved = min(fetched, remaining_saved)
            stat["saved"] = source_saved
            remaining_saved = max(0, remaining_saved - source_saved)

        return {
            "total": len(all_news),
            "saved": total_saved,
            "inserted": save_result["inserted"],
            "updated": save_result["updated"],
            "existing": save_result["existing"],
            "content_empty": save_result["content_empty"],
            "errors": save_result.get("errors", 0),
            "news": all_news[:5],
            "source_stats": source_stats,
        }

    def run(self, sources: Optional[List[str]] = None, limit_per_source: int = 20) -> Dict[str, Any]:
        return asyncio.run(self._run_async(sources=sources, limit_per_source=limit_per_source))


def test() -> None:
    crawler = Crawl4AICrawler()
    print("=== 测试 crawl4ai 爬虫 ===\n")

    print("1. 测试页面获取...")
    result = crawler.fetch_page("https://httpbin.org/html")
    print(f"   状态: {result.get('status')}")
    print(f"   标题: {result.get('title', 'N/A')[:80]}")

    print("\n2. 测试东方财富...")
    run_result = crawler.run(["eastmoney"], limit_per_source=5)
    print(f"   总计: {run_result['total']}, 保存: {run_result['saved']}")
    for item in run_result.get("news", [])[:2]:
        print(f"   - {item['title'][:60]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run crawl4ai news crawler")
    parser.add_argument(
        "--sources",
        default="eastmoney,xueqiu,ths",
        help="Comma-separated source names, e.g. eastmoney or eastmoney,xueqiu,ths",
    )
    parser.add_argument("--limit-per-source", type=int, default=20)
    parser.add_argument("--test", action="store_true", help="Run smoke test")
    args = parser.parse_args()

    if args.test:
        test()
        return

    sources = [source.strip() for source in args.sources.split(",") if source.strip()]
    crawler = Crawl4AICrawler()
    result = crawler.run(sources=sources, limit_per_source=args.limit_per_source)
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    if result.get("inserted") or result.get("updated") or result.get("existing"):
        print(f"\n=== 保存统计 === inserted={result.get('inserted', 0)}  updated={result.get('updated', 0)}  existing={result.get('existing', 0)}  content_empty={result.get('content_empty', 0)}  errors={result.get('errors', 0)}")


if __name__ == "__main__":
    main()
