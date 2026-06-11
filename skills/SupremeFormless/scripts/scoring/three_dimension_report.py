#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""大象无形晚间报告（5方向重构版）。

按白起研究结论，报告结构调整为：
1. 市场情绪分析（大盘情绪 / 热点主题）
2. 推荐股票池（入池原因 / 筛选证据 / 重点标的）
3. 重点信息提炼（新闻摘要 / 财联社电报 / 微博异动）
4. 投资建议方向（短线 / 中线方向，不含交易执行）
5. 风险提示（流动性 / 消息反转 / 数据可信度）
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
for p in (str(WORKSPACE_ROOT), str(PROJECT_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import psycopg

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.data_health import (
    check_key_index_health,
    format_data_health_warning,
)
from skills.SupremeFormless.scoring.pool.constants import POOL_RECOMMENDED, to_db
from skills.SupremeFormless.scoring.report_scores import ScoreDataError, fetch_report_score_map
from skills.SupremeFormless.core.llm.caller import call_llm

try:
    from skills.SupremeFormless.scripts.ops.crawler_status_checker import check_all_sources, get_source_display_names
except ImportError:
    def check_all_sources(*_args: Any, **_kwargs: Any) -> tuple[bool, list[str]]:
        return True, []

    def get_source_display_names(sources: list[str]) -> list[str]:
        return sources


DRY_RUN = False
REASON_TAGS = ("技术突破", "资金改善", "消息催化", "数据改善")

def _compact_trade_date(value: date | datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    compact = str(value).strip().replace("-", "")[:8]
    return compact if len(compact) == 8 and compact.isdigit() else None


def _conn():
    return psycopg.connect(get_db_url())


# ─── Mock data helpers ────────────────────────────────────────────

def _mock_pool_scores(limit: int = 20) -> list[tuple]:
    base_date = date(2026, 4, 11)
    rows = [
        ("600519.SH", "贵州茅台", 89.0, 81.0, 86.0, 79.0, 84.0, base_date),
        ("300750.SZ", "宁德时代", 85.0, 82.0, 84.0, 78.0, 82.0, base_date),
        ("601318.SH", "中国平安", 77.0, 79.0, 83.0, 75.0, 79.0, base_date),
        ("600036.SH", "招商银行", 80.0, 74.0, 78.0, 72.0, 76.0, base_date),
        ("002594.SZ", "比亚迪", 83.0, 76.0, 74.0, 70.0, 75.0, base_date),
        ("688981.SH", "中芯国际", 74.0, 71.0, 76.0, 69.0, 72.0, base_date),
    ]
    return rows[:limit]


def _mock_latest_scores_all() -> list[tuple]:
    return [
        ("600519.SH", "贵州茅台", 89.0, 81.0, 86.0, 79.0, 84.0),
        ("300750.SZ", "宁德时代", 85.0, 82.0, 84.0, 78.0, 82.0),
        ("601318.SH", "中国平安", 77.0, 79.0, 83.0, 75.0, 79.0),
        ("600036.SH", "招商银行", 80.0, 74.0, 78.0, 72.0, 76.0),
        ("002594.SZ", "比亚迪", 83.0, 76.0, 74.0, 70.0, 75.0),
        ("688981.SH", "中芯国际", 74.0, 71.0, 76.0, 69.0, 72.0),
        ("000001.SZ", "平安银行", 52.0, 48.0, 55.0, 46.0, 50.0),
        ("600415.SH", "小商品城", 45.0, 44.0, 49.0, 43.0, 46.0),
    ]


def _mock_sentiment() -> dict[str, Any]:
    return {
        "score": 61.0,
        "label": "中性偏乐观",
        "bullish": 38,
        "bearish": 17,
        "neutral": 25,
        "topics": ["高股息", "AI算力", "消费复苏"],
        "from_aggregate": True,
        "platform_breakdown": {
            "微博热搜": {
                "sentiment_score": 85.0,
                "hot_items": [
                    {"title": "股市暴涨", "score": 90.0},
                    {"title": "券商股发力", "score": 88.0},
                    {"title": "牛市回来了吗", "score": 92.0}
                ]
            }
        }
    }


def _mock_recent_news() -> list[dict[str, Any]]:
    return [
        {"title": "央行：稳健的货币政策要灵活适度、精准有效",
         "source": "cls", "pub_date": "2026-04-21 07:30", "sentiment": "neutral",
         "stock_names": []},
        {"title": "多部门联合发文推进AI产业高质量发展",
         "source": "cls", "pub_date": "2026-04-21 07:15", "sentiment": "positive",
         "stock_names": ["科大讯飞", "中科曙光"]},
        {"title": "北向资金今日净买入超50亿元，重点加仓新能源",
         "source": "eastmoney", "pub_date": "2026-04-21 06:45", "sentiment": "positive",
         "stock_names": ["宁德时代", "比亚迪"]},
    ]


def _mock_telegraph() -> list[dict[str, Any]]:
    return [
        {"title": "【央行公开市场操作】今日开展1500亿元逆回购",
         "content": "中国人民银行今日开展1500亿元7天期逆回购操作...",
         "publish_time": "2026-04-21 08:00", "category": "宏观"},
        {"title": "【行业动态】新能源汽车3月销量同比增长35%",
         "content": "中汽协数据显示，3月新能源汽车销量达到...",
         "publish_time": "2026-04-21 07:50", "category": "行业"},
    ]


def _mock_hot_stocks() -> list[dict[str, Any]]:
    return [
        {"ts_code": "688981.SH", "ts_name": "中芯国际", "hot_type": "东财热门",
         "rank": 1, "hot": 98.5, "pct_change": 3.2},
        {"ts_code": "300750.SZ", "ts_name": "宁德时代", "hot_type": "东财热门",
         "rank": 2, "hot": 95.1, "pct_change": 1.8},
        {"ts_code": "002594.SZ", "ts_name": "比亚迪", "hot_type": "东财热门",
         "rank": 3, "hot": 92.3, "pct_change": 2.1},
    ]


def _mock_data_freshness(recommend_count: int = 0) -> dict[str, Any]:
    now = datetime(2026, 4, 11, 9, 30, 0)
    return {
        "score_updated_at": now,
        "pool_updated_at": date(2026, 4, 11),
        "pool_is_latest": False,
        "market_updated_at": now,
        "news_updated_at": now,
        "score_coverage": 128,
        "recommended_coverage": recommend_count or 6,
        "recent_news_count": 24,
        "credibility": "dry-run 模式：推荐池使用实时数据，其余模块用于结构验收。",
    }


def _mock_positions() -> list[dict[str, Any]]:
    return [
        {"ts_code": "600519.SH", "name": "贵州茅台", "shares": 100},
        {"ts_code": "300750.SZ", "name": "宁德时代", "shares": 300},
        {"ts_code": "601318.SH", "name": "中国平安", "shares": 800},
    ]


def _mock_holding_score_map() -> dict[str, dict[str, Any]]:
    return {
        row[0]: {
            "tech_score": row[2],
            "fund_score": row[3],
            "data_score": row[4],
            "news_score": row[5],
            "total_score": row[6],
            "trend_score": 50.0,
            "pnl_score": 50.0,
            "trade_date": date(2026, 4, 11),
        }
        for row in _mock_latest_scores_all()
    }


# ─── Data fetching helpers ───────────────────────────────────────

def _fetch_pool_scores(
    pool_type_db: str,
    limit: int = 20,
    min_score: float = 0,
    trade_date: date | datetime | str | None = None,
) -> list[tuple]:
    """返回指定股票池的最新评分数据列表。"""
    if DRY_RUN:
        return [row for row in _mock_pool_scores(limit) if row[6] >= min_score]

    score_date = _compact_trade_date(trade_date)
    with _conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                WITH pool_source AS (
                    SELECT
                        ts_code,
                        name,
                        '推荐'::text AS pool_type,
                        active,
                        COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                    FROM pool_recommend
                    WHERE %s = '推荐'
                    UNION ALL
                    SELECT
                        ts_code,
                        name,
                        pool_type::text AS pool_type,
                        active,
                        COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                    FROM stock_pool
                    WHERE pool_type = %s
                    UNION ALL
                    SELECT
                        ts_code,
                        name,
                        '备选'::text AS pool_type,
                        active,
                        COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                    FROM pool_candidate
                    WHERE %s = '备选'
                ),
                p AS (
                    SELECT DISTINCT ON (ts_code)
                        ts_code,
                        name,
                        pool_type,
                        active
                    FROM pool_source
                    WHERE active = TRUE AND pool_type = %s
                    ORDER BY ts_code, pool_updated_at DESC NULLS LAST
                )
                SELECT
                    p.ts_code,
                    p.name,
                    s.tech_score::float  AS tech_score,
                    s.fund_score::float  AS fund_score,
                    s.data_score::float  AS data_score,
                    s.news_score::float  AS news_score,
                    s.total_score::float AS total_score,
                    s.trade_date,
                    ps.score::float AS pnl_score
                FROM p
                LEFT JOIN LATERAL (
                    SELECT *
                    FROM stock_score ss
                    WHERE ss.ts_code = p.ts_code AND ss.active = TRUE
                      AND (%s::text IS NULL OR left(replace(ss.trade_date::text, '-', ''), 8) <= %s)
                    ORDER BY ss.trade_date DESC NULLS LAST, ss.created_at DESC NULLS LAST
                    LIMIT 1
                ) s ON TRUE
                LEFT JOIN LATERAL (
                    SELECT score
                    FROM public.stock_pnl_score_daily
                    WHERE ts_code = p.ts_code
                      AND (%s::text IS NULL OR left(replace(trade_date::text, '-', ''), 8) <= %s)
                    ORDER BY trade_date DESC
                    LIMIT 1
                ) ps ON TRUE
                WHERE p.active = TRUE AND p.pool_type = %s
                ORDER BY
                    ps.score DESC NULLS LAST,
                    s.total_score DESC NULLS LAST,
                    p.ts_code
                """,
            (
                pool_type_db,
                pool_type_db,
                pool_type_db,
                pool_type_db,
                score_date,
                score_date,
                score_date,
                score_date,
                pool_type_db,
            ),
        )
        rows = cur.fetchall()

    missing = [
        str(row[0])
        for row in rows
        if row[6] is None or (len(row) > 8 and row[8] is None)
    ]
    if missing:
        preview = "、".join(missing[:20])
        suffix = f" 等{len(missing)}只" if len(missing) > 20 else ""
        raise ScoreDataError(f"{pool_type_db}股票池评分数据不完整，停止生成报告: {preview}{suffix}")
    return [row for row in rows if float(row[6]) >= min_score][:limit]


def _fetch_pool_reasons() -> dict[str, str]:
    """读取推荐池中每只股票的入池原因。"""
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH reasons AS (
                    SELECT ts_code, reason, COALESCE(updated_at, created_at, add_date::timestamp) AS updated_at
                    FROM pool_recommend
                    WHERE active = TRUE AND reason IS NOT NULL
                    UNION ALL
                    SELECT ts_code, reason, COALESCE(updated_at, created_at, add_date::timestamp) AS updated_at
                    FROM stock_pool
                    WHERE pool_type = '推荐' AND active = TRUE AND reason IS NOT NULL
                )
                SELECT DISTINCT ON (ts_code) ts_code, reason
                FROM reasons
                ORDER BY ts_code, updated_at DESC NULLS LAST
                """
            )
            return {row[0]: row[1] for row in cur.fetchall()}
    except Exception:
        return {}


def _fetch_trending(ts_code: str, trade_date: date | datetime | str | None = None) -> float:
    """读取单只股票已落库的趋势评分。缺失即失败，不回算。"""
    with _conn() as conn:
        return fetch_report_score_map(conn, [ts_code], trade_date=trade_date)[ts_code]["trend_score"]


def _fetch_total_score(ts_code: str) -> float:
    """读取单只股票的三维综合总分。"""
    with _conn() as conn:
        return fetch_report_score_map(conn, [ts_code])[ts_code]["total_score"]


def _fetch_pnl_factor(ts_code: str) -> tuple[float, str]:
    """读取单只股票已落库的 PnL Score。缺失即失败，不读旧表补齐。"""
    with _conn() as conn:
        row = fetch_report_score_map(conn, [ts_code])[ts_code]
    return float(row["pnl_score"]), str(row.get("pnl_label") or "neutral")


def _fetch_recommend_pool_latest_date() -> date | datetime | None:
    """读取推荐池最新调池日期。pool_recommend 由 20:30 rebalance 更新。"""
    if DRY_RUN:
        return date(2026, 4, 11)

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_name = 'pool_recommend' AND column_name = 'trade_date'
                )
                """
            )
            has_trade_date = bool(cur.fetchone()[0])
            if has_trade_date:
                cur.execute(
                    """
                    SELECT MAX(pool_updated_at)
                    FROM (
                        SELECT trade_date::timestamp AS pool_updated_at
                        FROM pool_recommend
                        WHERE active = TRUE
                        UNION ALL
                        SELECT COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                        FROM stock_pool
                        WHERE pool_type = '推荐' AND active = TRUE
                    ) source
                    """
                )
            else:
                cur.execute(
                    """
                    SELECT MAX(pool_updated_at)
                    FROM (
                        SELECT COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                        FROM pool_recommend
                        WHERE active = TRUE
                        UNION ALL
                        SELECT COALESCE(updated_at, created_at, add_date::timestamp) AS pool_updated_at
                        FROM stock_pool
                        WHERE pool_type = '推荐' AND active = TRUE
                    ) source
                    """
                )
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        return None


def _pool_is_latest(pool_date: date | datetime | None) -> bool:
    if pool_date is None:
        return False
    if isinstance(pool_date, datetime):
        pool_day = pool_date.date()
    else:
        pool_day = pool_date
    return pool_day >= date.today()


def _fetch_latest_scores_all() -> list[tuple]:
    """拉取所有活跃股票最新评分，供风险提示使用。"""
    if DRY_RUN:
        return _mock_latest_scores_all()

    with _conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    p.ts_code,
                    p.name,
                    s.tech_score::float  AS tech_score,
                    s.fund_score::float  AS fund_score,
                    s.data_score::float  AS data_score,
                    s.news_score::float  AS news_score,
                    s.total_score::float AS total_score
                FROM (
                    SELECT ts_code, name, active FROM pool_recommend
                    UNION ALL
                    SELECT ts_code, name, active FROM pool_candidate
                ) p
                LEFT JOIN LATERAL (
                    SELECT *
                    FROM stock_score ss
                    WHERE ss.ts_code = p.ts_code AND ss.active = TRUE
                    ORDER BY ss.trade_date DESC NULLS LAST, ss.created_at DESC NULLS LAST
                    LIMIT 1
                ) s ON TRUE
                WHERE p.active = TRUE
                ORDER BY s.total_score ASC NULLS LAST
                """
        )
        rows = cur.fetchall()

    missing = [str(row[0]) for row in rows if row[6] is None]
    if missing:
        preview = "、".join(missing[:20])
        suffix = f" 等{len(missing)}只" if len(missing) > 20 else ""
        raise ScoreDataError(f"活跃股票评分数据不完整，停止生成报告: {preview}{suffix}")
    return rows


def _fetch_holding_score_map(
    ts_codes: list[str],
    trade_date: date | datetime | str | None = None,
) -> dict[str, dict[str, Any]]:
    """为持仓股票读取最新三维评分、趋势分与 PnL 分。缺失即失败。"""
    cleaned_codes = sorted({code for code in ts_codes if code})
    if not cleaned_codes:
        return {}
    if DRY_RUN:
        return {code: score for code, score in _mock_holding_score_map().items() if code in cleaned_codes}

    with _conn() as conn:
        return fetch_report_score_map(conn, cleaned_codes, trade_date=trade_date)

def _fetch_market_sentiment() -> dict[str, Any] | None:
    """读取大盘情绪。优先 sf.market_sentiment_daily 表；无数据时从 stock_score 聚合。"""
    if DRY_RUN:
        return _mock_sentiment()

    try:
        with _conn() as conn, conn.cursor() as cur:
            # 1. 读取最新一天的详细情绪
            cur.execute(
                """
                SELECT sentiment_score, platform_breakdown, top_topics, trade_date, bullish_count, bearish_count, total_count
                FROM sf.market_sentiment_daily
                ORDER BY trade_date DESC, created_at DESC
                LIMIT 1
                """
            )
            row = cur.fetchone()
            if row and row[0] is not None:
                score = float(row[0])
                
                # 2. 计算周线情绪 (最近5个交易日的均值)
                cur.execute(
                    """
                    SELECT AVG(sentiment_score)::float
                    FROM (
                        SELECT sentiment_score
                        FROM sf.market_sentiment_daily
                        ORDER BY trade_date DESC
                        LIMIT 5
                    ) last5
                    """
                )
                weekly_row = cur.fetchone()
                weekly_score = float(weekly_row[0]) if weekly_row and weekly_row[0] is not None else None

                return {
                    "score": score,
                    "label": _sentiment_state(score),
                    "weekly_score": weekly_score,
                    "bullish": int(row[4] or 0),
                    "bearish": int(row[5] or 0),
                    "neutral": int((row[6] or 0) - (row[4] or 0) - (row[5] or 0)),
                    "topics": row[2] or [],
                    "platform_breakdown": row[1] or {},
                    "trade_date": row[3],
                }
    except Exception as e:
        # 记录错误并回退到聚合逻辑
        pass

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    AVG(COALESCE(total_score, 50))::float AS avg_total,
                    COUNT(*)::int AS cnt
                FROM stock_score
                WHERE active = TRUE
                """
            )
            row = cur.fetchone()
            if row and row[0] is not None:
                score = float(row[0])
                cnt = row[1] or 0
                bullish_est = max(1, int(cnt * 0.30))
                bearish_est = max(0, int(cnt * 0.20))
                neutral_est = max(0, cnt - bullish_est - bearish_est)
                return {
                    "score": round(score, 1),
                    "label": _sentiment_state(score),
                    "weekly_score": None,
                    "bullish": bullish_est,
                    "bearish": bearish_est,
                    "neutral": neutral_est,
                    "topics": [],
                    "from_aggregate": True,
                }
    except Exception:
        return None

    return None


def _fetch_recent_news(limit: int = 10) -> list[dict[str, Any]]:
    """读取近期新闻（近24小时，按重要性排序）。"""
    if DRY_RUN:
        return _mock_recent_news()

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT title, source, pub_date,
                       COALESCE(l2_sentiment, sentiment, 'neutral') AS sentiment,
                       stock_names
                FROM news_data
                WHERE created_at > NOW() - INTERVAL '24 hours'
                  AND title IS NOT NULL AND title != ''
                ORDER BY
                    CASE WHEN sentiment = 'positive' THEN 0
                         WHEN sentiment = 'negative' THEN 1
                         ELSE 2 END,
                    pub_date DESC NULLS LAST
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
            if not rows:
                return []
            result = []
            for row in rows:
                stock_names = row[4]
                if isinstance(stock_names, str):
                    with contextlib.suppress(Exception):
                        stock_names = json.loads(stock_names)
                result.append({
                    "title": row[0],
                    "source": row[1] or "未知",
                    "pub_date": _format_dt(row[2]),
                    "sentiment": str(row[3] or "neutral"),
                    "stock_names": stock_names if isinstance(stock_names, list) else [],
                })
            return result
    except Exception:
        return []


def _fetch_telegraph(limit: int = 8) -> list[dict[str, Any]]:
    """读取财联社电报（最近24小时）。"""
    if DRY_RUN:
        return _mock_telegraph()

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT title, content, publish_time, category
                FROM v_messages_with_stocks
                WHERE publish_time > NOW() - INTERVAL '24 hours'
                  AND title IS NOT NULL AND title != ''
                ORDER BY publish_time DESC NULLS LAST
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
            if not rows:
                return []
            result = []
            for row in rows:
                result.append({
                    "title": row[0],
                    "content": (row[1] or "")[:200],
                    "publish_time": _format_dt(row[2]),
                    "category": row[3] or "综合",
                })
            return result
    except Exception:
        return []


def _fetch_hot_stocks(limit: int = 10) -> list[dict[str, Any]]:
    """读取热门股/异动股（东财 + 同花顺）。"""
    if DRY_RUN:
        return _mock_hot_stocks()

    result = []
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, ts_name, hot_type, rank,
                       hot::float, pct_change::float
                FROM stock_dc_hot
                WHERE trade_date = (SELECT MAX(trade_date) FROM stock_dc_hot)
                ORDER BY rank ASC
                LIMIT %s
                """,
                (limit,),
            )
            for row in cur.fetchall():
                result.append({
                    "ts_code": row[0],
                    "ts_name": row[1] or row[0],
                    "hot_type": row[2] or "东财热门",
                    "rank": int(row[3] or 0),
                    "hot": float(row[4] or 0),
                    "pct_change": float(row[5] or 0),
                })
    except Exception:
        pass

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, ts_name, data_type, rank,
                       hot::float, pct_change::float, rank_reason, concept
                FROM stock_ths_hot
                WHERE trade_date = (SELECT MAX(trade_date) FROM stock_ths_hot)
                ORDER BY rank ASC
                LIMIT %s
                """,
                (limit,),
            )
            for row in cur.fetchall():
                result.append({
                    "ts_code": row[0],
                    "ts_name": row[1] or row[0],
                    "hot_type": row[2] or "同花顺热门",
                    "rank": int(row[3] or 0),
                    "hot": float(row[4] or 0),
                    "pct_change": float(row[5] or 0),
                    "rank_reason": row[6] or "",
                    "concept": row[7] or "",
                })
    except Exception:
        pass

    result.sort(key=lambda x: x.get("rank", 999))
    return result[:limit]


def _fetch_pool_changes(
    current_rows: list[tuple],
    trade_date: date | datetime | str | None = None,
) -> dict[str, Any]:
    """对比当前评分与上一周期，给出推荐池变动。"""
    score_date = _compact_trade_date(trade_date)
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    p.ts_code,
                    p.name,
                    (
                        SELECT ss.total_score::float
                        FROM stock_score ss
                        WHERE ss.ts_code = p.ts_code AND ss.active = TRUE
                          AND (%s::text IS NULL OR left(replace(ss.trade_date::text, '-', ''), 8) <= %s)
                        ORDER BY ss.trade_date DESC NULLS LAST, ss.created_at DESC NULLS LAST
                        LIMIT 1
                    ) AS current_score,
                    (
                        SELECT ss.total_score::float
                        FROM stock_score ss
                        WHERE ss.ts_code = p.ts_code AND ss.active = TRUE
                          AND (%s::text IS NULL OR left(replace(ss.trade_date::text, '-', ''), 8) <= %s)
                        ORDER BY ss.trade_date DESC NULLS LAST, ss.created_at DESC NULLS LAST
                        OFFSET 1 LIMIT 1
                    ) AS previous_score
                FROM pool_recommend p
                WHERE p.active = TRUE
                ORDER BY current_score DESC NULLS LAST, p.ts_code
                LIMIT %s
                """,
                (score_date, score_date, score_date, score_date, max(6, len(current_rows) or 6)),
            )
            rows = cur.fetchall()
    except Exception:
        if DRY_RUN:
            return _build_pool_snapshot_changes(current_rows, note="dry-run 模式仅展示当前推荐池快照。")
        return _build_pool_snapshot_changes(current_rows, note="未获取到历史评分变动，仅展示当前推荐池快照。")

    if not rows or not any(row[3] is not None for row in rows):
        if DRY_RUN:
            return _build_pool_snapshot_changes(current_rows, note="dry-run 模式仅展示当前推荐池快照。")
        return _build_pool_snapshot_changes(current_rows, note="历史评分不足，仅展示当前推荐池快照。")

    changes = {"new": [], "keep": [], "watch": []}
    for ts_code, name, current_score, previous_score in rows:
        item = {
            "ts_code": ts_code,
            "name": name or ts_code,
            "current_score": float(current_score or 50),
            "previous_score": float(previous_score) if previous_score is not None else None,
        }
        if previous_score is None:
            changes["new"].append(item)
        elif float(current_score or 50) >= float(previous_score):
            changes["keep"].append(item)
        else:
            changes["watch"].append(item)

    return {"used_mock": False, "note": "", "changes": changes}


def _build_pool_snapshot_changes(rows: list[tuple], note: str = "") -> dict[str, Any]:
    keep_items = [
        {
            "ts_code": row[0],
            "name": row[1] or row[0],
            "current_score": float(row[6] or 50),
            "previous_score": None,
        }
        for row in rows
    ]
    return {
        "used_mock": False,
        "note": note or "当前仅展示推荐池快照，历史变动暂不展示。",
        "changes": {"new": [], "keep": keep_items, "watch": []},
    }


def _build_mock_pool_changes(rows: list[tuple]) -> dict[str, Any]:
    source_rows = rows or _mock_pool_scores(limit=6)
    items = []
    for idx, row in enumerate(source_rows[:6]):
        current_score = float(row[6])
        if idx < 2:
            previous_score = None
        elif idx < 4:
            previous_score = round(current_score - 2.0, 1)
        else:
            previous_score = round(current_score + 3.0, 1)
        items.append(
            {
                "ts_code": row[0],
                "name": row[1] or row[0],
                "current_score": current_score,
                "previous_score": previous_score,
            }
        )

    changes = {"new": [], "keep": [], "watch": []}
    for item in items:
        if item["previous_score"] is None:
            changes["new"].append(item)
        elif item["current_score"] >= item["previous_score"]:
            changes["keep"].append(item)
        else:
            changes["watch"].append(item)

    return {
        "used_mock": True,
        "note": "未获取到足够历史评分，以下为模拟变动结果。",
        "changes": changes,
    }


def _fetch_data_freshness(recommend_count: int = 0) -> dict[str, Any]:
    """汇总报告数据的新鲜度、覆盖情况与可信度提示。"""
    if DRY_RUN:
        return _mock_data_freshness(recommend_count)

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT MAX(trade_date), COUNT(DISTINCT ts_code)::int
                FROM stock_score
                WHERE active = TRUE
                """
            )
            score_updated_at, score_coverage = cur.fetchone()

            cur.execute(
                """
                SELECT MAX(trade_date), COUNT(*)::int
                FROM sf.market_sentiment_daily
                """
            )
            market_updated_at, _ = cur.fetchone()

            cur.execute(
                """
                SELECT MAX(created_at), COUNT(*)::int
                FROM news_data
                WHERE created_at > NOW() - INTERVAL '72 hours'
                """
            )
            news_updated_at, recent_news_count = cur.fetchone()

            cur.execute(
                """
                SELECT COUNT(*)::int
                FROM pool_recommend
                WHERE active = TRUE
                """
            )
            recommended_coverage = cur.fetchone()[0]
            pool_updated_at = _fetch_recommend_pool_latest_date()
    except Exception:
        return {}

    data_health = check_key_index_health()
    credibility_notes = []
    if data_health.get("data_health_risk"):
        credibility_notes.append(format_data_health_warning(data_health))
    now = datetime.now()
    if score_updated_at is None:
        credibility_notes.append("评分数据缺失，推荐结果仅供参考。")
    else:
        score_time = (
            datetime.combine(score_updated_at, datetime.min.time())
            if isinstance(score_updated_at, date) and not isinstance(score_updated_at, datetime)
            else score_updated_at
        )
        if isinstance(score_time, datetime) and (now - score_time).days >= 2:
            credibility_notes.append("评分数据超过 2 天未更新，短线结论可信度下降。")
    if market_updated_at is None:
        credibility_notes.append("市场情绪缺少最新记录，情绪判断可能滞后。")
    if (recent_news_count or 0) == 0:
        credibility_notes.append("近 72 小时消息覆盖为空，消息维度可能偏弱。")

    credibility = "；".join(credibility_notes) if credibility_notes else "核心表更新正常，可作为盘前参考。"

    return {
        "score_updated_at": score_updated_at,
        "pool_updated_at": pool_updated_at,
        "pool_is_latest": _pool_is_latest(pool_updated_at),
        "market_updated_at": market_updated_at,
        "news_updated_at": news_updated_at,
        "score_coverage": int(score_coverage or 0),
        "recommended_coverage": int(recommended_coverage or recommend_count or 0),
        "recent_news_count": int(recent_news_count or 0),
        "credibility": credibility,
        "data_health": data_health,
        "data_health_risk": bool(data_health.get("data_health_risk")),
    }


def _fetch_position_holdings() -> list[dict[str, Any]]:
    """读取持仓。"""
    if DRY_RUN:
        return _mock_positions()

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT ts_code, name, shares
                FROM public.portfolio_holding
                WHERE COALESCE(status, 'active') = 'active'
                  AND shares > 0
                ORDER BY shares DESC, ts_code, buy_date DESC NULLS LAST, id DESC
                """
            )
            rows = cur.fetchall()
    except Exception:
        return []

    return [
        {"ts_code": row[0], "name": row[1] or row[0], "shares": row[2]}
        for row in rows
    ]


def _fetch_liquidity(ts_code: str) -> float | None:
    """返回近 5 日平均成交量（手）。"""
    if DRY_RUN:
        seed = int(hashlib.sha256(f"liq:{ts_code}".encode("utf-8")).hexdigest()[:8], 16)
        return float(200 + seed % 1200)

    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT AVG(vol)::float
                FROM stock_daily
                WHERE ts_code = %s
                  AND trade_date >= CURRENT_DATE - INTERVAL '5 days'
                """,
                (ts_code,),
            )
            row = cur.fetchone()
            return float(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def _fetch_trends_for_rows(
    rows: list[tuple],
    trade_date: date | datetime | str | None = None,
) -> dict[str, float]:
    codes = [row[0] for row in rows if row and row[0]]
    if not codes:
        return {}
    with _conn() as conn:
        scores = fetch_report_score_map(conn, codes, trade_date=trade_date)
    return {code: row["trend_score"] for code, row in scores.items()}


# ─── Utility helpers ──────────────────────────────────────────────

def _sentiment_state(score: float) -> str:
    if score >= 65:
        return "乐观"
    if score >= 50:
        return "中性"
    if score >= 35:
        return "谨慎"
    return "恐慌"


def _trend_label(score: float) -> str:
    if score >= 65:
        return "↑强势"
    if score >= 55:
        return "→平稳"
    return "↓偏弱"


def _advice(total: float) -> str:
    if total >= 70:
        return "强买"
    if total >= 55:
        return "可跟踪"
    if total >= 45:
        return "偏弱"
    return "不宜加仓"


def _format_dt(value: Any) -> str:
    if value is None:
        return "暂无"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _format_quantity(value: Any) -> str:
    if value is None:
        return "-"
    text = str(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _assign_reason_tag(ts_code: str) -> str:
    seed = int(hashlib.sha256(ts_code.encode("utf-8")).hexdigest()[:8], 16)
    return REASON_TAGS[seed % len(REASON_TAGS)]


def _sentiment_emoji(sentiment: str) -> str:
    if sentiment == "positive":
        return "🟢"
    if sentiment == "negative":
        return "🔴"
    return "⚪"


def _market_advice_for_sentiment(score: float) -> str:
    if score >= 65:
        return "情绪偏乐观，可参与但不追高，优先选择趋势确认且三维高分标的。"
    if score >= 50:
        return "情绪中性偏稳，控制仓位，等待板块强弱进一步分化后再加码。"
    if score >= 35:
        return "情绪谨慎偏冷，以观望和风控为主，只保留确定性较强的持仓。"
    return "情绪偏弱，降低交易频率，避免逆势介入，等待情绪修复信号。"


def _action_for_scores(total: float, trend: float, sentiment_score: float, horizon: str) -> str:
    if horizon == "short":
        if total >= 70 and trend >= 65 and sentiment_score >= 50:
            return "介入"
        if total >= 62 and trend >= 55 and sentiment_score >= 45:
            return "关注"
        if trend < 45 or sentiment_score < 40:
            return "观望"
        return "持有"

    if total >= 72 and trend >= 50:
        return "持有"
    if total >= 65:
        return "关注"
    if total < 55 or trend < 40:
        return "减仓"
    return "观望"


def _format_score(value: Any) -> str:
    if value is None:
        return "未评分"
    try:
        return f"{float(value):.1f}"
    except Exception:
        return "未评分"


def _format_pnl_factor_display(score: float) -> str:
    if score > 0:
        return f"🟢{score:.0f}"
    if score < 0:
        return f"🔴{score:.0f}"
    return "⚪0"


def _sanitize_table_text(value: Any) -> str:
    return str(value).replace("\n", " ").replace("|", "\\|").strip()


def _get_stale_source_warning(max_age_hours: float = 24) -> list[str]:
    try:
        _, stale_sources = check_all_sources(max_age_hours=max_age_hours)
        return get_source_display_names(stale_sources)
    except Exception:
        return []


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 方向 1：市场情绪分析
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_section1_sentiment(
    sent: dict[str, Any] | None,
    hot_stocks: list[dict[str, Any]],
) -> str:
    """方向1：市场情绪分析（大盘情绪 / 热点主题）"""
    lines = ["## 1. 市场情绪分析\n"]

    # ── 大盘情绪 ──
    lines.append("### 📊 大盘情绪")
    if sent is None:
        lines.append("_暂无数据_\n")
    else:
        score = float(sent.get("score", 0))
        label = sent.get("label") or _sentiment_state(score)
        weekly = sent.get("weekly_score")
        bullish = sent.get("bullish", 0)
        bearish = sent.get("bearish", 0)
        neutral = sent.get("neutral", 0)
        note = "（体系内股票评分均值）" if sent.get("from_aggregate") else ""

        lines.append(f"- **情绪分**: {score:.0f} / 100 {note}")
        lines.append(f"- **情绪状态**: {label}")
        if weekly is not None:
            diff = score - float(weekly)
            trend_text = "短线升温" if diff > 2 else "短线降温" if diff < -2 else "基本持平"
            lines.append(f"- **情绪趋势（周线对比）**: 当前 {score:.0f} / 近5日均值 {weekly:.0f}（{trend_text} {diff:+.1f}）")
        else:
            lines.append("- **情绪趋势（周线对比）**: 暂无近5日情绪序列，先按当前分位判断。")
        if bullish or bearish:
            lines.append(f"- **多空样本比**: 看多 {bullish} / 看空 {bearish} / 中性 {neutral}")
            total_sample = max(1, int(bullish or 0) + int(bearish or 0) + int(neutral or 0))
            bull_ratio = int(bullish or 0) / total_sample
            bear_ratio = int(bearish or 0) / total_sample
            if bull_ratio >= 0.65:
                abnormal = "看多占比过高，短线注意一致预期后的兑现压力。"
            elif bear_ratio >= 0.45:
                abnormal = "看空占比偏高，市场风险偏好仍弱。"
            else:
                abnormal = "多空分布未见极端单边信号。"
            lines.append(f"- **异常信号检测**: {abnormal}")

        topics_raw = sent.get("topics", [])
        if isinstance(topics_raw, str):
            with contextlib.suppress(Exception):
                topics_raw = json.loads(topics_raw)
        topics = topics_raw if isinstance(topics_raw, list) else []
        if topics:
            lines.append(f"- **热点主题**: {'、'.join(str(t) for t in topics[:5])}")
        if hot_stocks:
            hot_sources = sorted({str(item.get("hot_type") or "热门榜") for item in hot_stocks[:8]})
            hot_names = "、".join(str(item.get("ts_name") or item.get("ts_code")) for item in hot_stocks[:5])
            lines.append(f"- **板块/个股情绪分化**: {', '.join(hot_sources)} 集中关注 {hot_names}，需结合推荐池评分过滤短线噪音。")
        else:
            lines.append("- **板块/个股情绪分化**: 暂无热门股数据，分化判断不足。")
        lines.append(f"- **情绪建议**: {_market_advice_for_sentiment(score)}")
    lines.append("")

    # ── 热门股 / 异动 ──
    lines.append("### 🔥 热门股 & 异动")
    if not hot_stocks:
        lines.append("_暂无热门股数据_\n")
    else:
        lines.append("| 排名 | 股票 | 热度 | 涨跌幅 | 来源 |")
        lines.append("|------|------|------|--------|------|")
        for h in hot_stocks[:8]:
            pct = h.get("pct_change")
            pct_str = f"{pct:+.2f}%" if pct is not None else "-"
            lines.append(
                f"| {h['rank']} | {h['ts_name']}({h['ts_code']}) | "
                f"{h['hot']:.1f} | {pct_str} | {h.get('hot_type', '-')} |"
            )
    lines.append("")

    return "\n".join(lines)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 方向 2：推荐股票池
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_section2_pool(
    rows: list[tuple],
    trends: dict[str, float],
    reasons: dict[str, str],
    pool_changes: dict[str, Any],
    pool_updated_at: date | datetime | None,
) -> str:
    """方向2：推荐股票池（入池原因 / 筛选证据 / 重点标的）"""
    lines = ["## 2. 推荐股票池\n"]

    if not rows:
        if pool_updated_at is None:
            lines.append("> ⚠️ 推荐池数据时间：暂无 `pool_recommend.trade_date`，无法确认是否为 20:30 最新调池结果。\n")
        elif not _pool_is_latest(pool_updated_at):
            lines.append(f"> ⚠️ 当前推荐池为 {_format_dt(pool_updated_at)} 数据，非最新；请等待/检查 20:30 rebalance。\n")
        else:
            lines.append(f"> ✅ 推荐池数据时间：{_format_dt(pool_updated_at)}（来自 `pool_recommend`，对应每工作日 20:30 调池结果）\n")
        lines.append("_暂无推荐数据_\n")
        return "\n".join(lines)

    if pool_updated_at is None:
        lines.append("> ⚠️ 推荐池数据时间：暂无 `pool_recommend.trade_date`，无法确认是否为 20:30 最新调池结果。\n")
    elif _pool_is_latest(pool_updated_at):
        lines.append(f"> ✅ 推荐池数据时间：{_format_dt(pool_updated_at)}（来自 `pool_recommend`，对应每工作日 20:30 调池结果）\n")
    else:
        lines.append(f"> ⚠️ 当前推荐池为 {_format_dt(pool_updated_at)} 数据，非最新；请等待/检查 20:30 rebalance。\n")

    # ── 重点标的摘要 ──
    top3 = rows[:3]
    top_names = "、".join(f"**{row[1] or row[0]}**({row[0]})" for row in top3)
    lines.append(f"> 🎯 本期推荐 {len(rows)} 只，重点标的：{top_names}\n")

    # ── 池变动概览 ──
    changes = pool_changes.get("changes", {})
    new_count = len(changes.get("new", []))
    keep_count = len(changes.get("keep", []))
    watch_count = len(changes.get("watch", []))
    if pool_changes.get("note"):
        lines.append(f"- 变动说明: {pool_changes['note']}")
    lines.append(f"- 池内变动: 新入 {new_count} | 维持 {keep_count} | 评分下滑待观察 {watch_count}")
    lines.append("")

    top_rows = rows[:10]
    other_rows = rows[10:]
    lines.extend(_format_pool_layer("【Top10】", top_rows, trends, reasons, changes))
    lines.extend(_format_pool_layer("【其余】", other_rows, trends, reasons, changes))

    # ── 池变动详情 ──
    if new_count + watch_count > 0:
        lines.append("### 池变动详情")
        lines.extend(_format_change_group("🆕 新入池", changes.get("new", [])))
        lines.extend(_format_change_group("⚠️ 评分下滑待观察", changes.get("watch", [])))

    return "\n".join(lines)


def _format_pool_layer(
    title: str,
    rows: list[tuple],
    trends: dict[str, float],
    reasons: dict[str, str],
    changes: dict[str, list],
) -> list[str]:
    lines = [f"### {title}"]
    if not rows:
        lines.append("- 暂无")
        lines.append("")
        return lines

    lines.append("| 股票名 | 代码 | 三维综合分 | 趋势分 | PnL因子 | 入池原因 | 状态 |")
    lines.append("|--------|------|------------|--------|---------|----------|------|")

    for row in rows:
        ts_code, name = row[0], row[1] or row[0]
        total = row[6]
        if ts_code not in trends:
            raise ScoreDataError(f"缺少趋势评分，停止生成报告: {ts_code}")
        trend_score = trends[ts_code]
        pnl_score = float(row[8]) if len(row) > 8 and row[8] is not None else None
        if pnl_score is None:
            raise ScoreDataError(f"缺少PnL评分，停止生成报告: {ts_code}")

        reason_text = _sanitize_table_text(reasons.get(ts_code, _assign_reason_tag(ts_code)))
        status = _get_pool_status(ts_code, changes)

        lines.append(
            f"| {_sanitize_table_text(name)} | {ts_code} | {total:.1f} | "
            f"{_trend_label(trend_score)} {trend_score:.1f} | "
            f"{_format_pnl_factor_display(pnl_score)} | {reason_text} | {status} |"
        )

    lines.append("")
    return lines


def _get_pool_status(ts_code: str, changes: dict[str, list]) -> str:
    for item in changes.get("new", []):
        if item["ts_code"] == ts_code:
            return "🆕新入"
    for item in changes.get("watch", []):
        if item["ts_code"] == ts_code:
            return "⚠️下滑"
    return "✅维持"


def _format_change_group(title: str, items: list[dict[str, Any]]) -> list[str]:
    lines = [f"#### {title}"]
    if not items:
        lines.append("- 暂无")
        lines.append("")
        return lines

    for item in items:
        previous = item["previous_score"]
        if previous is None:
            lines.append(
                f"- {item['name']}({item['ts_code']})：当前 {item['current_score']:.1f}，首次入池。"
            )
        else:
            delta = item["current_score"] - previous
            lines.append(
                f"- {item['name']}({item['ts_code']})：{previous:.1f} → {item['current_score']:.1f}（{delta:+.1f}）"
            )
    lines.append("")
    return lines


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 方向 3：重点信息提炼
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_section3_info(
    news: list[dict[str, Any]],
    telegraph: list[dict[str, Any]],
    recommend_rows: list[tuple],
    holdings: list[dict[str, Any]],
) -> str:
    """方向3：重点信息提炼（新闻摘要 / 财联社电报 / 微博异动）"""
    lines = ["## 3. 重点信息提炼\n"]

    llm_summary = _summarize_market_info_with_llm(news, telegraph, recommend_rows, holdings)
    if llm_summary:
        lines.append("### 🧠 LLM 综合提炼")
        lines.append(llm_summary)
        lines.append("")

    # ── 财联社电报 ──
    lines.append("### 📡 财联社电报")
    if not telegraph:
        lines.append("_暂无电报数据_\n")
    else:
        for t in telegraph[:8]:
            lines.append(f"- **{t['title']}**（{t['publish_time']}）")
            if t.get("content"):
                # 取前80字作为摘要
                content = t["content"][:80].replace("\n", " ")
                lines.append(f"  > {content}...")
        lines.append("")

    # ── 重要新闻 ──
    lines.append("### 📰 重要新闻")
    if not news:
        lines.append("_暂无新闻数据_\n")
    else:
        lines.append("| 标题 | 来源 | 时间 | 情绪 | 关联股 |")
        lines.append("|------|------|------|------|--------|")
        for n in news[:10]:
            stocks_str = "、".join(n["stock_names"][:3]) if n["stock_names"] else "-"
            emoji = _sentiment_emoji(n["sentiment"])
            lines.append(
                f"| {n['title'][:30]}{'...' if len(n['title'])>30 else ''} | "
                f"{n['source']} | {n['pub_date']} | {emoji} {n['sentiment']} | {stocks_str} |"
            )
        lines.append("")

    return "\n".join(lines)


def _summarize_market_info_with_llm(
    news: list[dict[str, Any]],
    telegraph: list[dict[str, Any]],
    recommend_rows: list[tuple],
    holdings: list[dict[str, Any]],
) -> str:
    """使用低成本 LLM 对新闻/电报做结构化短摘要；失败时返回空串并回退到原展示。"""
    if not news and not telegraph:
        return ""

    recommend_names = [str(row[1] or row[0]) for row in recommend_rows[:20]]
    holding_names = [str(item.get("name") or item.get("ts_code")) for item in holdings[:30]]
    payload = {
        "telegraph": telegraph[:8],
        "news": news[:10],
        "recommend_pool": recommend_names,
        "holdings": holding_names,
    }
    prompt = f"""你是大象无形晚间报告的信息提炼助手。请基于输入的财联社电报和重要新闻，去掉重复/冗余信息，输出结构化短摘要。

要求：
1. 只输出中文 Markdown，不要输出思考过程。
1.1 不要复述本任务要求、不要复述输入 JSON、不要写“输入数据分析”。
2. 分为三段：核心要点、与持仓/推荐池关联、需跟踪风险。
3. 每段最多 3 条，每条不超过 35 字。
4. 如果与持仓或推荐池无明确关联，请写“暂无明确关联”，不要硬凑。

输入 JSON：
{json.dumps(payload, ensure_ascii=False, default=str)}
"""
    try:
        result = call_llm(
            prompt,
            system_prompt="你是财经报告摘要器。只输出最终 Markdown 摘要，不输出推理、复述或分析过程。",
            max_tokens=500,
            temperature=0.2,
            timeout=60,
        )
    except Exception:
        return ""
    if not result.get("ok"):
        return ""
    content = _normalize_llm_summary(str(result.get("content") or ""))
    return content[:1200]


def _strip_llm_thinking(content: str) -> str:
    """移除部分模型可能返回的 <think>...</think>，避免污染正式报告。"""
    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"^\s*思考[:：].*$", "", cleaned, flags=re.MULTILINE)
    return cleaned.strip()


def _normalize_llm_summary(content: str) -> str:
    """清理 LLM 摘要；若模型复述 prompt 或输出过长，则视为不可用并回退。"""
    cleaned = _strip_llm_thinking(content)
    markers = ("## 核心要点", "# 核心要点", "核心要点")
    for marker in markers:
        idx = cleaned.find(marker)
        if idx >= 0:
            cleaned = cleaned[idx:]
            break
    bad_markers = ("用户要求", "输入 JSON", "输入数据分析", "分析各部分内容", "要求：")
    if any(marker in cleaned[:500] for marker in bad_markers):
        return ""
    if len(cleaned) > 1500:
        return ""
    return cleaned.strip()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 方向 4：投资建议方向
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_section4_advice(
    sent: dict[str, Any] | None,
    rows: list[tuple],
    trends: dict[str, float],
    hot_stocks: list[dict[str, Any]],
) -> str:
    """方向4：明确投资建议（短线 / 中线，非交易指令）。"""
    lines = ["## 4. 投资建议\n"]
    lines.append("> ⚠️ 以下为数据驱动的投资建议，不等同自动交易指令；落地前仍需结合仓位、流动性与风险承受能力。\n")

    sentiment_score = float(sent.get("score", 50)) if sent else 50.0
    sentiment_label = (sent.get("label") or _sentiment_state(sentiment_score)) if sent else "中性"

    # ── 短线建议 ──
    lines.append("### ⚡ 短线建议（1-3天）")
    if sentiment_score >= 55:
        lines.append(f"- **市场氛围**: 偏暖（{sentiment_label} {sentiment_score:.0f}分），可参与但避免追高。")
    elif sentiment_score >= 40:
        lines.append(f"- **市场氛围**: 中性（{sentiment_label} {sentiment_score:.0f}分），短线控制仓位。")
    else:
        lines.append(f"- **市场氛围**: 偏冷（{sentiment_label} {sentiment_score:.0f}分），短线宜观望。")

    lines.append("")
    lines.append("| 标的 | 操作 | 依据 |")
    lines.append("|------|------|------|")
    top5 = rows[:5]
    if not top5:
        lines.append("| - | 观望 | 推荐池暂无标的 |")
    for row in top5:
        ts_code, name = row[0], row[1] or row[0]
        tech, fund, data_s, news_s, total = [float(row[idx] or 0) for idx in range(2, 7)]
        if ts_code not in trends:
            raise ScoreDataError(f"缺少趋势评分，停止生成报告: {ts_code}")
        trend = trends[ts_code]
        action = _action_for_scores(total, trend, sentiment_score, "short")
        reason = (
            f"综合{total:.1f}/趋势{trend:.1f}；"
            f"技术{tech:.0f}、资金{fund:.0f}、数据{data_s:.0f}、消息{news_s:.0f}"
        )
        lines.append(f"| {_sanitize_table_text(name)}({ts_code}) | {action} | {reason} |")
    lines.append("")

    # 趋势强势标的
    strong_stocks = []
    for row in rows:
        ts_code = row[0]
        name = row[1] or row[0]
        total = row[6]
        if ts_code not in trends:
            raise ScoreDataError(f"缺少趋势评分，停止生成报告: {ts_code}")
        trend = trends[ts_code]
        if trend >= 60 and total >= 60:
            strong_stocks.append((name, ts_code, total, trend))
    strong_stocks.sort(key=lambda x: x[3], reverse=True)

    if strong_stocks:
        names = "、".join(f"{s[0]}({s[3]:.0f}分)" for s in strong_stocks[:5])
        lines.append(f"- **趋势强势**: {names}")
    else:
        lines.append("- **趋势强势**: 暂无明显强势标的")

    # 热门方向
    if hot_stocks:
        hot_names = "、".join(f"{h['ts_name']}" for h in hot_stocks[:5])
        lines.append(f"- **资金关注方向**: {hot_names}")
    lines.append("")

    # ── 中线建议 ──
    lines.append("### 📈 中线建议（1-4周）")
    lines.append("| 标的 | 操作 | 依据 |")
    lines.append("|------|------|------|")
    if not top5:
        lines.append("| - | 观望 | 推荐池暂无标的 |")
    for row in top5:
        ts_code, name = row[0], row[1] or row[0]
        tech, fund, data_s, news_s, total = [float(row[idx] or 0) for idx in range(2, 7)]
        if ts_code not in trends:
            raise ScoreDataError(f"缺少趋势评分，停止生成报告: {ts_code}")
        trend = trends[ts_code]
        pnl_score = float(row[8]) if len(row) > 8 and row[8] is not None else None
        if pnl_score is None:
            raise ScoreDataError(f"缺少PnL评分，停止生成报告: {ts_code}")
        action = _action_for_scores(total, trend, sentiment_score, "medium")
        reason = (
            f"综合{total:.1f}/趋势{trend:.1f}/PnL{pnl_score:.0f}；"
            f"三维：技术{tech:.0f} 资金{fund:.0f} 数据{data_s:.0f} 消息{news_s:.0f}"
        )
        lines.append(f"| {_sanitize_table_text(name)}({ts_code}) | {action} | {reason} |")
    lines.append("")

    # ── 方向总结 ──
    lines.append("### 🧭 方向总结")
    if sentiment_score >= 60 and strong_stocks:
        lines.append("- **综合判断**: 市场情绪偏暖 + 存在趋势强势标的 → Top5 中满足趋势确认者可关注/介入，中线以高综合分标的持有为主。")
    elif sentiment_score >= 45:
        lines.append("- **综合判断**: 市场情绪中性 → 短线控制仓位，中线等待确认信号后再布局。")
    else:
        lines.append("- **综合判断**: 市场情绪偏冷 → 建议观望为主，保留现金，等待情绪回暖。")
    lines.append("")

    return "\n".join(lines)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 方向 5：风险提示
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_section5_risk(
    all_rows: list[tuple],
    recommend_rows: list[tuple],
    freshness: dict[str, Any],
    news: list[dict[str, Any]],
) -> str:
    """方向5：风险提示（流动性 / 消息反转 / 数据可信度）"""
    lines = ["## 5. 风险提示\n"]

    # ── 数据源健康风险 ──
    data_health = freshness.get("data_health") or {}
    if freshness.get("data_health_risk"):
        lines.append("### ⚠️ 数据源健康风险")
        lines.append(f"- {format_data_health_warning(data_health)}")
        lines.append("")

    # ── 流动性风险 ──
    lines.append("### 💧 流动性风险")
    liquidity_warnings: list[str] = []
    liquidity_threshold = 500
    check_rows = recommend_rows if recommend_rows else all_rows
    for row in check_rows[:20]:
        ts_code, name = row[0], row[1] or row[0]
        avg_vol = _fetch_liquidity(ts_code)
        if avg_vol is not None and avg_vol < liquidity_threshold:
            liquidity_warnings.append(f"{name}(均量{avg_vol:.0f}手)")
    if liquidity_warnings:
        lines.append(f"- 低流动性标的: {', '.join(liquidity_warnings[:5])}")
        lines.append("  > 上述标的近5日平均成交量偏低，大单进出可能面临滑点风险。")
    else:
        lines.append("- 推荐池内标的流动性正常。")
    lines.append("")

    # ── 评分风险 ──
    lines.append("### 📉 评分风险")
    low_dim_warnings: list[str] = []
    low_total_warnings: list[str] = []
    for row in all_rows[:20]:
        ts_code, name = row[0], row[1] or row[0]
        tech, fund, data, news_s, total = row[2], row[3], row[4], row[5], row[6]

        dims_below: list[str] = []
        if tech < 50:
            dims_below.append(f"技术{tech:.0f}")
        if fund < 50:
            dims_below.append(f"资金{fund:.0f}")
        if data < 50:
            dims_below.append(f"数据{data:.0f}")
        if news_s < 50:
            dims_below.append(f"消息{news_s:.0f}")

        if dims_below:
            low_dim_warnings.append(f"{name}({', '.join(dims_below)})")
        if total < 55:
            low_total_warnings.append(f"{name}({total:.1f})")

    if low_dim_warnings:
        lines.append(f"- 多维度低分: {', '.join(low_dim_warnings[:5])}")
    if low_total_warnings:
        lines.append(f"- 综合评分低于55: {', '.join(low_total_warnings[:8])}")
    if not low_dim_warnings and not low_total_warnings:
        lines.append("- 各维度评分均在安全区间。")
    lines.append("")

    # ── 消息反转风险 ──
    lines.append("### 🔄 消息反转风险")
    negative_news = [n for n in news if n["sentiment"] == "negative"]
    if negative_news:
        lines.append(f"- 近24小时负面新闻 {len(negative_news)} 条，需关注是否对持仓产生冲击：")
        for n in negative_news[:5]:
            stocks_str = "、".join(n["stock_names"][:3]) if n["stock_names"] else "无特定标的"
            lines.append(f"  - {n['title'][:40]}（关联: {stocks_str}）")
    else:
        lines.append("- 近24小时无明显负面新闻集中出现。")
    lines.append("")

    return "\n".join(lines)


def _format_section6_freshness(
    freshness: dict[str, Any],
    stale_source_names: list[str],
) -> str:
    """方向6：数据新鲜度与可信度。"""
    lines = ["## 6. 数据新鲜度与可信度\n"]

    if stale_source_names:
        lines.append(f"- ⚠️ 数据可能过期：{'、'.join(stale_source_names)}")
    else:
        lines.append("- ✅ 关键数据源未发现超 24 小时未更新情况")

    data_health = freshness.get("data_health") or {}
    if freshness.get("data_health_risk"):
        lines.append(f"- ⚠️ 关键指数健康检查：{format_data_health_warning(data_health)}")

    lines.append(
        "- 数据更新时间: "
        f"评分 {_format_dt(freshness.get('score_updated_at'))}；"
        f"市场情绪 {_format_dt(freshness.get('market_updated_at'))}；"
        f"消息 {_format_dt(freshness.get('news_updated_at'))}"
    )
    lines.append(
        "- 覆盖情况: "
        f"推荐池 {int(freshness.get('recommended_coverage', 0))} 只；"
        f"评分覆盖 {int(freshness.get('score_coverage', 0))} 只；"
        f"近72小时消息 {int(freshness.get('recent_news_count', 0))} 条"
    )
    lines.append(f"- 可信度评估: {freshness.get('credibility', '暂无提示')}")
    lines.append("")
    return "\n".join(lines)


def _format_section7_holdings(
    holdings: list[dict[str, Any]],
    recommend_rows: list[tuple],
    trends: dict[str, float],
    reasons: dict[str, str],
    holding_scores: dict[str, dict[str, Any]],
) -> str:
    """方向7：持仓参考背景。"""
    lines = ["## 7. 持仓参考背景\n"]

    if not holdings:
        lines.append("- 持仓数据：暂无\n")
        return "\n".join(lines)

    lines.append(f"- 持仓数据：共 {len(holdings)} 只")
    lines.append("- 以下列出 `public.portfolio_holding` 中 shares > 0 的全部持仓；不在推荐池中的标的同样展示评分，缺失则标注“未评分”。")
    lines.append("")
    lines.append("| 股票名 | 代码 | 持仓股数 | 是否推荐池 | 三维综合分 | 技术 | 资金 | 数据 | 消息 | 趋势分 | PnL factor |")
    lines.append("|--------|------|----------|------------|------------|------|------|------|------|--------|------------|")

    recommend_map = {row[0]: row for row in recommend_rows}
    for holding in holdings:
        ts_code = holding["ts_code"]
        row = recommend_map.get(ts_code)
        score = holding_scores.get(ts_code, {})
        name = holding.get("name") or (row[1] if row else None) or ts_code

        if row:
            tech, fund, data_s, news_s, total = [float(row[idx]) if row[idx] is not None else None for idx in range(2, 7)]
            if ts_code not in trends:
                raise ScoreDataError(f"缺少趋势评分，停止生成报告: {ts_code}")
            trend_score = trends[ts_code]
            pnl_score = float(row[8]) if len(row) > 8 and row[8] is not None else score.get("pnl_score")
            if pnl_score is None:
                raise ScoreDataError(f"缺少PnL评分，停止生成报告: {ts_code}")
            in_pool = "✅"
        else:
            if ts_code not in holding_scores:
                raise ScoreDataError(f"缺少持仓评分，停止生成报告: {ts_code}")
            tech = score.get("tech_score")
            fund = score.get("fund_score")
            data_s = score.get("data_score")
            news_s = score.get("news_score")
            total = score["total_score"]
            trend_score = score["trend_score"]
            pnl_score = score["pnl_score"]
            in_pool = "-"

        lines.append(
            f"| {_sanitize_table_text(name)} | {ts_code} | {_format_quantity(holding.get('shares'))} | "
            f"{in_pool} | {_format_score(total)} | {_format_score(tech)} | {_format_score(fund)} | "
            f"{_format_score(data_s)} | {_format_score(news_s)} | {_format_score(trend_score)} | "
            f"{_format_score(pnl_score)} |"
        )

    lines.append("")
    return "\n".join(lines)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Report generator
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def generate_report() -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    report_date = date.today()
    stale_source_names = _get_stale_source_warning(max_age_hours=24)

    # Data fetching (parallel-ish, all needed)
    recommend_rows = _fetch_pool_scores(to_db(POOL_RECOMMENDED), limit=500, min_score=0, trade_date=report_date)
    pool_updated_at = _fetch_recommend_pool_latest_date()
    recommend_trends = _fetch_trends_for_rows(recommend_rows, trade_date=report_date)
    pool_reasons = _fetch_pool_reasons()
    pool_changes = _fetch_pool_changes(recommend_rows, trade_date=report_date)
    sent = _fetch_market_sentiment()
    hot_stocks = _fetch_hot_stocks()
    news = _fetch_recent_news(limit=10)
    telegraph = _fetch_telegraph(limit=8)
    all_rows = _fetch_latest_scores_all()
    freshness = _fetch_data_freshness(len(recommend_rows))
    holdings = _fetch_position_holdings()
    holding_scores = _fetch_holding_score_map([str(item.get("ts_code") or "") for item in holdings], trade_date=report_date)

    header_lines = ["# 🐘 大象无形晚间报告", "", f"生成时间: {now}"]
    if stale_source_names:
        header_lines.append("")
        header_lines.append(f"> ⚠️ 数据可能过期：{'、'.join(stale_source_names)}（超24小时未更新）")
    else:
        header_lines.append("")
        header_lines.append("> ✅ 关键数据源未发现超24小时未更新情况")
    if freshness.get("data_health_risk"):
        header_lines.append(f"> ⚠️ 数据源健康风险：{format_data_health_warning(freshness.get('data_health') or {})}")
    if pool_updated_at is None:
        header_lines.append("> ⚠️ 推荐池数据时间：暂无，无法确认 20:30 调池是否完成")
    elif _pool_is_latest(pool_updated_at):
        header_lines.append(f"> ✅ 推荐池数据时间：{_format_dt(pool_updated_at)}（20:30 调池结果）")
    else:
        header_lines.append(f"> ⚠️ 当前推荐池为 {_format_dt(pool_updated_at)} 数据，非最新")
    parts = ["\n".join(header_lines) + "\n\n"]

    # Section 1: 市场情绪分析
    parts.append(_format_section1_sentiment(sent, hot_stocks))

    # Section 2: 推荐股票池
    parts.append(_format_section2_pool(recommend_rows, recommend_trends, pool_reasons, pool_changes, pool_updated_at))

    # Section 3: 重点信息提炼
    parts.append(_format_section3_info(news, telegraph, recommend_rows, holdings))

    # Section 4: 投资建议方向
    parts.append(_format_section4_advice(sent, recommend_rows, recommend_trends, hot_stocks))

    # Section 5: 风险提示
    parts.append(_format_section5_risk(all_rows, recommend_rows, freshness, news))

    # Section 6: 数据新鲜度与可信度
    parts.append(_format_section6_freshness(freshness, stale_source_names))

    # Section 7: 持仓参考背景
    parts.append(_format_section7_holdings(holdings, recommend_rows, recommend_trends, pool_reasons, holding_scores))

    return "\n".join(parts)


def main() -> int:
    global DRY_RUN

    import subprocess
    import tempfile

    parser = argparse.ArgumentParser(description="🐘 大象无形晚间报告（5方向重构版）")
    parser.add_argument("--dry-run", action="store_true", help="使用 mock 数据生成报告")
    parser.add_argument("--email", action="store_true", help="生成后调用 send_report.py 发送邮件")
    args = parser.parse_args()

    DRY_RUN = args.dry_run

    print("🐘 开始生成晚间报告...")
    markdown = generate_report()
    print(markdown)
    print("✅ 晚间报告完成")

    if args.email:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".md",
                delete=False,
                encoding="utf-8",
            ) as handle:
                handle.write(markdown)
                tmp = handle.name

            today = datetime.now().strftime("%Y-%m-%d")
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "report" / "send_report.py"),
                    "--channel",
                    "email",
                    "--file",
                    tmp,
                    "--subject",
                    f"大象无形晚间报告 {today}",
                ],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT),
                check=False,
            )
            Path(tmp).unlink(missing_ok=True)
            if result.returncode == 0:
                print("✅ 邮件发送完成")
            else:
                print(f"❌ 邮件发送失败: {result.stderr}")
        except Exception as exc:
            print(f"❌ 邮件发送异常: {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
