#!/usr/bin/env python3
"""Run a no-write live crawler canary for the 8B crawler preprocess backend."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

os.environ.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "mlx")
os.environ.setdefault(
    "SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH",
    "",
)
os.environ.setdefault("SF_CRAWLER_PREPROCESS_MLX_FALLBACK", "0")

import httpx  # noqa: E402

from scripts.model_distillation.eval_8b_production_preprocess_gate import validate_normalized_payload  # noqa: E402
from skills.SupremeFormless.core.framework.models import NewsItem  # noqa: E402
from skills.SupremeFormless.data.crawlers.eastmoney_report_crawler import (  # noqa: E402
    _HEADERS,
    _TIMEOUT,
    EastMoneyReportCrawler,
    random_request_jitter,
)
from skills.SupremeFormless.data.crawlers.llm_preprocess import (  # noqa: E402
    _compact_text,
    _extract_explicit_a_share_codes,
    preprocess_news_item,
)


async def load_eastmoney_report_items(
    *,
    limit: int,
    days: int,
    category: str,
    skip_detail: bool,
) -> list[NewsItem]:
    crawler = EastMoneyReportCrawler(days=days, category=category, max_pages=1, page_size=max(limit, 5))
    async with httpx.AsyncClient(
        headers=random_request_jitter(_HEADERS),
        timeout=_TIMEOUT,
        follow_redirects=True,
    ) as client:
        raw_rows = await crawler.fetch_page(1, client=client)
        items: list[NewsItem] = []
        for raw in raw_rows[:limit]:
            if skip_detail:
                item = await _raw_to_summary_item(crawler, raw)
            else:
                item = await crawler.to_news_item(raw, client=client)
            if item:
                items.append(item)
        return items


async def _raw_to_summary_item(crawler: EastMoneyReportCrawler, raw: dict[str, Any]) -> NewsItem | None:
    title = str(raw.get("title") or "").strip()
    if not title:
        return None
    stock_name = str(raw.get("stockName") or "").strip()
    stock_code = str(raw.get("stockCode") or "").strip()
    rating = str(raw.get("emRatingName") or raw.get("sRatingName") or "").strip()
    industry = str(raw.get("industryName") or raw.get("indvInduName") or "").strip()
    parts = [title]
    if stock_name and stock_code:
        parts.append(f"标的：{stock_name}({stock_code})")
    if rating:
        parts.append(f"评级：{rating}")
    if industry:
        parts.append(f"行业：{industry}")
    content = "；".join(parts)
    stocks = crawler._stock_info_from_raw(raw)
    return NewsItem(
        msg_id=crawler._msg_id_from_raw(raw),
        title=title,
        content=crawler.normalize_text(content),
        pub_date=crawler._parse_pub_date(raw.get("publishDate")),
        source="东方财富研报",
        category=category_label(crawler),
        author=str(raw.get("orgSName") or raw.get("orgName") or "东方财富").strip(),
        url=crawler._detail_url(raw),
        stock_codes=[stock.ts_code for stock in stocks],
        title_hash=crawler.compute_hash(title),
        extra={
            "source_key": crawler.source_name,
            "group_name": "东方财富研报中心",
            "stock_names": [stock.name for stock in stocks],
            "org_name": raw.get("orgName"),
            "org_short_name": raw.get("orgSName"),
            "rating": rating,
            "industry_name": industry,
            "info_code": raw.get("infoCode"),
            "live_canary_skip_detail": True,
        },
    )


def category_label(crawler: EastMoneyReportCrawler) -> str:
    return crawler.category if crawler.category != "全部" else "东方财富研报"


def run_item(item: NewsItem) -> dict[str, Any]:
    started = time.monotonic()
    processed = preprocess_news_item(item, source_name=item.source)
    elapsed = time.monotonic() - started
    payload = processed.extra.get("llm_preprocess") if processed.extra else None
    failures: list[str] = []
    effective_text = _compact_text(item.content or item.title)
    explicit_codes = _extract_explicit_a_share_codes(f"{item.title}\n{effective_text}")[:8]
    if not isinstance(payload, dict):
        failures.append("missing llm_preprocess payload")
    else:
        failures.extend(validate_normalized_payload(payload))
        missing_codes = [code for code in explicit_codes if code not in payload.get("stock_codes", [])]
        if missing_codes:
            failures.append(f"missing explicit source stock_codes: {','.join(missing_codes)}")
    return {
        "msg_id": item.msg_id,
        "source": item.source,
        "title": item.title,
        "elapsed_sec": round(elapsed, 3),
        "explicit_source_codes": explicit_codes,
        "passed": not failures,
        "failures": failures,
        "payload": payload,
        "original_stock_codes": item.stock_codes,
    }


async def run(args: argparse.Namespace) -> dict[str, Any]:
    items = await load_eastmoney_report_items(
        limit=args.limit,
        days=args.days,
        category=args.category,
        skip_detail=args.skip_detail,
    )
    rows = [run_item(item) for item in items]
    return {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source": "eastmoney_report",
        "backend": os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", ""),
        "adapter": os.environ.get("SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH", ""),
        "fallback": os.environ.get("SF_CRAWLER_PREPROCESS_MLX_FALLBACK", ""),
        "limit": args.limit,
        "days": args.days,
        "category": args.category,
        "skip_detail": args.skip_detail,
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "failed": sum(1 for row in rows if not row["passed"]),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run no-write live crawler canary for 8B preprocess")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--category", default="全部")
    parser.add_argument("--skip-detail", action="store_true", help="Use live list metadata only; do not download PDFs.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/model_tuning/20260516_8b_v11_live_crawler_canary.json"),
    )
    args = parser.parse_args()

    result = asyncio.run(run(args))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 and result["total"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
