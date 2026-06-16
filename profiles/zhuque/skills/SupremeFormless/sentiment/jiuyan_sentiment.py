#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""韭研公社个股文章爬虫 + 情绪分析。

复用 data/crawlers/jiuyan_crawler.py 的列表/详情抓取能力，按文章 stock_list
过滤持仓股票池 + AI 实盘股票池，聚合每只股票相关文章后写入
sf.stock_social_sentiment（source='jiuyan'）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.data.crawlers.jiuyan_crawler import (
    JiuYanArticleNotFoundError,
    JiuYanCrawler,
    _normalize_stock_code,
)
from skills.SupremeFormless.sentiment.portfolio_stocks import (
    PortfolioStock,
    load_portfolio_stocks,
    load_stocks_from_codes,
)
from skills.SupremeFormless.sentiment.crawl_batch import (
    create_batch,
    ensure_batch_tables,
    finish_batch,
    insert_batch_item,
)
from skills.SupremeFormless.sentiment.xueqiu_sentiment import (
    BEARISH_WORDS,
    BULLISH_WORDS,
    CREATE_TABLE_SQL,
    STRONG_BEARISH_PREFIX,
    STRONG_BULLISH_PREFIX,
    SentimentResult,
)

ensure_project_paths()
logger = logging.getLogger(__name__)

DEFAULT_LIST_PAGES = ("/study_hot", "/study_publish", "/study_action")


@dataclass
class JiuyanArticle:
    article_id: str
    title: str
    content: str
    create_time: str
    url: str
    stock_list: list[dict[str, str]]
    forward_count: int = 0
    like_count: int = 0
    comment_count: int = 0

    @property
    def text(self) -> str:
        return re.sub(r"\s+", " ", f"{self.title} {self.content}".strip())


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _stock_aliases(stock: PortfolioStock) -> set[str]:
    code = stock.crawl_code.lower()
    short = code[2:]
    market = code[:2]
    return {
        code,
        code.upper(),
        short,
        f"{short}.{market.upper()}",
        f"{short}.{market}",
        stock.name,
    }


def _article_stock_codes(article: dict[str, Any]) -> set[str]:
    codes: set[str] = set()
    for item in article.get("stock_list") or []:
        if not isinstance(item, dict):
            continue
        raw = item.get("code") or item.get("ts_code") or item.get("symbol") or ""
        normalized = _normalize_stock_code(str(raw))
        if normalized:
            codes.add(normalized.lower())
    return codes


def _article_matches_stock(article: JiuyanArticle, stock: PortfolioStock) -> bool:
    codes = {(_normalize_stock_code(s.get("code", "")) or "").lower() for s in article.stock_list}
    codes.discard("")
    stock_code = (_normalize_stock_code(stock.crawl_code) or "").lower()
    # 验收重点：优先且明确依赖 stock_list 精确过滤。
    if stock_code and stock_code in codes:
        return True
    # 少数详情页 stock_list 缺失时不扩大范围；避免把泛主题文章误归因到持仓个股。
    return False


def _map_article(raw: dict[str, Any], base_url: str) -> JiuyanArticle:
    article_id = str(raw.get("article_id") or raw.get("id") or "")
    return JiuyanArticle(
        article_id=article_id,
        title=str(raw.get("title") or "").strip(),
        content=str(raw.get("content_text") or raw.get("content") or raw.get("subtitle") or "").strip(),
        create_time=str(raw.get("create_time") or raw.get("publish_time") or ""),
        url=f"{base_url}/a/{article_id}" if article_id else str(raw.get("url") or ""),
        stock_list=[s for s in (raw.get("stock_list") or []) if isinstance(s, dict)],
        forward_count=_to_int(raw.get("forward_count") or raw.get("forward")),
        like_count=_to_int(raw.get("like_count") or raw.get("like")),
        comment_count=_to_int(raw.get("comment_count") or raw.get("comment")),
    )


async def fetch_recent_articles(
    *,
    pages: tuple[str, ...] = DEFAULT_LIST_PAGES,
    detail_limit: int = 30,
    max_concurrency: int = 2,
) -> list[JiuyanArticle]:
    """批量抓取韭研列表与详情，返回去重后的文章。"""
    crawler = JiuYanCrawler(max_concurrency=max_concurrency)
    all_articles: list[dict[str, Any]] = []

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        limits=httpx.Limits(max_keepalive_connections=5, max_connections=20),
    ) as client:
        client.cookies.update(crawler._cookies)
        for page in pages:
            try:
                articles = await crawler.crawl_list_page(page, client=client)
                all_articles.extend(articles)
            except Exception as exc:
                logger.warning("韭研列表页抓取失败 page=%s: %s", page, exc)

        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for article in sorted(all_articles, key=lambda x: str(x.get("create_time") or ""), reverse=True):
            article_id = str(article.get("article_id") or "")
            if not article_id or article_id in seen:
                continue
            seen.add(article_id)
            unique.append(article)

        sem = asyncio.Semaphore(max(1, max_concurrency))

        async def _detail(article: dict[str, Any]) -> dict[str, Any]:
            article_id = str(article.get("article_id") or "")
            async with sem:
                try:
                    detail = await crawler.crawl_article_detail(article_id, client=client)
                except JiuYanArticleNotFoundError:
                    return article
                except Exception as exc:
                    logger.warning("韭研详情抓取失败 article_id=%s: %s", article_id, exc)
                    return article
                if detail:
                    merged = dict(article)
                    merged.update(detail)
                    if detail.get("stock_list"):
                        merged["stock_list"] = detail.get("stock_list")
                    if detail.get("content_text"):
                        merged["content_text"] = detail.get("content_text")
                    return merged
                return article

        detailed = await asyncio.gather(*[_detail(a) for a in unique[:detail_limit]])

    return [_map_article(a, crawler.base_url) for a in detailed]


def analyze_jiuyan_sentiment(
    stock: PortfolioStock,
    articles: list[JiuyanArticle],
) -> SentimentResult:
    """对单只股票的韭研文章做情绪统计。"""
    matched = [a for a in articles if _article_matches_stock(a, stock)]
    bullish_count = 0
    bearish_count = 0

    for article in matched:
        text = article.text
        b_score = sum(1 for w in BULLISH_WORDS if w in text)
        be_score = sum(1 for w in BEARISH_WORDS if w in text)
        # 互动量代表文章影响力，轻量放大但不改变符号判断。
        impact_bonus = min(2, (article.like_count + article.comment_count + article.forward_count) // 20)
        if b_score > be_score:
            bullish_count += 1 + impact_bonus
        elif be_score > b_score:
            bearish_count += 1 + impact_bonus

        for pw in STRONG_BULLISH_PREFIX:
            if pw in text:
                bullish_count += 1
        for pw in STRONG_BEARISH_PREFIX:
            if pw in text:
                bearish_count += 1

    total = max(len(matched), bullish_count + bearish_count)
    neutral_count = max(0, total - bullish_count - bearish_count)
    score = round(((bullish_count - bearish_count) / total) * 100, 1) if total else 0.0
    if score >= 30:
        label = "strongly_bullish"
    elif score >= 10:
        label = "bullish"
    elif score <= -30:
        label = "strongly_bearish"
    elif score <= -10:
        label = "bearish"
    else:
        label = "neutral"

    all_text = " ".join(a.text for a in matched)
    topic_words = [w for w in (BULLISH_WORDS | BEARISH_WORDS) if w in all_text and len(w) >= 2]
    topics = [item[0] for item in Counter(topic_words).most_common(10)]
    sample_comments = [
        f"{a.title}｜{a.content[:160]}".strip("｜")[:220]
        for a in matched[:5]
    ]

    return SentimentResult(
        ts_code=stock.ts_code,
        name=stock.name,
        trade_date=date.today().isoformat(),
        total=len(articles),
        relevant=len(matched),
        bullish=bullish_count,
        bearish=bearish_count,
        neutral=neutral_count,
        score=score,
        label=label,
        topics=topics,
        sample_comments=sample_comments,
    )


def ensure_table() -> None:
    with psycopg.connect(get_db_url()) as conn:
        conn.execute(CREATE_TABLE_SQL)
        ensure_batch_tables(conn)
        conn.commit()


def save_sentiment(result: SentimentResult, articles: list[JiuyanArticle]) -> None:
    raw_articles = [
        {
            "article_id": a.article_id,
            "title": a.title,
            "url": a.url,
            "create_time": a.create_time,
            "stock_list": a.stock_list,
            "like_count": a.like_count,
            "comment_count": a.comment_count,
            "forward_count": a.forward_count,
        }
        for a in articles
    ]
    with psycopg.connect(get_db_url()) as conn:
        conn.execute(
            """
            INSERT INTO sf.stock_social_sentiment
                (ts_code, trade_date, source, total_posts, relevant_posts,
                 bullish, bearish, neutral, sentiment_score, sentiment_label,
                 topics, sample_comments, raw_feeds, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (ts_code, trade_date, source)
            DO UPDATE SET
                total_posts = EXCLUDED.total_posts,
                relevant_posts = EXCLUDED.relevant_posts,
                bullish = EXCLUDED.bullish,
                bearish = EXCLUDED.bearish,
                neutral = EXCLUDED.neutral,
                sentiment_score = EXCLUDED.sentiment_score,
                sentiment_label = EXCLUDED.sentiment_label,
                topics = EXCLUDED.topics,
                sample_comments = EXCLUDED.sample_comments,
                raw_feeds = EXCLUDED.raw_feeds,
                updated_at = now()
            """,
            (
                result.ts_code,
                result.trade_date,
                "jiuyan",
                result.total,
                result.relevant,
                result.bullish,
                result.bearish,
                result.neutral,
                result.score,
                result.label,
                json.dumps(result.topics, ensure_ascii=False),
                json.dumps(result.sample_comments, ensure_ascii=False),
                json.dumps(raw_articles, ensure_ascii=False),
            ),
        )
        conn.commit()


def _parse_stock_codes(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in re.split(r"[,，\s]+", value) if item.strip()]


def run(
    detail_limit: int = 30,
    max_concurrency: int = 2,
    stocks: list[PortfolioStock] | None = None,
) -> list[SentimentResult]:
    print(f"[{datetime.now()}] 韭研个股情绪扫描开始")
    ensure_table()
    stocks = list(stocks) if stocks is not None else load_portfolio_stocks()
    batch_id = create_batch(source="jiuyan", expected_count=len(stocks))
    try:
        articles = asyncio.run(fetch_recent_articles(detail_limit=detail_limit, max_concurrency=max_concurrency))
    except Exception as exc:
        for stock in stocks:
            insert_batch_item(
                batch_id=batch_id,
                ts_code=stock.ts_code,
                name=stock.name,
                status="failed",
                error=str(exc),
                diagnostics={"stage": "fetch_recent_articles", "error_type": type(exc).__name__},
            )
        finish_batch(
            batch_id=batch_id,
            expected_count=len(stocks),
            success_count=0,
            error_count=max(1, len(stocks)),
        )
        raise
    print(f"  获取韭研文章 {len(articles)} 篇")

    results: list[SentimentResult] = []
    errors = 0
    for stock in stocks:
        try:
            matched = [a for a in articles if _article_matches_stock(a, stock)]
            result = analyze_jiuyan_sentiment(stock, articles)
            save_sentiment(result, matched)
            insert_batch_item(
                batch_id=batch_id,
                ts_code=stock.ts_code,
                name=stock.name,
                status="success",
                total_posts=result.total,
                relevant_posts=result.relevant,
                diagnostics={
                    "score": result.score,
                    "label": result.label,
                    "matched_articles": len(matched),
                },
            )
            results.append(result)
            print(
                f"  {stock.name}({stock.ts_code}) 韭研情绪分 {result.score:+.1f} {result.label} "
                f"关联{result.relevant}/{result.total}"
            )
        except Exception as exc:
            errors += 1
            insert_batch_item(
                batch_id=batch_id,
                ts_code=stock.ts_code,
                name=stock.name,
                status="failed",
                error=str(exc),
                diagnostics={"error_type": type(exc).__name__},
            )
            logger.warning("韭研情绪处理失败 stock=%s: %s", stock.ts_code, exc)
    summary = finish_batch(
        batch_id=batch_id,
        expected_count=len(stocks),
        success_count=len(results),
        error_count=errors,
    )
    print(
        f"  batch_id={batch_id} status={summary.status} "
        f"success={summary.success_count}/{len(stocks)} errors={summary.error_count}"
    )
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="韭研公社持仓个股情绪扫描")
    parser.add_argument("--detail-limit", type=int, default=30, help="最多抓取详情文章数")
    parser.add_argument("--max-concurrency", type=int, default=2, help="详情并发数")
    parser.add_argument("--stocks", help="仅扫描指定股票代码，逗号/空格分隔")
    args = parser.parse_args()
    target_stocks = load_stocks_from_codes(_parse_stock_codes(args.stocks)) if args.stocks else None
    run(detail_limit=args.detail_limit, max_concurrency=args.max_concurrency, stocks=target_stocks)
