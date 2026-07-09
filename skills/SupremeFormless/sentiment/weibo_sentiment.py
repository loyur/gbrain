#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微博个股散户情绪爬虫。

通过 opencli 的 weibo adapter（cookie 模式，复用已登录的 browser bridge）
按股票名搜索微博帖子，用 RuleScorer 做情绪分析，写入
sf.stock_social_sentiment（source='weibo'）。

与雪球/韭研并列为第三个股情绪数据源。opencli weibo search 返回
rank/id/title/author/time/url，title 即帖子正文，直接喂给 RuleScorer。
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psycopg

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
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
    CREATE_TABLE_SQL,
    SentimentResult,
    build_sentiment_scorer,
    _legacy_label,
)
from skills.SupremeFormless.sentiment.scorers.rule_scorer import (
    BEARISH_WORDS,
    BULLISH_WORDS,
    STRONG_BEARISH_PREFIX,
    STRONG_BULLISH_PREFIX,
)

ensure_project_paths()
logger = logging.getLogger(__name__)

WEIBO_SOURCE = "weibo"
DEFAULT_SEARCH_LIMIT = 20
OPENCLI_TIMEOUT = 60


@dataclass
class WeiboPost:
    """opencli weibo search 返回的单条帖子。"""

    rank: int
    post_id: str
    title: str
    author: str
    time_str: str
    url: str

    @property
    def text(self) -> str:
        return re.sub(r"\s+", " ", self.title).strip()


def fetch_weibo_posts(keyword: str, limit: int = DEFAULT_SEARCH_LIMIT) -> list[WeiboPost]:
    """通过 opencli weibo search 搜索帖子。

    依赖 opencli 的 browser bridge 已绑定微博登录态。
    """
    cmd = ["opencli", "weibo", "search", keyword, "--limit", str(limit), "-f", "json"]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=OPENCLI_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"opencli weibo search 超时({OPENCLI_TIMEOUT}s): {keyword}")
    except FileNotFoundError:
        raise RuntimeError("opencli 未安装或不在 PATH 中")

    if result.returncode != 0:
        stderr = result.stderr.strip()
        raise RuntimeError(f"opencli weibo search 失败(rc={result.returncode}): {stderr[:200]}")

    stdout = result.stdout.strip()
    if not stdout:
        return []
    try:
        items = json.loads(stdout)
    except json.JSONDecodeError:
        # opencli 可能在 JSON 后附加升级提示，尝试提取首个 JSON 数组
        match = re.search(r"\[.*\]", stdout, re.S)
        if not match:
            return []
        items = json.loads(match.group(0))

    if not isinstance(items, list):
        return []

    posts: list[WeiboPost] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        posts.append(
            WeiboPost(
                rank=int(item.get("rank", 0)),
                post_id=str(item.get("id", "")),
                title=str(item.get("title", "")).strip(),
                author=str(item.get("author", "")).strip(),
                time_str=str(item.get("time", "")).strip(),
                url=str(item.get("url", "")).strip(),
            )
        )
    return [p for p in posts if p.title]


def analyze_weibo_sentiment(
    stock: PortfolioStock,
    posts: list[WeiboPost],
) -> SentimentResult:
    """对单只股票的微博帖子做情绪统计。

    复用 RuleScorer（关键词 + VADER），与雪球情绪分析同口径。
    """
    scorer = build_sentiment_scorer(enable_llm=False)
    contents = [p.text for p in posts]
    scored_items = scorer.score(contents) if contents else []

    bullish_count = sum(1 for item in scored_items if item.label == "positive")
    bearish_count = sum(1 for item in scored_items if item.label == "negative")
    total = len(posts)
    neutral_count = max(0, total - bullish_count - bearish_count)

    score = round(((bullish_count - bearish_count) / total) * 100, 1) if total else 0.0

    confidence = (
        round(sum(item.confidence for item in scored_items) / len(scored_items), 3)
        if scored_items
        else 0.0
    )

    all_text = " ".join(contents)
    topic_words = [w for w in (BULLISH_WORDS | BEARISH_WORDS) if w in all_text and len(w) >= 2]
    topics = [item[0] for item in Counter(topic_words).most_common(10)]
    sample_comments = [p.text[:200] for p in posts[:5]]

    label = _legacy_label(score)

    return SentimentResult(
        ts_code=stock.ts_code,
        name=stock.name,
        trade_date=date.today().isoformat(),
        total=total,
        relevant=total,
        bullish=bullish_count,
        bearish=bearish_count,
        neutral=neutral_count,
        score=score,
        label=label,
        topics=topics,
        sample_comments=sample_comments,
        confidence=confidence,
    )


def ensure_table() -> None:
    with psycopg.connect(get_db_url()) as conn:
        conn.execute(CREATE_TABLE_SQL)
        ensure_batch_tables(conn)
        conn.commit()


def save_sentiment(result: SentimentResult, posts: list[WeiboPost]) -> None:
    raw_feeds = [
        {
            "post_id": p.post_id,
            "author": p.author,
            "title": p.title[:300],
            "time": p.time_str,
            "url": p.url,
        }
        for p in posts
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
                WEIBO_SOURCE,
                result.total,
                result.relevant,
                result.bullish,
                result.bearish,
                result.neutral,
                result.score,
                result.label,
                json.dumps(result.topics, ensure_ascii=False),
                json.dumps(result.sample_comments, ensure_ascii=False),
                json.dumps(raw_feeds, ensure_ascii=False),
            ),
        )
        conn.commit()


def run(
    search_limit: int = DEFAULT_SEARCH_LIMIT,
    stocks: list[PortfolioStock] | None = None,
) -> list[SentimentResult]:
    print(f"[{datetime.now()}] 微博个股情绪扫描开始")
    ensure_table()
    stocks = list(stocks) if stocks is not None else load_portfolio_stocks()
    batch_id = create_batch(source=WEIBO_SOURCE, expected_count=len(stocks))

    results: list[SentimentResult] = []
    errors = 0
    for stock in stocks:
        try:
            posts = fetch_weibo_posts(stock.name, limit=search_limit)
            if not posts:
                insert_batch_item(
                    batch_id=batch_id,
                    ts_code=stock.ts_code,
                    name=stock.name,
                    status="skipped",
                    diagnostics={"reason": "no_weibo_results"},
                )
                print(f"  {stock.name}({stock.ts_code}) 微博无搜索结果，跳过")
                continue

            result = analyze_weibo_sentiment(stock, posts)
            save_sentiment(result, posts)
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
                    "posts": len(posts),
                },
            )
            results.append(result)
            print(
                f"  {stock.name}({stock.ts_code}) 微博情绪分 {result.score:+.1f} {result.label} "
                f"帖{result.total} 看多{result.bullish}/看空{result.bearish}"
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
            logger.warning("微博情绪处理失败 stock=%s: %s", stock.ts_code, exc)

    summary = finish_batch(
        batch_id=batch_id,
        expected_count=len(stocks),
        success_count=len(results),
        error_count=errors,
    )
    print(
        f"  batch_id={batch_id} status={summary.status} "
        f"success={summary.success_count}/{len(stocks)} errors={errors}"
    )
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="微博持仓个股情绪扫描（opencli）")
    parser.add_argument("--limit", type=int, default=DEFAULT_SEARCH_LIMIT, help="每只股票搜索帖子数")
    parser.add_argument("--stocks", help="仅扫描指定股票代码，逗号/空格分隔")
    args = parser.parse_args()

    stock_list: list[PortfolioStock] | None = None
    if args.stocks:
        stock_list = load_stocks_from_codes(
            [c.strip() for c in re.split(r"[,，\s]+", args.stocks) if c.strip()]
        )

    run(search_limit=args.limit, stocks=stock_list)
