#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""东方财富研报中心爬虫。

v2: 异步化 (httpx.AsyncClient)
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import socket
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

import httpx
import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.framework.base_crawler import BaseCrawler, CST
from skills.SupremeFormless.core.framework.models import CrawlerResult, NewsItem
from skills.SupremeFormless.data.crawlers.anti_crawl import (
    RateLimiter,
    async_random_delay,
    random_request_jitter,
    retry_async_call,
)
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_items
from skills.SupremeFormless.data.crawlers.postgres_text import remove_nul_bytes, sanitize_postgres_text
from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import CACHE_DIR

logger = logging.getLogger(__name__)
socket.setdefaulttimeout(15)

API_URL = "https://reportapi.eastmoney.com/report/list"
DETAIL_URL_TEMPLATE = "https://data.eastmoney.com/report/zw_stock.jshtml?encodeUrl={encode_url}"

_HEADERS = {
    "Referer": "https://data.eastmoney.com/report/",
    "Accept": "application/json,text/plain,*/*",
}

_TIMEOUT = httpx.Timeout(30.0, connect=10.0, read=20.0)

CATEGORY_ALIASES = {
    "全部": None,
    "公司调研": "002004002",
    "个股研报": "002004002",
    "公司研究": "002004002",
    "行业分析": "002004001",
    "行业研报": "002004001",
    "投资策略": "002004003",
    "策略研究": "002004003",
    "宏观研究": "002004004",
    "宏观经济": "002004004",
}

_STOCK_CODE_RE = re.compile(r"\b([036]\d{5}|8\d{5}|9\d{5})\b")


@dataclass(slots=True)
class StockInfo:
    ts_code: str
    symbol: str
    name: str


class EastMoneyReportCrawler(BaseCrawler):
    """抓取东方财富研报中心数据并写入 news_data / pool_candidate。"""

    def __init__(
        self,
        days: int = 3,
        category: str = "全部",
        max_pages: int = 3,
        page_size: int = 50,
        use_crawl4ai_fallback: bool = False,
        **kwargs,
    ):
        super().__init__(source_name="eastmoney_report", **kwargs)
        self.days = max(1, days)
        self.category = category or "全部"
        self.max_pages = max(1, max_pages)
        self.page_size = max(1, min(page_size, 100))
        self._use_crawl4ai_fallback = use_crawl4ai_fallback
        self._stock_cache: dict[str, StockInfo] = {}
        self._rate_limiter = RateLimiter(max_calls=24, period_seconds=60.0)

    def _date_range(self) -> tuple[str, str]:
        end = datetime.now(CST).date()
        begin = end - timedelta(days=self.days - 1)
        return begin.isoformat(), end.isoformat()

    def _category_code(self) -> Optional[str]:
        if self.category in CATEGORY_ALIASES:
            return CATEGORY_ALIASES[self.category]
        if re.fullmatch(r"\d{6,}", self.category):
            return self.category
        return None

    async def fetch_page(
        self, page_no: int = 1, client: Optional[httpx.AsyncClient] = None,
        max_retries: int = 3,
    ) -> list[dict[str, Any]]:
        """获取一页数据，带共享指数退避重试机制。"""
        begin_time, end_time = self._date_range()
        params: dict[str, Any] = {
            "pageNo": page_no,
            "pageSize": self.page_size,
            "beginTime": begin_time,
            "endTime": end_time,
            "industryCode": "*",
            "qType": 0,
        }
        if code := self._category_code():
            params["reportType"] = code
            params["columns"] = code

        async def _do_fetch(c: httpx.AsyncClient) -> list[dict[str, Any]]:
            await self._rate_limiter.async_wait()
            await async_random_delay(1.0, 2.5)
            resp = await c.get(API_URL, params=params, headers=random_request_jitter(_HEADERS), timeout=_TIMEOUT)
            resp.raise_for_status()
            payload = resp.json()
            data = payload.get("data") or []
            if not isinstance(data, list):
                return []
            rows = [row for row in data if isinstance(row, dict)]
            if code := self._category_code():
                rows = [row for row in rows if str(row.get("column") or "").startswith(code)]
            return rows

        if client:
            return await retry_async_call(
                lambda: _do_fetch(client),
                max_retries=max_retries,
                base_delay=2.0,
                max_delay=8.0,
                label=f"eastmoney_report fetch_page page={page_no}",
            )
        async with httpx.AsyncClient(headers=random_request_jitter(_HEADERS), timeout=_TIMEOUT, follow_redirects=True) as c:
            return await retry_async_call(
                lambda: _do_fetch(c),
                max_retries=max_retries,
                base_delay=2.0,
                max_delay=8.0,
                label=f"eastmoney_report fetch_page page={page_no}",
            )

    @staticmethod
    def _parse_pub_date(value: Any) -> datetime:
        text = str(value or "").strip()
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt).replace(tzinfo=CST)
            except ValueError:
                continue
        return datetime.now(CST)

    @staticmethod
    def _clean_author(raw: Any, researcher: Any) -> str:
        if researcher:
            return str(researcher).strip()
        if isinstance(raw, list):
            names = []
            for item in raw:
                text = str(item or "").strip()
                names.append(text.split(".", 1)[-1] if "." in text else text)
            return ",".join(name for name in names if name)
        return str(raw or "").strip()

    @staticmethod
    def _detail_url(raw: dict[str, Any]) -> str:
        detail_url = str(raw.get("detailUrl") or "").strip()
        if detail_url:
            return detail_url
        encode_url = str(raw.get("encodeUrl") or "").strip()
        if encode_url:
            return DETAIL_URL_TEMPLATE.format(encode_url=encode_url)
        info_code = str(raw.get("infoCode") or "").strip()
        if info_code:
            return f"https://data.eastmoney.com/report/info/{info_code}.html"
        return ""

    def _msg_id_from_raw(self, raw: dict[str, Any]) -> str:
        unique = str(raw.get("infoCode") or raw.get("encodeUrl") or self._detail_url(raw) or raw.get("title") or "").strip()
        return f"emr:{hashlib.sha256(unique.encode('utf-8')).hexdigest()[:32]}"

    @staticmethod
    def _pdf_url_candidates(raw: dict[str, Any]) -> list[str]:
        candidates: list[str] = []
        now_ms = int(time.time() * 1000)

        def add(url: str) -> None:
            url = (url or "").strip()
            if url and url not in candidates:
                candidates.append(url)

        for key in ("attachUrl", "attachURL", "pdfUrl", "pdfURL", "url"):
            value = str(raw.get(key) or "").strip()
            if ".pdf" in value.lower():
                if value.startswith("//"):
                    value = "https:" + value
                elif value.startswith("/"):
                    value = "https://pdf.dfcfw.com" + value
                add(value)

        info_code = str(raw.get("infoCode") or raw.get("INFOCODE") or "").strip()
        if info_code:
            prefixed = info_code if info_code.startswith("H3_") else f"H3_{info_code}"
            add(f"https://pdf.dfcfw.com/pdf/{prefixed}_1.pdf?{now_ms}.pdf")
            add(f"https://pdf.dfcfw.com/pdf/{prefixed}_1.pdf")
            add(f"https://pdf.dfcfw.com/pdf/{prefixed}.pdf?{now_ms}.pdf")
            add(f"https://pdf.dfcfw.com/pdf/{prefixed}.pdf")
        return candidates

    @staticmethod
    def _pdf_cache_name(raw: dict[str, Any]) -> str:
        """Generate PDF cache filename from raw dict.

        Priority: emr_{infoCode}.pdf > emr_{sha256(first_url)[:16]}.pdf
        """
        info_code = str(raw.get("infoCode") or raw.get("INFOCODE") or "").strip()
        if info_code:
            return f"emr_{info_code}.pdf"
        # Fallback: hash the first PDF candidate URL
        candidates = EastMoneyReportCrawler._pdf_url_candidates(raw)
        if candidates:
            h = hashlib.sha256(candidates[0].encode("utf-8")).hexdigest()[:16]
            return f"emr_{h}.pdf"
        title = str(raw.get("title") or "").strip()[:60]
        h = hashlib.sha256(title.encode("utf-8")).hexdigest()[:16]
        return f"emr_{h}.pdf"

    async def _download_pdf_to_cache(
        self, raw: dict[str, Any], client: httpx.AsyncClient
    ) -> tuple[str, int, str, list[str]]:
        """Download PDF to unified CACHE_DIR if not already present.

        Returns (cache_path_str, http_status, hit_pdf_url, candidates_list).
        On success cache_path_str is the absolute path of the downloaded file.
        On failure cache_path_str is empty.
        """
        name = self._pdf_cache_name(raw)
        cache_path = CACHE_DIR / name
        if cache_path.exists():
            # Validate existing cache: must be a non-empty PDF
            try:
                size = cache_path.stat().st_size
                if size < 100:
                    logger.warning("eastmoney cached PDF too small (%d bytes), re-downloading", size)
                    cache_path.unlink()
                elif not cache_path.read_bytes()[:4].startswith(b"%PDF"):
                    logger.warning("eastmoney cached PDF has invalid header, re-downloading")
                    cache_path.unlink()
                else:
                    logger.debug("eastmoney PDF already cached and valid: %s", cache_path)
                    return (str(cache_path), 200, "", [])
            except Exception as exc:
                logger.warning("eastmoney cached PDF validation failed for %s: %s, re-downloading", cache_path, exc)
                cache_path.unlink(missing_ok=True)

        candidates = self._pdf_url_candidates(raw)
        if not candidates:
            return ("", 0, "", [])

        tmp_path = cache_path.with_suffix(".tmp")
        MAX_SIZE = 50 * 1024 * 1024  # 50 MB

        for url in candidates:
            try:
                await self._rate_limiter.async_wait()
                resp = await client.get(url, headers={
                    "Referer": "https://data.eastmoney.com/report/",
                    "Accept": "application/pdf,*/*",
                }, timeout=_TIMEOUT, follow_redirects=True)
                if resp.status_code != 200:
                    logger.debug("eastmoney PDF URL %s returned %d", url, resp.status_code)
                    continue
                data = resp.content
                if not data.startswith(b"%PDF"):
                    logger.debug("eastmoney PDF URL %s not a PDF (no %%PDF header)", url)
                    continue
                if len(data) > MAX_SIZE:
                    logger.debug("eastmoney PDF URL %s too large (%d bytes)", url, len(data))
                    continue
                tmp_path.write_bytes(data)
                tmp_path.rename(cache_path)
                logger.info("eastmoney PDF cached: %s via %s (%d bytes)", cache_path, url, len(data))
                return (str(cache_path), 200, url, candidates)
            except Exception as exc:
                logger.debug("eastmoney PDF download failed for %s: %s", url, exc)
                continue

        # All candidates failed
        tmp_path.unlink(missing_ok=True)
        logger.warning("eastmoney PDF download failed for all candidates for %s", raw.get("infoCode", ""))
        return ("", 0, "", candidates)

    async def _fetch_detail_content(
        self, raw: dict[str, Any], client: Optional[httpx.AsyncClient] = None
    ) -> tuple[str, dict[str, Any]]:
        """Download PDF to unified cache directory; extract deferred to enricher.

        Returns (summary_text, extra_dict) where extra_dict carries
        pdf_pending, pdf_cache_path, pdf_cache_name, pdf_cache_source,
        pdf_url, pdf_candidates, pdf_cache_status, fulltext_provider.
        """
        summary = str(raw.get("summary") or "").strip()

        # Build a synchronous wrapper around the async client for download
        try:
            cache_path_str, status, hit_url, candidates = await self._download_pdf_to_cache(raw, client)
        except Exception as exc:
            logger.warning("eastmoney PDF download exception for %s: %s", raw.get("infoCode", ""), exc)
            cache_path_str, status, hit_url, candidates = "", 0, "", []

        name = self._pdf_cache_name(raw)
        extra: dict[str, Any] = {"pdf_pending": True}

        if cache_path_str and status == 200:
            extra.update({
                "pdf_pending": True,
                "pdf_cache_path": cache_path_str,
                "pdf_cache_name": name,
                "pdf_cache_source": "eastmoney_report",
                "pdf_url": hit_url,
                "pdf_candidates": candidates[:4],
                "pdf_cache_status": "downloaded",
                "fulltext_provider": "pending",
            })
        elif cache_path_str and not hit_url:
            # File already existed
            extra.update({
                "pdf_pending": True,
                "pdf_cache_path": cache_path_str,
                "pdf_cache_name": name,
                "pdf_cache_source": "eastmoney_report",
                "pdf_url": "",
                "pdf_candidates": [],
                "pdf_cache_status": "existing",
                "fulltext_provider": "pending",
            })
        else:
            extra.update({
                "pdf_pending": True,
                "pdf_cache_path": "",
                "pdf_cache_name": name,
                "pdf_cache_source": "eastmoney_report",
                "pdf_url": "",
                "pdf_candidates": candidates[:4],
                "pdf_cache_status": "no_candidate" if not candidates else "failed",
            })

        return summary, extra

    def _stock_info_from_raw(self, raw: dict[str, Any]) -> list[StockInfo]:
        stock_code = str(raw.get("stockCode") or "").strip()
        stock_name = str(raw.get("stockName") or "").strip()
        if not stock_code or not _STOCK_CODE_RE.fullmatch(stock_code):
            return []
        return [self._resolve_stock(stock_code, stock_name)]

    def _resolve_stock(self, symbol: str, fallback_name: str = "") -> StockInfo:
        symbol = symbol.strip()
        cached = self._stock_cache.get(symbol)
        if cached:
            return cached

        try:
            with psycopg.connect(self.db_url, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT ts_code, symbol, name FROM stock_basic WHERE symbol = %s LIMIT 1",
                        (symbol,),
                    )
                    row = cur.fetchone()
                    if row:
                        info = StockInfo(
                            ts_code=str(row["ts_code"] or symbol).upper(),
                            symbol=str(row["symbol"] or symbol),
                            name=str(row["name"] or fallback_name or symbol),
                        )
                    else:
                        suffix = ".SH" if symbol.startswith(("6", "9")) else ".BJ" if symbol.startswith("8") else ".SZ"
                        info = StockInfo(f"{symbol}{suffix}", symbol, fallback_name or symbol)
        except Exception as exc:
            logger.warning("resolve stock failed for %s: %s", symbol, exc)
            suffix = ".SH" if symbol.startswith(("6", "9")) else ".BJ" if symbol.startswith("8") else ".SZ"
            info = StockInfo(f"{symbol}{suffix}", symbol, fallback_name or symbol)

        self._stock_cache[symbol] = info
        return info

    async def to_news_item(
        self, raw: dict[str, Any], client: Optional[httpx.AsyncClient] = None
    ) -> Optional[NewsItem]:
        title = str(raw.get("title") or "").strip()
        if not title:
            return None

        msg_id = self._msg_id_from_raw(raw)
        pub_date = self._parse_pub_date(raw.get("publishDate"))
        author = self._clean_author(raw.get("author"), raw.get("researcher"))
        stocks = self._stock_info_from_raw(raw)
        stock_codes = [stock.ts_code for stock in stocks]
        stock_names = [stock.name for stock in stocks]

        rating = str(raw.get("emRatingName") or raw.get("sRatingName") or "").strip()
        detail_content, detail_extra = await self._fetch_detail_content(raw, client=client)
        summary = str(raw.get("summary") or "").strip()
        if not summary:
            parts = [title]
            if raw.get("stockName"):
                parts.append(f"标的：{raw.get('stockName')}({raw.get('stockCode')})")
            if rating:
                parts.append(f"评级：{rating}")
            if raw.get("indvInduName") or raw.get("industryName"):
                parts.append(f"行业：{raw.get('indvInduName') or raw.get('industryName')}")
            summary = "；".join(parts)
        content = detail_content or summary
        if len(content) < 50:
            logger.warning(
                "eastmoney report short content (%d chars) for %s: %s",
                len(content), msg_id, title[:100],
            )

        return NewsItem(
            msg_id=msg_id,
            title=title,
            content=self.normalize_text(content),
            pub_date=pub_date,
            source="东方财富研报",
            category=self.category if self.category != "全部" else "东方财富研报",
            author=author or str(raw.get("orgSName") or raw.get("orgName") or "东方财富").strip(),
            url=self._detail_url(raw),
            stock_codes=stock_codes,
            title_hash=self.compute_hash(title),
            extra={
                "source_key": self.source_name,
                "group_name": "东方财富研报中心",
                "stocks": [asdict(stock) for stock in stocks],
                "stock_names": stock_names,
                "org_name": raw.get("orgName"),
                "org_short_name": raw.get("orgSName"),
                "rating": rating,
                "industry_name": raw.get("industryName") or raw.get("indvInduName"),
                "report_type": raw.get("reportType"),
                "column": raw.get("column"),
                "info_code": raw.get("infoCode"),
                "encode_url": raw.get("encodeUrl"),
                "raw": raw,
                **detail_extra,
            },
        )

    def _save_reports_batch(self, items: list[NewsItem]) -> int:
        if not items:
            return 0
        items = preprocess_news_items(items, source_name=self.source_name)
        count = 0
        for item in items:
            try:
                with psycopg.connect(self.db_url) as conn:
                    with conn.cursor() as cur:
                        extra = sanitize_postgres_text(item.extra or {})
                        stocks = sanitize_postgres_text(extra.get("stocks") or [])
                        stock_codes = sanitize_postgres_text(item.stock_codes or [])
                        stock_names = sanitize_postgres_text(extra.get("stock_names") or [])
                        group_name = (
                            remove_nul_bytes(extra.get("group_name"))
                            if extra.get("group_name") is not None
                            else None
                        )
                        author = remove_nul_bytes(item.author) if item.author is not None else None
                        title = remove_nul_bytes(item.title)
                        content = remove_nul_bytes(item.content)
                        source = remove_nul_bytes(item.source)
                        category = remove_nul_bytes(item.category)
                        url = remove_nul_bytes(item.url)
                        content_hash = self.compute_hash(content or title)
                        cur.execute(
                            """
                            INSERT INTO news_data (
                                msg_id, source, group_name, author, title, content,
                                pub_date, stocks, stock_codes, stock_names, category,
                                url, source_url, content_hash, title_hash, fetched_at,
                                extended_fields
                            ) VALUES (
                                %s, %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, %s,
                                %s, %s, %s, %s, NOW(), %s
                            )
                            ON CONFLICT (msg_id) DO NOTHING
                            """,
                            (
                                item.msg_id,
                                source,
                                group_name,
                                author,
                                title,
                                content,
                                item.pub_date.replace(tzinfo=None) if item.pub_date else None,
                                psycopg.types.json.Jsonb(stocks),
                                stock_codes,
                                stock_names,
                                category,
                                url,
                                url,
                                content_hash,
                                item.title_hash or self.compute_hash(title),
                                psycopg.types.json.Jsonb(extra),
                            ),
                        )
                        if cur.rowcount > 0:
                            count += 1
            except Exception as exc:
                logger.warning("insert report failed %s: %s", item.msg_id, exc)
        return count

    def _sync_candidate_pool(self, items: list[NewsItem]) -> int:
        inserted = 0
        try:
            with psycopg.connect(self.db_url) as conn:
                with conn.cursor() as cur:
                    for item in items:
                        for stock in item.extra.get("stocks") or []:
                            ts_code = str(stock.get("ts_code") or "").upper()
                            name = str(stock.get("name") or stock.get("symbol") or ts_code).strip()
                            if not ts_code or ts_code.endswith(".BJ"):
                                continue
                            try:
                                cur.execute(
                                    """
                                    INSERT INTO pool_candidate
                                    (ts_code, name, add_date, reason, source, active, created_at, updated_at)
                                    VALUES (%s, %s, CURRENT_DATE, %s, %s, TRUE, NOW(), NOW())
                                    ON CONFLICT (ts_code, active) DO NOTHING
                                    """,
                                    (ts_code, name, f"研报：{item.title[:120]}", item.source),
                                )
                                if cur.rowcount > 0:
                                    inserted += 1
                            except Exception as exc:
                                logger.warning("insert candidate failed %s: %s", ts_code, exc)
                    conn.commit()
        except Exception as exc:
            logger.error("sync candidate pool failed: %s", exc)
        return inserted

    async def _run_async(self) -> CrawlerResult:
        start = time.monotonic()
        logger.info("📡 Starting EastMoneyReportCrawler days=%s category=%s", self.days, self.category)

        async with httpx.AsyncClient(
            headers=random_request_jitter(_HEADERS),
            timeout=_TIMEOUT,
            follow_redirects=True,
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
        ) as client:
            try:
                all_items: list[NewsItem] = []
                for page in range(1, self.max_pages + 1):
                    raw_list = await self.fetch_page(page, client=client)
                    if not raw_list:
                        break

                    raw_by_msg_id: dict[str, dict[str, Any]] = {}
                    for raw in raw_list:
                        if str(raw.get("title") or "").strip():
                            raw_by_msg_id.setdefault(self._msg_id_from_raw(raw), raw)
                    msg_ids = list(raw_by_msg_id)
                    existing = self._msg_id_exists_batch(msg_ids)
                    fresh_raw = [raw for msg_id, raw in raw_by_msg_id.items() if msg_id not in existing]
                    logger.info(
                        "eastmoney_report page=%d raw=%d fresh=%d existing=%d",
                        page,
                        len(raw_by_msg_id),
                        len(fresh_raw),
                        len(existing),
                    )
                    if not fresh_raw:
                        break

                    # Convert only fresh raw rows to NewsItems; PDF fetch/extract happens here.
                    sem = asyncio.Semaphore(8)
                    async def _to_item(r: dict[str, Any]) -> Optional[NewsItem]:
                        async with sem:
                            return await self.to_news_item(r, client=client)

                    page_tasks = [_to_item(r) for r in fresh_raw]
                    page_results = await asyncio.gather(*page_tasks, return_exceptions=True)
                    page_items = [item for item in page_results if isinstance(item, NewsItem)]

                    all_items.extend(page_items)

                inserted = self._save_reports_batch(all_items)
                candidate_inserted = self._sync_candidate_pool(all_items)

                # PDF full-text extraction deferred to report_fulltext_enricher (post-crawl)
                pending_enrich_count = sum(
                    1 for item in all_items
                    if (item.extra or {}).get("pdf_pending")
                )
                if pending_enrich_count:
                    logger.info(
                        "ℹ️ eastmoney %d reports pending full-text enrichment (report_fulltext_enricher)",
                        pending_enrich_count,
                    )

                logger.info("✅ EastMoney reports completed: news=%d candidates=%d", inserted, candidate_inserted)
                return CrawlerResult(
                    status="success",
                    items_crawled=inserted,
                    items=all_items,
                    source_name=self.source_name,
                    duration_sec=time.monotonic() - start,
                )
            except Exception as exc:
                logger.exception("EastMoney report crawler failed")
                return CrawlerResult(
                    status="error",
                    error=str(exc),
                    source_name=self.source_name,
                    duration_sec=time.monotonic() - start,
                )

    def run(self) -> CrawlerResult:
        """同步入口（保持接口不变）。"""
        return asyncio.run(self._run_async())


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="东方财富研报中心爬虫")
    parser.add_argument("--days", type=int, default=3, help="抓取最近 N 天，默认 3")
    parser.add_argument("--category", default="全部", help="分类：公司调研/行业分析/投资策略/宏观研究/全部")
    parser.add_argument("--max-pages", type=int, default=3, help="最大页数，默认 3")
    parser.add_argument("--page-size", type=int, default=50, help="每页数量，默认 50")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    crawler = EastMoneyReportCrawler(
        days=args.days,
        category=args.category,
        max_pages=args.max_pages,
        page_size=args.page_size,
    )
    result = crawler.run()
    print(json.dumps({"status": result.status, "items_crawled": result.items_crawled, "error": result.error}, ensure_ascii=False))
    return 0 if result.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
