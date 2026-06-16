#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""雪球个股讨论爬虫 + 情绪分析。

通过 CloakBrowser（C++ 源码级指纹修改的 Chromium）爬取雪球个股讨论页，
逐帖做情绪评分，写入 sf.stock_social_sentiment 表，供 scoring 和报告模块使用。

时序：
  11:40 — 午盘前爬取，覆盖上午讨论
  20:00 — 收盘后爬取，覆盖全天讨论

浏览器后端：
  默认使用 CloakBrowser（`from cloakbrowser import launch`），drop-in Playwright
  替换。通过 XUEQIU_BROWSER_BACKEND=cdp 可切回旧 CDP proxy 链路。
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.data.crawlers.ip_pool import proxy_rotate_if_available
from skills.SupremeFormless.sentiment.crawl_batch import (
    create_batch,
    ensure_batch_tables,
    finish_batch,
    insert_batch_item,
    record_skipped_batch,
)
from skills.SupremeFormless.sentiment.portfolio_stocks import (
    load_portfolio_stocks,
    load_stocks_from_codes,
    stock_symbol,
    stocks_dict,
)
from skills.SupremeFormless.sentiment.scorers import (
    BaseScorer,
    EnsembleScoreResult,
    EnsembleScorer,
    LLMScorer,
    RuleScorer,
    ScoreResult,
)
from skills.SupremeFormless.sentiment.scorers.rule_scorer import (
    BEARISH_WORDS,
    BULLISH_WORDS,
    STRONG_BEARISH_PREFIX,
    STRONG_BULLISH_PREFIX,
    VADER_NEGATIVE_THRESHOLD,
    VADER_POSITIVE_THRESHOLD,
    vader_compound,
)

ensure_project_paths()

FEED_SELECTOR = ".timeline__item,.status-list .status,.tl__list .item"
VADER_POSITIVE_THRESHOLD = 0.2
VADER_NEGATIVE_THRESHOLD = -0.2


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _env_int_clamped(name: str, default: int, min_value: int, max_value: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        print(f"[WARN] {name}={raw!r} 不是整数，使用默认值 {default}")
        return default
    if value < min_value:
        print(f"[WARN] {name}={value} 小于 {min_value}，使用 {min_value}")
        return min_value
    if value > max_value:
        print(f"[WARN] {name}={value} 大于 {max_value}，使用 {max_value}")
        return max_value
    return value


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


MAX_SCROLL_ROUNDS = _env_int("XUEQIU_SCROLL_ROUNDS", 5)
FEED_WAIT_TIMEOUT_MS = _env_int("XUEQIU_FEED_WAIT_TIMEOUT_MS", 8000)

# 兼容旧调用：运行时实际通过 load_portfolio_stocks() 读取持仓 + 实盘池；DB 不可用时回退。
STOCKS = stocks_dict()


# ── CloakBrowser browser helpers ──────────────────────────────────────────


def _launch_browser():
    """Launch a CloakBrowser instance with humanize mode controlled by env."""
    from cloakbrowser import launch as cloak_launch

    humanize = _env_flag("XUEQIU_CLOAKBROWSER_HUMANIZE", True)
    return cloak_launch(headless=True, humanize=humanize, proxy=proxy_rotate_if_available())


def _page_goto(page, url: str, timeout_ms: int = 20000) -> None:
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)


def _page_diagnostics(page) -> dict[str, Any]:
    """Snapshot page state for error diagnostics."""
    try:
        result = page.evaluate("""() => JSON.stringify({
            title: document.title || '',
            url: location.href || '',
            html: document.documentElement ? document.documentElement.outerHTML.substring(0, 2000) : ''
        })""")
        data = json.loads(result)
        html = data.get("html", "")
        return {
            "title": str(data.get("title", ""))[:120],
            "url": str(data.get("url", ""))[:300],
            "html_sha256": hashlib.sha256(html.encode("utf-8", errors="ignore")).hexdigest()[:16],
            "html_len": len(html),
        }
    except Exception as exc:
        return {"error": str(exc)}


def _check_login(page) -> bool:
    """Return True if the page does NOT show a login wall."""
    try:
        text = page.evaluate("document.body ? document.body.innerText.slice(0, 2000) : document.title")
        return not any(marker in str(text) for marker in ("登录", "立即登录", "账号密码登录"))
    except Exception:
        return False


def _page_cleanup(page) -> None:
    """Clear page DOM to reduce memory pressure between stocks (best-effort)."""
    try:
        page.evaluate("""() => {
            if (document && document.body) document.body.innerHTML = '';
            return 'ok';
        }""")
    except Exception:
        pass


# ── Legacy CDP proxy helpers (deprecated, kept for fallback) ──────────────

CDP_PROXY = "http://localhost:3456"


def _http_get(path: str, params: dict | None = None) -> dict | str:
    import urllib.request as ur
    url = f"{CDP_PROXY}{path}"
    if params:
        qs = "&".join(f"{k}={quote(str(v))}" for k, v in params.items())
        url = f"{url}?{qs}"
    req = ur.Request(url)
    try:
        with ur.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except Exception as e:
        return {"error": str(e)}


def _http_post(path: str, body: str = "", params: dict | None = None) -> dict | str:
    import urllib.request as ur
    url = f"{CDP_PROXY}{path}"
    if params:
        qs = "&".join(f"{k}={quote(str(v))}" for k, v in params.items())
        url = f"{url}?{qs}"
    data = body.encode("utf-8")
    req = ur.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "text/plain")
    try:
        with ur.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except Exception as e:
        return {"error": str(e)}


class CrawlerPageStructureError(RuntimeError):
    def __init__(self, message: str, diagnostics: dict[str, Any]) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics


# === 爬取 ===

@dataclass
class FeedItem:
    user: str
    content: str
    time_str: str
    likes: int = 0


def scrape_stock_feeds(page, ts_code: str, name: str) -> list[FeedItem]:
    """爬取指定个股的讨论 feed（使用 CloakBrowser page）。"""
    url = f"https://xueqiu.com/S/{ts_code}"
    _page_goto(page, url)
    random_sleep(2.0, 4.0)

    try:
        page.wait_for_selector(FEED_SELECTOR, timeout=FEED_WAIT_TIMEOUT_MS)
    except Exception:
        diagnostics = _page_diagnostics(page)
        raise CrawlerPageStructureError(
            f"feed selectors not found for {name} ({ts_code}): {diagnostics}",
            diagnostics,
        )

    for i in range(MAX_SCROLL_ROUNDS):
        page.evaluate(f"window.scrollBy(0, {1000 * (i + 1)})")
        random_sleep(0.8, 1.5)

    js = """() => {
        var feeds=[];
        var items=document.querySelectorAll(".timeline__item,.status-list .status,.tl__list .item");
        items.forEach(function(el){
            var u=el.querySelector(".username,a[href*='/u/']");
            var c=el.querySelector(".content,.status-content,.detail,.text");
            var t=el.querySelector(".time,.date,.created_at");
            var a=el.querySelector(".actions");
            feeds.push({
                u:(u?u.innerText:"").trim().substring(0,30),
                c:(c?c.innerText:"").trim().substring(0,500),
                t:(t?t.innerText:"").trim(),
                likes:a?parseInt(a.innerText.match(/\\d+/))||0:0
            });
        });
        return JSON.stringify({count:feeds.length,feeds:feeds});
    }"""
    raw = page.evaluate(js)
    try:
        data = json.loads(raw)
        items = []
        for f in data.get("feeds", []):
            items.append(FeedItem(
                user=f.get("u", ""),
                content=f.get("c", ""),
                time_str=f.get("t", ""),
                likes=f.get("likes", 0),
            ))
        return items
    except Exception as exc:
        diagnostics = _page_diagnostics(page)
        diagnostics["feed_payload_sample"] = str(raw)[:500]
        diagnostics["parse_error"] = str(exc)
        raise CrawlerPageStructureError(
            f"feed payload parse failed for {name} ({ts_code}): {diagnostics}",
            diagnostics,
        ) from exc


# === 情绪分析 ===

@dataclass
class SentimentResult:
    ts_code: str
    name: str
    trade_date: str
    total: int
    relevant: int
    bullish: int
    bearish: int
    neutral: int
    score: float          # -100 ~ +100
    label: str            # strongly_bullish / bullish / neutral / bearish / strongly_bearish / observe
    topics: list[str]
    sample_comments: list[str]
    confidence: float = 0.0
    model_scores: dict[str, Any] = field(default_factory=dict)
    model_version: str = ""
    disagreement: float = 0.0


def _vader_compound(text: str) -> float | None:
    """Return optional VADER compound score when vaderSentiment is installed."""
    return vader_compound(text)


def random_sleep(min_seconds: float, max_seconds: float) -> None:
    time.sleep(random.uniform(float(min_seconds), float(max_seconds)))


def build_sentiment_scorer(enable_llm: bool = False) -> EnsembleScorer:
    scorers: list[tuple[BaseScorer, float]] = [(RuleScorer(vader_fn=_vader_compound), 0.7)]
    if enable_llm:
        scorers.append((LLMScorer(batch_size=20), 0.3))
    return EnsembleScorer(
        scorers,
        model_version="xueqiu-ensemble-v1",
        low_confidence_threshold=0.35,
        high_disagreement_threshold=0.75,
    )


def _legacy_label(score: float, *, observation: bool = False) -> str:
    if observation:
        return "observe"
    if score >= 30:
        return "strongly_bullish"
    if score >= 10:
        return "bullish"
    if score <= -30:
        return "strongly_bearish"
    if score <= -10:
        return "bearish"
    return "neutral"


def _score_result_payload(result: ScoreResult) -> dict[str, Any]:
    return {
        "score": result.score,
        "label": result.label,
        "confidence": result.confidence,
        "model_name": result.model_name,
        "model_version": result.model_version,
    }


def _summarize_model_scores(results: list[ScoreResult]) -> dict[str, Any]:
    summary: dict[str, dict[str, Any]] = {}
    for result in results:
        model_results = (
            result.model_scores.values()
            if isinstance(result, EnsembleScoreResult)
            else [result]
        )
        for model_result in model_results:
            item = summary.setdefault(
                model_result.model_name,
                {
                    "positive": 0,
                    "negative": 0,
                    "neutral": 0,
                    "avg_score": 0.0,
                    "avg_confidence": 0.0,
                    "model_version": model_result.model_version,
                },
            )
            item[model_result.label] += 1
            item["avg_score"] += model_result.score
            item["avg_confidence"] += model_result.confidence

    for item in summary.values():
        total = max(1, int(item["positive"]) + int(item["negative"]) + int(item["neutral"]))
        item["avg_score"] = round(float(item["avg_score"]) / total, 4)
        item["avg_confidence"] = round(float(item["avg_confidence"]) / total, 3)
    return summary


def _combined_model_version(scorer: BaseScorer, results: list[ScoreResult]) -> str:
    versions: dict[str, str] = {scorer.model_name: scorer.model_version}
    for result in results:
        if isinstance(result, EnsembleScoreResult):
            versions.update(result.model_versions)
        else:
            versions[result.model_name] = result.model_version
    return "; ".join(f"{name}={version}" for name, version in sorted(versions.items()))


def analyze_sentiment(
    ts_code: str,
    name: str,
    feeds: list[FeedItem],
    scorer: BaseScorer | None = None,
) -> SentimentResult:
    """对 feed 列表做情绪分析"""
    code_short = ts_code[2:]  # SZ301123 → 301123
    relevant = []
    for f in feeds:
        text = f.content
        if name in text or code_short in text or ts_code in text:
            relevant.append(f)

    sample = relevant if len(relevant) >= 3 else feeds

    scorer = scorer or build_sentiment_scorer(enable_llm=False)
    scored_items = scorer.score([f.content for f in sample])
    bullish_count = sum(1 for item in scored_items if item.label == "positive")
    bearish_count = sum(1 for item in scored_items if item.label == "negative")

    total = len(sample)
    neutral_count = total - bullish_count - bearish_count

    if total > 0:
        score = round(((bullish_count - bearish_count) / total) * 100, 1)
    else:
        score = 0.0

    confidence = (
        round(sum(item.confidence for item in scored_items) / len(scored_items), 3)
        if scored_items else 0.0
    )
    disagreement = (
        round(
            sum(item.disagreement for item in scored_items if isinstance(item, EnsembleScoreResult))
            / len(scored_items),
            4,
        )
        if scored_items else 0.0
    )
    observed_count = sum(
        1 for item in scored_items
        if isinstance(item, EnsembleScoreResult) and item.is_observation
    )
    observation = bool(total) and (
        confidence < 0.35
        or disagreement >= 0.75
        or observed_count / total >= 0.5
    )
    label = _legacy_label(score, observation=observation)

    all_text = " ".join(f.content for f in sample)
    topic_words = []
    for w in BULLISH_WORDS | BEARISH_WORDS:
        if w in all_text and len(w) >= 2:
            topic_words.append(w)
    top_topics = Counter(topic_words).most_common(10)

    sample_comments = [f.content[:200] for f in sample[:5]]

    return SentimentResult(
        ts_code=stock_symbol(ts_code),
        name=name,
        trade_date=date.today().isoformat(),
        total=len(feeds),
        relevant=len(relevant),
        bullish=bullish_count,
        bearish=bearish_count,
        neutral=neutral_count,
        score=score,
        label=label,
        confidence=confidence,
        model_scores={
            "summary": _summarize_model_scores(scored_items),
            "sample": [_score_result_payload(item) for item in scored_items[:5]],
        },
        model_version=_combined_model_version(scorer, scored_items),
        disagreement=disagreement,
        topics=[t[0] for t in top_topics],
        sample_comments=sample_comments,
    )


# === 数据库 ===

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sf.stock_social_sentiment (
    id BIGSERIAL PRIMARY KEY,
    ts_code VARCHAR(20) NOT NULL,
    trade_date DATE NOT NULL,
    source VARCHAR(32) DEFAULT 'xueqiu',
    total_posts INTEGER DEFAULT 0,
    relevant_posts INTEGER DEFAULT 0,
    bullish INTEGER DEFAULT 0,
    bearish INTEGER DEFAULT 0,
    neutral INTEGER DEFAULT 0,
    sentiment_score NUMERIC(6,2) DEFAULT 0,
    sentiment_label VARCHAR(32),
    model_scores JSONB DEFAULT '{}',
    confidence NUMERIC(5,4) DEFAULT 0,
    model_version VARCHAR,
    topics JSONB DEFAULT '[]',
    sample_comments JSONB DEFAULT '[]',
    raw_feeds JSONB DEFAULT '[]',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE(ts_code, trade_date, source)
);
"""

ALTER_TABLE_SQL = """
ALTER TABLE sf.stock_social_sentiment
    ADD COLUMN IF NOT EXISTS model_scores JSONB DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS confidence NUMERIC(5,4) DEFAULT 0,
    ADD COLUMN IF NOT EXISTS model_version VARCHAR;
"""


def ensure_table():
    db_url = get_db_url()
    with psycopg.connect(db_url) as conn:
        conn.execute(CREATE_TABLE_SQL)
        conn.execute(ALTER_TABLE_SQL)
        ensure_batch_tables(conn)
        conn.commit()


def existing_today_sentiments(ts_codes: list[str]) -> set[str]:
    """Return stocks that already have today's Xueqiu sentiment row."""
    normalized = [stock_symbol(code) for code in ts_codes if code]
    if not normalized:
        return set()
    db_url = get_db_url()
    with psycopg.connect(db_url) as conn:
        rows = conn.execute(
            """
            SELECT ts_code
              FROM sf.stock_social_sentiment
             WHERE ts_code = ANY(%s)
               AND trade_date = CURRENT_DATE
               AND source = 'xueqiu'
            """,
            (normalized,),
        ).fetchall()
    return {row[0] for row in rows}


def save_sentiment(result: SentimentResult, feeds: list[FeedItem]):
    db_url = get_db_url()
    with psycopg.connect(db_url) as conn:
        conn.execute("""
            INSERT INTO sf.stock_social_sentiment
                (ts_code, trade_date, source, total_posts, relevant_posts,
                 bullish, bearish, neutral, sentiment_score, sentiment_label,
                 model_scores, confidence, model_version,
                 topics, sample_comments, raw_feeds, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (ts_code, trade_date, source)
            DO UPDATE SET
                total_posts = EXCLUDED.total_posts,
                relevant_posts = EXCLUDED.relevant_posts,
                bullish = EXCLUDED.bullish,
                bearish = EXCLUDED.bearish,
                neutral = EXCLUDED.neutral,
                sentiment_score = EXCLUDED.sentiment_score,
                sentiment_label = EXCLUDED.sentiment_label,
                model_scores = EXCLUDED.model_scores,
                confidence = EXCLUDED.confidence,
                model_version = EXCLUDED.model_version,
                topics = EXCLUDED.topics,
                sample_comments = EXCLUDED.sample_comments,
                raw_feeds = EXCLUDED.raw_feeds,
                updated_at = now()
        """, (
            result.ts_code, result.trade_date, "xueqiu",
            result.total, result.relevant,
            result.bullish, result.bearish, result.neutral,
            result.score, result.label,
            json.dumps(result.model_scores, ensure_ascii=False),
            result.confidence,
            result.model_version[:512],
            json.dumps(result.topics, ensure_ascii=False),
            json.dumps(result.sample_comments, ensure_ascii=False),
            json.dumps([{"u": f.user, "c": f.content[:300]} for f in feeds], ensure_ascii=False),
        ))
        conn.commit()


def classify_run_status(
    results: list[SentimentResult],
    parse_errors: int,
    other_errors: int,
) -> tuple[str, str | None, str | None]:
    if parse_errors and not results:
        return "parse_error", f"feed selectors failed for {parse_errors} stocks", None
    if results and parse_errors:
        return "partial", None, f"feed selectors failed for {parse_errors} stocks"
    if other_errors and not results:
        return "error", f"crawler failed for {other_errors} stocks", None
    if results and other_errors:
        return "partial", None, f"crawler failed for {other_errors} stocks"
    return "success", None, None


def update_xueqiu_crawler_status(
    status: str,
    items_crawled: int,
    error: str | None = None,
    note: str | None = None,
) -> None:
    try:
        from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status

        update_crawler_status(
            "xueqiu_sentiment",
            status,
            items_crawled=items_crawled,
            error=error,
            note=note,
        )
    except Exception as exc:
        print(f"[WARN] 更新 xueqiu crawler status 失败: {exc}")


# === 主流程 ===

def _parse_stock_codes(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in re.split(r"[,，\s]+", value) if item.strip()]


def record_skipped_run(skip_reason: str, stocks=None):
    ensure_table()
    target_stocks = list(stocks) if stocks is not None else load_portfolio_stocks()
    batch_id = record_skipped_batch(source="xueqiu", stocks=target_stocks, skip_reason=skip_reason)
    print(
        f"[{datetime.now()}] 雪球情绪扫描跳过: {skip_reason} "
        f"batch_id={batch_id} expected={len(target_stocks)}"
    )
    update_xueqiu_crawler_status(
        "skipped",
        items_crawled=0,
        note=skip_reason,
    )
    return batch_id


def run(stocks=None):
    """Run xueqiu sentiment crawler using CloakBrowser.

    Launches a single CloakBrowser instance, reuses it across all stocks,
    and closes it when done. One page per stock to avoid cross-page state
    leaks.
    """
    print(f"[{datetime.now()}] 雪球情绪扫描开始 (后端: CloakBrowser)")

    ensure_table()

    stocks = list(stocks) if stocks is not None else load_portfolio_stocks()
    existing_ts_codes = existing_today_sentiments([stock.ts_code for stock in stocks])
    if existing_ts_codes:
        before_count = len(stocks)
        stocks = [stock for stock in stocks if stock_symbol(stock.ts_code) not in existing_ts_codes]
        print(f"  跳过今日已存在雪球情绪 {before_count - len(stocks)} 只，待扫描 {len(stocks)} 只")

    if not stocks:
        batch_id = record_skipped_batch(
            source="xueqiu",
            stocks=[],
            skip_reason="all_existing_today",
        )
        update_xueqiu_crawler_status(
            "skipped",
            items_crawled=0,
            note=f"all_existing_today: {len(existing_ts_codes)} stocks already have xueqiu sentiment",
        )
        print(f"[{datetime.now()}] 雪球情绪扫描跳过: all_existing_today batch_id={batch_id}")
        return []

    batch_id = create_batch(source="xueqiu", expected_count=len(stocks))

    browser = None
    try:
        browser = _launch_browser()
    except Exception as exc:
        for stock in stocks:
            insert_batch_item(
                batch_id=batch_id,
                ts_code=stock.ts_code,
                name=stock.name,
                status="failed",
                error=str(exc),
                diagnostics={"stage": "launch_browser", "error_type": type(exc).__name__},
            )
        finish_batch(
            batch_id=batch_id,
            expected_count=len(stocks),
            success_count=0,
            error_count=max(1, len(stocks)),
        )
        update_xueqiu_crawler_status("error", items_crawled=0, error=str(exc))
        raise

    # Open xueqiu home to check login
    home_page = None
    try:
        home_page = browser.new_page()
        _page_goto(home_page, "https://xueqiu.com")
        random_sleep(2.0, 4.0)
        if not _check_login(home_page):
            print("[WARN] 雪球未登录或登录态过期，爬取可能受限")
    except Exception as exc:
        print(f"[WARN] 雪球首页检查失败: {exc}")
    finally:
        if home_page:
            try:
                home_page.close()
            except Exception:
                pass

    results: list[SentimentResult] = []
    parse_errors = 0
    other_errors = 0
    sentiment_scorer = build_sentiment_scorer(
        enable_llm=_env_flag("XUEQIU_SENTIMENT_ENABLE_LLM", False)
    )

    max_retries = _env_int_clamped("XUEQIU_STOCK_RETRY_ATTEMPTS", 2, 0, 5)

    for stock in stocks:
        ts_code, name = stock.crawl_code, stock.name
        print(f"  爬取 {name} ({ts_code})...")

        last_exc = None
        page = None
        for attempt in range(1 + max_retries):
            if attempt > 0:
                exc_name = type(last_exc).__name__ if last_exc else "unknown"
                print(f"    [RETRY] 第 {attempt}/{max_retries} 次重试 ({exc_name})...")
                try:
                    _page_cleanup(page)
                except Exception:
                    pass
                try:
                    page.close()
                except Exception:
                    pass
                page = None
                time.sleep(random.uniform(2.0, 3.0))

            try:
                page = browser.new_page()
                feeds = scrape_stock_feeds(page, ts_code, name)
                print(f"    获取 {len(feeds)} 条帖子")
                result = analyze_sentiment(ts_code, name, feeds, scorer=sentiment_scorer)
                save_sentiment(result, feeds)
                insert_batch_item(
                    batch_id=batch_id,
                    ts_code=result.ts_code,
                    name=name,
                    status="success",
                    total_posts=result.total,
                    relevant_posts=result.relevant,
                    diagnostics={
                        "score": result.score,
                        "label": result.label,
                        "bullish": result.bullish,
                        "bearish": result.bearish,
                        "neutral": result.neutral,
                        "confidence": result.confidence,
                        "model_version": result.model_version,
                        "disagreement": result.disagreement,
                        "attempts": attempt + 1,
                    },
                )
                results.append(result)
                print(f"    情绪分: {result.score:+}  {result.label}  "
                      f"(多{result.bullish}/空{result.bearish}/中{result.neutral}, "
                      f"conf={result.confidence:.2f}, disagreement={result.disagreement:.2f})")
                last_exc = None
                break
            except CrawlerPageStructureError as e:
                # 页面结构错误不重试
                last_exc = e
                break
            except Exception as e:
                last_exc = e
                if attempt >= max_retries:
                    break

        if last_exc is not None:
            if isinstance(last_exc, CrawlerPageStructureError):
                parse_errors += 1
                insert_batch_item(
                    batch_id=batch_id,
                    ts_code=stock.ts_code,
                    name=name,
                    status="failed",
                    error=str(last_exc),
                    diagnostics=getattr(last_exc, "diagnostics", {}) or {},
                )
                print(f"    [PARSE_ERROR] {last_exc}")
            else:
                other_errors += 1
                insert_batch_item(
                    batch_id=batch_id,
                    ts_code=stock.ts_code,
                    name=name,
                    status="failed",
                    error=str(last_exc),
                    diagnostics={"error_type": type(last_exc).__name__},
                )
                print(f"    [ERROR] {last_exc}")

        try:
            _page_cleanup(page)
            page.close()
        except Exception:
            pass
        page = None

    if browser:
        try:
            browser.close()
        except Exception:
            pass

    # 汇总输出
    print(f"\n[{datetime.now()}] 扫描完成")
    for r in results:
        emoji = {"strongly_bullish": "🟢", "bullish": "🟢", "neutral": "🟡", "observe": "⚪",
                 "bearish": "🔴", "strongly_bearish": "🔴"}.get(r.label, "⚪")
        print(f"  {emoji} {r.name:6s} {r.score:+6.1f}  "
              f"多{r.bullish}/空{r.bearish}/中{r.neutral}  "
              f"关联{r.relevant}/{r.total}  主题: {', '.join(r.topics[:5])}")

    status, error, note = classify_run_status(results, parse_errors, other_errors)
    batch_summary = finish_batch(
        batch_id=batch_id,
        expected_count=len(stocks),
        success_count=len(results),
        error_count=parse_errors + other_errors,
    )
    print(
        f"  batch_id={batch_id} status={batch_summary.status} "
        f"success={batch_summary.success_count}/{len(stocks)} errors={batch_summary.error_count}"
    )
    update_xueqiu_crawler_status(
        status,
        items_crawled=sum(r.total for r in results),
        error=error,
        note=note,
    )

    return results


def get_stock_social_sentiment(ts_code: str) -> Optional[dict]:
    """读取指定个股最新的雪球情绪数据（供其他模块导入）。

    Returns:
        dict with sentiment_score, sentiment_label, bullish, bearish, neutral,
        topics, sample_comments, or None if no data.
    """
    try:
        db_url = get_db_url()
        with psycopg.connect(db_url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT sentiment_score, sentiment_label,
                           model_scores, confidence, model_version,
                           bullish, bearish, neutral, total_posts, relevant_posts,
                           topics, sample_comments
                    FROM sf.stock_social_sentiment
                    WHERE ts_code = %s AND trade_date = CURRENT_DATE AND source = 'xueqiu'
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (ts_code,),
                )
                row = cur.fetchone()
                return dict(row) if row else None
    except Exception as e:
        print(f"[xueqiu_sentiment] 读取 {ts_code} 失败: {e}")
        return None


def get_portfolio_sentiments() -> dict:
    """获取持仓+实盘全部个股的雪球情绪数据（供报告模块导入）。

    Returns:
        {ts_code: sentiment_dict, ...}，仅包含有数据的股票。
    """
    result = {}
    for stock in load_portfolio_stocks():
        data = get_stock_social_sentiment(stock.ts_code)
        if data:
            data["name"] = stock.name
            data["pool_source"] = stock.source
            result[stock.ts_code] = data
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="雪球个股情绪扫描")
    ap.add_argument("--stocks", help="仅扫描指定股票代码，逗号/空格分隔")
    ap.add_argument("--skip-reason", help="不启动浏览器，仅记录本轮跳过原因")
    args = ap.parse_args()
    target_stocks = load_stocks_from_codes(_parse_stock_codes(args.stocks)) if args.stocks else None
    if args.skip_reason:
        record_skipped_run(args.skip_reason, stocks=target_stocks)
    else:
        run(stocks=target_stocks)
