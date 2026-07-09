#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大象无形 - 批量评分与股票池管理 (增强版)
使用批量评分模块优化性能

功能：
1. 对持仓/实盘/备选/推荐四池批量计算三维评分、趋势评分、PnL评分
2. 对备选池高分调入推荐池，对推荐池低分调出到备选池
3. 持仓池/实盘池仅评分，不执行调池
4. 支持并发评分，大幅提升效率

Usage:
    python batch_score_promote.py
    python batch_score_promote.py --pool 备选 --limit 100
    python batch_score_promote.py --workers 10
"""

from __future__ import annotations

import os
import sys
import json
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = '/Users/loyuruan/.hermes'
sys.path.insert(0, WORKSPACE_ROOT)        # SupremeFormless
sys.path.insert(0, os.path.join(WORKSPACE_ROOT, 'skills', 'SupremeFormless'))  # SupremeFormless

import argparse
import psycopg
from psycopg.rows import dict_row
from datetime import date, datetime
from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.scoring.data_health import (
    check_key_index_health,
    format_data_health_warning,
)
from skills.SupremeFormless.scoring.three_dimension.batch_scoring import (
    BatchStockScoring,
    ScoreResult,
    stretch_total_scores,
)
from scoring.pool_rules import (
    PROMOTE_TOTAL_THRESHOLD,
    PROMOTE_TREND_THRESHOLD,
    PROMOTE_PNL_THRESHOLD,
    DEMOTE_TOTAL_THRESHOLD,
    DEMOTE_TREND_THRESHOLD,
    DEMOTE_PNL_THRESHOLD,
    BACKUP_REMOVE_THRESHOLD,
    classify_backup_pool_action,
    classify_recommend_pool_action,
    recommend_pool_low_score_hits,
)
from skills.SupremeFormless.scoring.pool.constants import (
    POOL_RECOMMENDED, POOL_CANDIDATE, POOL_PORTFOLIO, POOL_LIVE,
    to_db, from_db, to_table, POOL_CLI_CHOICES
)
from skills.SupremeFormless.scoring.pool.actionability import is_score_result_actionable
from skills.SupremeFormless.scoring.trending.trending_score import (
    TrendScoreResult,
    ensure_pattern_score_schema,
    score_single_stock,
    sync_trending_scores_to_stock_score,
    upsert_pattern_score_records,
)
from skills.SupremeFormless.scoring.pnl.pnl_score import calc_pnl_score, get_conn as get_pnl_conn, put_conn as put_pnl_conn
from skills.SupremeFormless.scoring.pnl.pnl_v2 import new_calc_pnl_score  # v2: 基于实际交易盈亏
from skills.SupremeFormless.scoring.trending.bull_stock_analyzer import fetch_concept_map

# === 向后兼容别名（继续接受英文输入，转换为数据库中文值）===
POOL_TYPE_MAP = {
    'hold': POOL_PORTFOLIO,      # '持仓'
    'live': POOL_LIVE,           # '实盘'
    'recommend': POOL_RECOMMENDED, # '推荐'
    'backup': POOL_CANDIDATE,     # '备选'
}

DEFAULT_PROMOTE_POOL = POOL_CANDIDATE   # 备选池
DEFAULT_DEMOTE_POOL = POOL_RECOMMENDED  # 推荐池
DEFAULT_FULL_SCORE_POOLS = (
    POOL_PORTFOLIO,
    POOL_LIVE,
    POOL_CANDIDATE,
    POOL_RECOMMENDED,
)
ALL_POOL_CHOICES = ("all", "全部")

DB_URL = get_db_url()
POOL_SCORING_CONFIG_PATH = (
    Path(WORKSPACE_ROOT)
    / 'skills'
    / 'SupremeFormless'
    / 'config'
    / 'pool_scoring_config.json'
)
DEFAULT_MARKET_SENTIMENT_FILTER = {
    'enabled': True,
    'sentiment_threshold': 50.0,
    'promote_total_threshold_when_low': 85.0,
}


def normalize_pool_type(pool_type: str) -> str:
    """标准化股票池类型（英文转中文，数据库层）"""
    return to_db(pool_type)


def _coerce_score_config(value: Any, key: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{key} must be a number, got {value!r}') from exc
    if not 0 <= number <= 100:
        raise ValueError(f'{key} must be between 0 and 100, got {number!r}')
    return number


def _coerce_bool_config(value: Any, key: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {'1', 'true', 'yes', 'on'}:
            return True
        if lowered in {'0', 'false', 'no', 'off'}:
            return False
    raise ValueError(f'{key} must be a boolean, got {value!r}')


def load_pool_scoring_config(config_path: Path = POOL_SCORING_CONFIG_PATH) -> dict[str, Any]:
    """Load configurable pool scoring gates."""
    config = {
        'market_sentiment_filter': dict(DEFAULT_MARKET_SENTIMENT_FILTER),
    }
    if not config_path.exists():
        return config

    payload = json.loads(config_path.read_text(encoding='utf-8'))
    if not isinstance(payload, dict):
        raise ValueError(f'{config_path} must contain a JSON object')

    filter_payload = payload.get('market_sentiment_filter', {})
    if filter_payload is None:
        filter_payload = {}
    if not isinstance(filter_payload, dict):
        raise ValueError('market_sentiment_filter must be a JSON object')

    merged = {**DEFAULT_MARKET_SENTIMENT_FILTER, **filter_payload}
    merged['enabled'] = _coerce_bool_config(merged['enabled'], 'market_sentiment_filter.enabled')
    merged['sentiment_threshold'] = _coerce_score_config(
        merged['sentiment_threshold'],
        'market_sentiment_filter.sentiment_threshold',
    )
    merged['promote_total_threshold_when_low'] = _coerce_score_config(
        merged['promote_total_threshold_when_low'],
        'market_sentiment_filter.promote_total_threshold_when_low',
    )
    config['market_sentiment_filter'] = merged
    return config


def get_default_full_score_pools() -> list[str]:
    """Return the four stock pools that must receive all daily scores."""
    return [normalize_pool_type(pool_type) for pool_type in DEFAULT_FULL_SCORE_POOLS]


def _effective_promote_total_threshold(
    base_threshold: float,
    market_sentiment: float | None,
    config: dict[str, Any] | None = None,
) -> tuple[float, str | None]:
    """Raise the candidate-pool promotion gate when broad-market sentiment is weak."""
    filter_config = (config or load_pool_scoring_config()).get('market_sentiment_filter', {})
    if not filter_config.get('enabled', True):
        return float(base_threshold), None
    if market_sentiment is None:
        return float(base_threshold), None

    sentiment = float(market_sentiment)
    sentiment_threshold = float(filter_config.get('sentiment_threshold', 50.0))
    if sentiment >= sentiment_threshold:
        return float(base_threshold), None

    low_sentiment_threshold = float(filter_config.get('promote_total_threshold_when_low', 85.0))
    effective_threshold = max(float(base_threshold), low_sentiment_threshold)
    if effective_threshold == float(base_threshold):
        return effective_threshold, None
    reason = (
        f"market_sentiment={sentiment:.1f}<"
        f"{sentiment_threshold:.1f}, promote_total_threshold "
        f"{float(base_threshold):.1f}->{effective_threshold:.1f}"
    )
    return effective_threshold, reason


def _table_exists(conn, schema: str, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"{schema}.{table}",))
        row = cur.fetchone()
    return bool(row and row[0])


def _fetch_columns(conn, schema: str, table: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s
            """,
            (schema, table),
        )
        return {str(row[0]) for row in cur.fetchall()}


def _fetch_current_trade_ts_codes(conn, trade_date: str) -> list[str]:
    """读取指定日期 stock_trades 中出现过实际交易的股票。"""
    normalized_date = str(trade_date).replace('-', '')[:8]
    dashed_date = f"{normalized_date[:4]}-{normalized_date[4:6]}-{normalized_date[6:]}"
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ts_code
            FROM public.stock_trades
            WHERE ts_code IS NOT NULL
              AND NULLIF(ts_code, '') IS NOT NULL
              AND (
                    left(replace(trade_date::text, '-', ''), 8) = %s
                 OR trade_date::text LIKE %s
              )
            ORDER BY ts_code
            """,
            (normalized_date, f"{dashed_date}%"),
        )
        return [str(row[0]) for row in cur.fetchall()]


def _fetch_missing_pnl_score_ts_codes(conn, trade_date: str) -> list[str]:
    """校验当日有交易的股票是否已有 stock_pnl_score_daily 记录。"""
    normalized_date = str(trade_date).replace('-', '')[:8]
    dashed_date = f"{normalized_date[:4]}-{normalized_date[4:6]}-{normalized_date[6:]}"
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH traded AS (
                SELECT DISTINCT ts_code
                FROM public.stock_trades
                WHERE ts_code IS NOT NULL
                  AND NULLIF(ts_code, '') IS NOT NULL
                  AND (
                        left(replace(trade_date::text, '-', ''), 8) = %s
                     OR trade_date::text LIKE %s
                  )
            )
            SELECT t.ts_code
            FROM traded t
            LEFT JOIN public.stock_pnl_score_daily s
              ON s.ts_code = t.ts_code
             AND s.trade_date = %s
            WHERE s.ts_code IS NULL
            ORDER BY t.ts_code
            """,
            (normalized_date, f"{dashed_date}%", normalized_date),
        )
        return [str(row[0]) for row in cur.fetchall()]


def warn_missing_pnl_score_coverage(trade_date: str) -> list[str]:
    """评分结束后输出当日交易股票 PnL 评分覆盖 WARN，不中断主流程。"""
    conn = psycopg.connect(DB_URL)
    try:
        _ensure_pnl_score_table(conn)
        traded = _fetch_current_trade_ts_codes(conn, trade_date)
        if not traded:
            print(f"⚠️ PnL覆盖校验: {trade_date} stock_trades 无交易记录")
            return []
        missing = _fetch_missing_pnl_score_ts_codes(conn, trade_date)
    except Exception as exc:
        print(f"⚠️ PnL覆盖校验失败: {exc}")
        return []
    finally:
        conn.close()

    if missing:
        preview = ', '.join(missing[:20])
        suffix = ' ...' if len(missing) > 20 else ''
        print(
            f"⚠️ PnL覆盖缺口: {trade_date} stock_trades 有 {len(traded)} 只交易股，"
            f"其中 {len(missing)} 只缺少 stock_pnl_score_daily 记录: {preview}{suffix}"
        )
    else:
        print(f"✅ PnL覆盖校验通过: {trade_date} stock_trades 交易股 {len(traded)} 只均有评分")
    return missing


def _base_code(ts_code: str) -> str:
    normalized = _canonical_ts_code(ts_code)
    return normalized.split(".", 1)[0]


def _canonical_ts_code(ts_code: str) -> str:
    return normalize_ts_code(ts_code) or str(ts_code or "").strip().upper()


def _dedupe_normalized_codes(codes: list[str], limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    results: list[str] = []
    for raw_code in codes:
        ts_code = _canonical_ts_code(raw_code)
        if not ts_code or ts_code in seen:
            continue
        seen.add(ts_code)
        results.append(ts_code)
        if limit and len(results) >= limit:
            break
    return results


def _sentiment_row_has_data_expr() -> str:
    return (
        "(COALESCE(relevant_posts, 0) > 0 "
        "OR COALESCE(bullish, 0) > 0 "
        "OR COALESCE(bearish, 0) > 0 "
        "OR COALESCE(neutral, 0) > 0)"
    )


def _fetch_news_sentiment_presence(stocks: list[str], trade_date: date) -> dict[str, bool]:
    if not stocks:
        return {}

    presence = {ts_code: False for ts_code in stocks}
    conn = psycopg.connect(DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT ts_code
                FROM sf.stock_social_sentiment
                WHERE trade_date = %s
                  AND ts_code = ANY(%s)
                  AND {_sentiment_row_has_data_expr()}
                GROUP BY ts_code
                """,
                (trade_date, stocks),
            )
            for row in cur.fetchall():
                presence[_canonical_ts_code(str(row[0]))] = True
    except Exception as exc:
        print(f"   ⚠️ 情绪覆盖检查失败: {exc}")
    finally:
        conn.close()
    return presence


def _supplement_recommended_sentiment(
    stocks: list[str],
    trade_date: date,
    dry_run: bool = False,
) -> dict[str, bool]:
    """推荐池评分前补抓缺失的个股情绪，并返回补抓后的覆盖状态。"""
    presence = _fetch_news_sentiment_presence(stocks, trade_date)
    missing = [ts_code for ts_code in stocks if not presence.get(ts_code)]
    print(
        f"📰 推荐池情绪覆盖: 有数据 {len(stocks) - len(missing)}/{len(stocks)}，"
        f"无数据默认50 {len(missing)}"
    )

    if not missing:
        return presence
    if dry_run:
        print("   ⏸️ dry-run，跳过缺失情绪补抓")
        return presence
    if os.environ.get("SUPREMEFORMLESS_SENTIMENT_AUTO_SUPPLEMENT", "1") in {"0", "false", "False"}:
        print("   ⏭️ 已关闭自动情绪补抓（SUPREMEFORMLESS_SENTIMENT_AUTO_SUPPLEMENT=0）")
        return presence
    if trade_date != date.today():
        print(f"   ⏭️ 评分日 {trade_date.isoformat()} 非今日，跳过当日情绪补抓")
        return presence

    script = os.path.join(WORKSPACE_ROOT, "skills", "SupremeFormless", "sentiment", "jiuyan_sentiment.py")
    detail_limit = os.environ.get("JIUYAN_SUPPLEMENT_DETAIL_LIMIT", "60")
    timeout = int(os.environ.get("JIUYAN_SUPPLEMENT_TIMEOUT_SECONDS", "180"))
    command = [
        sys.executable,
        script,
        "--stocks",
        ",".join(missing),
        "--detail-limit",
        detail_limit,
    ]
    print(f"   🔄 补抓推荐池缺失情绪: {len(missing)} 只（jiuyan）")
    try:
        completed = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            env={**os.environ, "PYTHONPATH": WORKSPACE_ROOT},
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        print(f"   ⚠️ 韭研情绪补抓超时: {timeout}s")
        return presence
    except Exception as exc:
        print(f"   ⚠️ 韭研情绪补抓失败: {exc}")
        return presence

    if completed.returncode != 0:
        print(f"   ⚠️ 韭研情绪补抓退出码: {completed.returncode}")
    presence = _fetch_news_sentiment_presence(stocks, trade_date)
    remaining = [ts_code for ts_code in stocks if not presence.get(ts_code)]
    print(
        f"   ✅ 补抓后情绪覆盖: 有数据 {len(stocks) - len(remaining)}/{len(stocks)}，"
        f"无数据默认50 {len(remaining)}"
    )
    return presence


def _clone_score_result(result: ScoreResult) -> ScoreResult:
    return replace(result)


def _serialize_score_result(result: ScoreResult, reason: str | None = None, rank: int | None = None) -> dict:
    has_news_sentiment = bool(getattr(result, 'news_sentiment_present', False))
    payload = {
        'rank': rank,
        'ts_code': result.ts_code,
        'name': result.name or result.ts_code,
        'tech_score': round(float(result.tech_score), 1),
        'news_score': round(float(result.news_score), 1),
        'news_sentiment_status': 'data' if has_news_sentiment else 'default_50',
        'fund_score': round(float(getattr(result, 'fund_score', 50.0)), 1),
        'data_score': round(float(result.data_score), 1),
        'trending_score': round(float(result.trending_score or 50.0), 1),
        'trending_is_valid': bool(getattr(result, 'trending_is_valid', False)),
        'pnl_score': round(float(getattr(result, 'pnl_score', 50.0)), 1),
        'total_score': round(float(result.total_score), 1),
        'reason': reason,
    }
    if getattr(result, 'data_health_risk', False):
        payload['data_health_risk'] = True
    return payload


def _apply_data_health_marker(results: list[ScoreResult], data_health: dict) -> None:
    if not data_health.get('data_health_risk'):
        return
    for result in results:
        result.data_health_risk = True
        result.data_health_detail = data_health


def _format_stock_lines(items: list[dict], empty_text: str, *, include_reason: bool = True) -> list[str]:
    if not items:
        return [f"- {empty_text}"]

    lines = []
    for item in items:
        rank_part = f"{item.get('rank')}. " if item.get('rank') else "- "
        line = (
            f"{rank_part}{item.get('ts_code')} {item.get('name')} | "
            f"total={item.get('total_score'):.1f}, trend={item.get('trending_score'):.1f}, "
            f"pnl={item.get('pnl_score', 50.0):.1f}"
        )
        if include_reason and item.get('reason'):
            line += f", trigger={item.get('reason')}"
        lines.append(line)
    return lines



def get_portfolio_stocks(limit: int = None):
    """读取持仓池股票。"""
    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()
    sql = """
        SELECT DISTINCT ON (split_part(ts_code, '.', 1))
            ts_code,
            COALESCE(name, ts_code) AS name
        FROM public.portfolio_holding
        WHERE COALESCE(status, 'active') = 'active'
          AND COALESCE(shares, 0) > 0
        ORDER BY split_part(ts_code, '.', 1), ts_code, buy_date DESC NULLS LAST, id DESC
    """
    params = []
    if limit:
        sql += " LIMIT %s"
        params.append(limit)
    cur.execute(sql, params)
    rows = [{"ts_code": str(row[0]), "name": str(row[1] or row[0])} for row in cur.fetchall()]
    cur.close()
    conn.close()
    return rows


def get_live_pool_stocks(limit: int = None):
    """读取实盘池当前持仓，兼容表不存在与重复行。"""
    conn = psycopg.connect(DB_URL)
    try:
        schema, table = "public", "pool_live"
        if not _table_exists(conn, schema, table):
            print("   ⏭️ public.pool_live 不存在，跳过实盘池评分")
            conn.rollback()
            return []

        columns = _fetch_columns(conn, schema, table)
        if "ts_code" not in columns:
            print(f"   ⏭️ {schema}.{table} 缺少 ts_code 列")
            return []

        name_expr = "name" if "name" in columns else "NULL"
        order_parts = []
        if "updated_at" in columns:
            order_parts.append("updated_at DESC NULLS LAST")
        if "id" in columns:
            order_parts.append("id DESC NULLS LAST")
        order_parts.append("ts_code")
        order_clause = ", ".join(order_parts)

        sql = f"""
            SELECT DISTINCT ON (split_part(ts_code, '.', 1))
                ts_code,
                COALESCE({name_expr}, ts_code) AS name
            FROM {schema}.{table}
            WHERE NULLIF(split_part(ts_code, '.', 1), '') IS NOT NULL
            ORDER BY split_part(ts_code, '.', 1), {order_clause}
        """
        params = []
        if limit:
            sql += " LIMIT %s"
            params.append(limit)

        with conn.cursor() as cur:
            cur.execute(sql, params)
            return [{"ts_code": str(row[0]), "name": str(row[1] or row[0])} for row in cur.fetchall()]
    finally:
        conn.close()


def get_stocks(pool_type: str, limit: int = None):
    """获取指定池的股票（使用独立表）。

    持仓/实盘池虽然不参与调池，但必须参与评分；因此这里返回对应池股票，
    调池动作只在后续 run_enhanced_batch_score 中按池类型跳过。
    """
    pool_type = normalize_pool_type(pool_type)

    if pool_type == to_db(POOL_PORTFOLIO):
        return _dedupe_normalized_codes([row["ts_code"] for row in get_portfolio_stocks(None)], limit)
    if pool_type == to_db(POOL_LIVE):
        return _dedupe_normalized_codes([row["ts_code"] for row in get_live_pool_stocks(None)], limit)

    table = to_table(from_db(pool_type)) if from_db(pool_type) else None
    if not table:
        print(f"   ⏭️ 未知池类型 {pool_type}")
        return []

    portfolio_codes = set(get_stocks(POOL_PORTFOLIO))

    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()
    sql = f"SELECT sp.ts_code FROM {table} sp WHERE sp.active=true"
    params = []

    cur.execute(sql, params)
    stocks = []
    for row in cur.fetchall():
        ts_code = _canonical_ts_code(str(row[0]))
        if ts_code not in portfolio_codes:
            stocks.append(ts_code)
    cur.close()
    conn.close()
    return _dedupe_normalized_codes(stocks, limit)


def _get_pool_stock_rows(pool_type: str, limit: int = None):
    normalized = normalize_pool_type(pool_type)
    if normalized == to_db(POOL_PORTFOLIO):
        return get_portfolio_stocks(limit)
    if normalized == to_db(POOL_LIVE):
        return get_live_pool_stocks(limit)
    return [{"ts_code": ts_code, "name": ts_code} for ts_code in get_stocks(normalized, limit)]


def _compute_pattern_results(results: list[ScoreResult], trade_date: date | None = None):
    valid_results = [r for r in results if r.error is None]
    if not valid_results:
        return []

    conn = psycopg.connect(DB_URL)
    cache = {}
    pattern_results = []
    try:
        ts_codes = list(dict.fromkeys(result.ts_code for result in valid_results))
        cache["concept_map"] = fetch_concept_map(conn)
        for result in valid_results:
            try:
                trend_result = score_single_stock(
                    result.ts_code,
                    result.name or result.ts_code,
                    as_of_date=trade_date,
                    conn=conn,
                    cache=cache,
                )
            except Exception as exc:
                print(f"   ⚠️ 趋势评分失败 {result.ts_code}: {exc}")
                continue
            if trend_result is not None:
                pattern_results.append(trend_result)
    finally:
        conn.close()
    return pattern_results


def _save_pattern_scores(pattern_results, trade_date, dry_run: bool = False) -> int:
    if not pattern_results or dry_run:
        return 0
    conn = psycopg.connect(DB_URL)
    try:
        ensure_pattern_score_schema(conn)
        return upsert_pattern_score_records(conn, pattern_results, trade_date=trade_date)
    finally:
        conn.close()


def _ensure_pnl_score_table(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS public.stock_pnl_score_daily (
                id SERIAL PRIMARY KEY,
                ts_code VARCHAR(20) NOT NULL,
                trade_date VARCHAR(8) NOT NULL,
                score NUMERIC(5,1),
                level VARCHAR(20),
                detail JSONB,
                created_at TIMESTAMP DEFAULT NOW(),
                UNIQUE (ts_code, trade_date)
            )
            """
        )
    conn.commit()


def _compute_pnl_results(results: list[ScoreResult], trade_date: str):
    valid_results = [r for r in results if r.error is None]
    pnl_results = []
    conn = get_pnl_conn()
    try:
        for result in valid_results:
            try:
                score, level, detail = calc_pnl_score(result.ts_code, trade_date=trade_date, conn=conn)
            except Exception as exc:
                print(f"   ⚠️ PnL评分失败 {result.ts_code}: {exc}")
                continue
            pnl_results.append(
                {
                    "ts_code": result.ts_code,
                    "trade_date": trade_date,
                    "score": score,
                    "level": level,
                    "detail": detail,
                }
            )
    finally:
        put_pnl_conn(conn)
    return pnl_results


def _compute_trade_pnl_results(trade_date: str, pnl_cache: dict[str, dict] | None = None) -> list[dict]:
    """对当日 stock_trades 出现过的股票补算 PnL 评分，保证交易闭环覆盖。"""
    pnl_cache = pnl_cache if pnl_cache is not None else {}
    conn = get_pnl_conn()
    trade_ts_codes: list[str] = []
    pnl_results: list[dict] = []
    try:
        trade_ts_codes = _fetch_current_trade_ts_codes(conn, trade_date)
        for ts_code in trade_ts_codes:
            if ts_code in pnl_cache:
                pnl_results.append(pnl_cache[ts_code])
                continue
            try:
                score, level, detail = calc_pnl_score(ts_code, trade_date=trade_date, conn=conn)
            except Exception as exc:
                print(f"   ⚠️ 当日交易PnL评分失败 {ts_code}: {exc}")
                continue
            row = {
                "ts_code": ts_code,
                "trade_date": trade_date,
                "score": score,
                "level": level,
                "detail": detail,
            }
            pnl_cache[ts_code] = row
            pnl_results.append(row)
    finally:
        put_pnl_conn(conn)

    if trade_ts_codes:
        print(f"💰 当日交易PnL补算: stock_trades {trade_date} 交易股 {len(trade_ts_codes)} 只")
    return pnl_results


def _save_pnl_scores(pnl_results: list[dict], dry_run: bool = False) -> int:
    if not pnl_results or dry_run:
        return 0

    conn = psycopg.connect(DB_URL)
    try:
        _ensure_pnl_score_table(conn)
        payload = [
            (
                row["ts_code"],
                row["trade_date"],
                row["score"],
                row["level"],
                json.dumps(row.get("detail"), ensure_ascii=False, default=str),
            )
            for row in pnl_results
        ]
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO public.stock_pnl_score_daily
                    (ts_code, trade_date, score, level, detail)
                VALUES (%s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (ts_code, trade_date)
                DO UPDATE SET
                    score = EXCLUDED.score,
                    level = EXCLUDED.level,
                    detail = EXCLUDED.detail
                """,
                payload,
            )
            saved = cur.rowcount
        conn.commit()
        return saved
    finally:
        conn.close()


def _score_stocks_with_cache(stocks: list[str], scorer: BatchStockScoring, score_cache: dict[str, ScoreResult] | None):
    if score_cache is None:
        return scorer.score_stocks(stocks)

    missing_stocks = [ts_code for ts_code in dict.fromkeys(stocks) if ts_code not in score_cache]
    if missing_stocks:
        for result in scorer.score_stocks(missing_stocks):
            score_cache[result.ts_code] = result

    return [
        _clone_score_result(score_cache[ts_code])
        for ts_code in stocks
        if ts_code in score_cache
    ]


def _compute_aux_scores(
    results: list[ScoreResult],
    trade_date: str,
    pattern_cache: dict[str, object] | None = None,
    pnl_cache: dict[str, dict] | None = None,
    *,
    concurrent: bool = True,
):
    valid_results = [r for r in results if r.error is None]
    if not valid_results:
        return [], []

    pattern_cache = pattern_cache if pattern_cache is not None else {}
    pnl_cache = pnl_cache if pnl_cache is not None else {}

    missing_pattern_inputs = [r for r in valid_results if r.ts_code not in pattern_cache]
    missing_pnl_inputs = [r for r in valid_results if r.ts_code not in pnl_cache]

    new_pattern_results = []
    new_pnl_results = []

    if concurrent and missing_pattern_inputs and missing_pnl_inputs:
        with ThreadPoolExecutor(max_workers=2) as executor:
            pattern_future = executor.submit(_compute_pattern_results, missing_pattern_inputs, trade_date)
            pnl_future = executor.submit(_compute_pnl_results, missing_pnl_inputs, trade_date)
            new_pattern_results = pattern_future.result()
            new_pnl_results = pnl_future.result()
    else:
        if missing_pattern_inputs:
            new_pattern_results = _compute_pattern_results(missing_pattern_inputs, trade_date)
        if missing_pnl_inputs:
            new_pnl_results = _compute_pnl_results(missing_pnl_inputs, trade_date)

    for item in new_pattern_results:
        pattern_cache[item.ts_code] = item
    for row in new_pnl_results:
        pnl_cache[row['ts_code']] = row

    pattern_results = [pattern_cache[result.ts_code] for result in valid_results if result.ts_code in pattern_cache]
    pnl_results = [pnl_cache[result.ts_code] for result in valid_results if result.ts_code in pnl_cache]
    return pattern_results, pnl_results



def _sync_trending_score_to_stock_score(results: list[ScoreResult], trade_date: date) -> int:
    """🐛 修复: 将结果对象中的 trending_score 同步回 stock_score 表。"""
    trend_results = [
        TrendScoreResult(
            ts_code=result.ts_code,
            name=result.name or result.ts_code,
            score=float(result.trending_score),
            momentum_5d=0.0,
            momentum_10d=0.0,
            momentum_20d=0.0,
            trend_strength=0.0,
            raw_adjusted_score=float(result.trending_score),
            is_valid=bool(result.trending_is_valid),
        )
        for result in results
        if not result.error and result.trending_score is not None
    ]
    with psycopg.connect(DB_URL) as conn:
        updated = sync_trending_scores_to_stock_score(conn, trend_results, trade_date)
    if updated:
        print(f"   🔄 趋势评分已同步: {updated} 条 → stock_score.trending_score")
    return updated

def _safe_deactivate_pool_row(cur, table_name: str, ts_code: str) -> bool:
    """推荐池/备选池直接删除，持仓池/实盘池仍按 active=false 退池。"""
    if table_name in ('pool_recommend', 'pool_candidate'):
        cur.execute(f"DELETE FROM {table_name} WHERE ts_code=%s", (ts_code,))
        return cur.rowcount > 0

    cur.execute(f"SELECT 1 FROM {table_name} WHERE ts_code=%s AND active=true LIMIT 1", (ts_code,))
    if not cur.fetchone():
        return False

    # 表上存在 (ts_code, active) 唯一约束；若旧 inactive 记录已存在，
    # 直接把 active=true 改成 false 会触发 duplicate key。
    cur.execute(f"DELETE FROM {table_name} WHERE ts_code=%s AND active=false", (ts_code,))
    cur.execute(
        f"UPDATE {table_name} "
        "SET active=false, remove_date=CURRENT_DATE, updated_at=NOW() "
        "WHERE ts_code=%s AND active=true",
        (ts_code,),
    )
    return cur.rowcount > 0


def update_stock_pool(ts_code: str, from_pool: str, to_pool: str,
                      score: float = None, allow_existing: bool = False,
                      reason_text: str = None):
    """移动股票池（使用独立表，含互斥逻辑）"""
    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()

    to_pool_en = from_db(to_pool) if to_db(from_db(to_pool)) == to_pool else to_pool
    from_pool_en = from_db(from_pool) if to_db(from_db(from_pool)) == from_pool else from_pool

    to_table_name = to_table(to_pool_en)
    from_table_name = to_table(from_pool_en)

    if not to_table_name:
        print(f"   ⏭️ 目标池 {to_pool} 无独立表，跳过")
        cur.close()
        conn.close()
        return

    target_exists = False
    if not allow_existing:
        cur.execute(f"SELECT 1 FROM {to_table_name} WHERE ts_code=%s AND active=true", (ts_code,))
        target_exists = cur.fetchone() is not None

    # 获取名称
    cur.execute("SELECT name FROM pool_candidate WHERE ts_code=%s LIMIT 1", (ts_code,))
    row = cur.fetchone()
    if not row:
        cur.execute("SELECT name FROM pool_recommend WHERE ts_code=%s LIMIT 1", (ts_code,))
        row = cur.fetchone()
    if not row:
        cur.execute("SELECT name FROM stock_basic WHERE ts_code=%s LIMIT 1", (ts_code,))
        row = cur.fetchone()
    name = row[0] if row else ts_code

    # 从原池移除
    if from_table_name and from_table_name != to_table_name:
        _safe_deactivate_pool_row(cur, from_table_name, ts_code)

    # 互斥：调入推荐池时，确保从备选池删除
    if to_pool_en == POOL_RECOMMENDED:
        _safe_deactivate_pool_row(cur, 'pool_candidate', ts_code)
    # 互斥：调入备选池时，确保从推荐池删除
    elif to_pool_en == POOL_CANDIDATE:
        _safe_deactivate_pool_row(cur, 'pool_recommend', ts_code)

    if target_exists:
        conn.commit()
        cur.close()
        conn.close()
        print(f"   ⏭️ {ts_code} 已在目标池，已清理源池/互斥池")
        return

    # 添加到新池（先删除同 ts_code 旧行，再插入；兼容仅 active=false 旧记录仍在的场景）
    reason = reason_text or (f"评分{score:.1f}分，自动调入" if score is not None else "自动调整")
    if to_table_name in ('pool_recommend', 'pool_candidate'):
        _safe_deactivate_pool_row(cur, to_table_name, ts_code)
        cur.execute(f"""
            INSERT INTO {to_table_name} (ts_code, name, source, reason, active, created_at)
            VALUES (%s, %s, 'auto', %s, true, %s)
            ON CONFLICT (ts_code, active) DO UPDATE SET
                name = EXCLUDED.name,
                reason = EXCLUDED.reason,
                updated_at = NOW()
        """, (ts_code, name, reason, datetime.now()))
    else:
        cur.execute(f"""
            INSERT INTO {to_table_name} (ts_code, name, source, reason, active, created_at)
            VALUES (%s, %s, 'auto', %s, true, %s)
            ON CONFLICT (ts_code, active) DO UPDATE SET
                active=true, reason=EXCLUDED.reason, updated_at=NOW()
        """, (ts_code, name, reason, datetime.now()))

    conn.commit()
    cur.close()
    conn.close()


def delete_stock(ts_code: str):
    """从所有股票池中删除股票"""
    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()
    for tbl in ('pool_recommend', 'pool_candidate'):
        _safe_deactivate_pool_row(cur, tbl, ts_code)
    conn.commit()
    cur.close()
    conn.close()


def remove_from_pool(ts_code: str, pool_type: str):
    """仅从指定股票池剔除股票"""
    pool_en = from_db(pool_type) if from_db(pool_type) else pool_type
    table = to_table(pool_en)
    if not table:
        return
    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()
    _safe_deactivate_pool_row(cur, table, ts_code)
    conn.commit()
    cur.close()
    conn.close()


def _fmt_audit_score(value: Any) -> str:
    if value is None:
        return "N/A"
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "N/A"


def _fetch_recommend_pool_low_score_audit_rows(
    conn,
    trade_date: date,
    max_score: float,
    demote_trend_score: float,
) -> list[dict[str, Any]]:
    """Read-only audit for active recommended stocks that should be demoted."""
    target = trade_date.strftime("%Y%m%d")
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            WITH active_pool AS (
                SELECT ts_code, name
                FROM public.pool_recommend
                WHERE active = true
            ),
            latest_total AS (
                SELECT DISTINCT ON (s.ts_code)
                    s.ts_code, s.total_score, left(replace(s.trade_date::text, '-', ''), 8) AS score_date
                FROM public.stock_score s
                JOIN active_pool p ON p.ts_code = s.ts_code
                WHERE left(replace(s.trade_date::text, '-', ''), 8) <= %s
                ORDER BY s.ts_code, left(replace(s.trade_date::text, '-', ''), 8) DESC
            ),
            latest_pattern AS (
                SELECT DISTINCT ON (s.ts_code)
                    s.ts_code, s.pattern_score, left(replace(s.trade_date::text, '-', ''), 8) AS pattern_date
                FROM public.stock_pattern_score_daily s
                JOIN active_pool p ON p.ts_code = s.ts_code
                WHERE left(replace(s.trade_date::text, '-', ''), 8) <= %s
                ORDER BY s.ts_code, left(replace(s.trade_date::text, '-', ''), 8) DESC
            ),
            latest_pnl AS (
                SELECT DISTINCT ON (s.ts_code)
                    s.ts_code, s.score AS pnl_score, left(replace(s.trade_date::text, '-', ''), 8) AS pnl_date
                FROM public.stock_pnl_score_daily s
                JOIN active_pool p ON p.ts_code = s.ts_code
                WHERE left(replace(s.trade_date::text, '-', ''), 8) <= %s
                ORDER BY s.ts_code, left(replace(s.trade_date::text, '-', ''), 8) DESC
            )
            SELECT p.ts_code, p.name,
                   t.total_score, t.score_date,
                   pat.pattern_score, pat.pattern_date,
                   pnl.pnl_score, pnl.pnl_date
            FROM active_pool p
            LEFT JOIN latest_total t ON t.ts_code = p.ts_code
            LEFT JOIN latest_pattern pat ON pat.ts_code = p.ts_code
            LEFT JOIN latest_pnl pnl ON pnl.ts_code = p.ts_code
            ORDER BY p.ts_code
            """,
            (target, target, target),
        )
        rows = []
        for row in cur.fetchall():
            hits = recommend_pool_low_score_hits(
                total_score=row.get("total_score"),
                trending_score=row.get("pattern_score"),
                pnl_score=row.get("pnl_score"),
                demote_total_threshold=max_score,
                demote_trend_threshold=demote_trend_score,
            )
            item = dict(row)
            item.update(hits)
            rows.append(item)
        return rows


def audit_and_demote_active_recommend_pool(
    trade_date: date,
    max_score: float = DEMOTE_TOTAL_THRESHOLD,
    demote_trend_score: float = DEMOTE_TREND_THRESHOLD,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """After scoring, re-audit active recommended stocks and demote low-score misses."""
    conn = psycopg.connect(DB_URL)
    try:
        rows = _fetch_recommend_pool_low_score_audit_rows(
            conn,
            trade_date,
            max_score=max_score,
            demote_trend_score=demote_trend_score,
        )
    except Exception as exc:
        print(f"⚠️ 推荐池降级审计失败: {exc}")
        return []
    finally:
        conn.close()

    if not rows:
        print("🔎 推荐池降级审计: active 推荐池为空")
        return []

    print("\n🔎 推荐池降级后置审计（三项低分命中 + total-only 清理）:")
    audit_hits = []
    for row in rows:
        ts_code = row.get("ts_code")
        name = row.get("name") or ts_code
        total_hit = bool(row.get("total_hit"))
        trend_hit = bool(row.get("trend_hit"))
        pnl_hit = bool(row.get("pnl_hit"))
        hit_count = int(row.get("hit_count") or 0)
        cleanup_hit = bool(row.get("total_only_cleanup"))
        if row.get("demote"):
            audit_hits.append(row)
        print(
            f"   - {ts_code} ({name}): "
            f"total={_fmt_audit_score(row.get('total_score'))}<{max_score:.1f}={total_hit}, "
            f"trend={_fmt_audit_score(row.get('pattern_score'))}<{demote_trend_score:.1f}={trend_hit}, "
            f"pnl={_fmt_audit_score(row.get('pnl_score'))}<{DEMOTE_PNL_THRESHOLD:.1f}={pnl_hit}, "
            f"hits={hit_count}/3, cleanup={cleanup_hit}"
        )

    if not audit_hits:
        print("   ✅ 审计通过：未发现需要调出的 active 推荐池标的")
        return []

    if dry_run:
        for row in audit_hits:
            print(f"   [审计预览调出] {row.get('ts_code')} ({row.get('name') or row.get('ts_code')}): trigger={row.get('reason')}")
        return audit_hits

    print(f"\n🔄 审计命中，二次调出到备选池: {len(audit_hits)}只")
    for row in audit_hits:
        total_score = row.get("total_score")
        score_for_reason = float(total_score) if total_score is not None else 0.0
        update_stock_pool(
            str(row.get("ts_code")),
            normalize_pool_type(DEFAULT_DEMOTE_POOL),
            normalize_pool_type(DEFAULT_PROMOTE_POOL),
            score_for_reason,
            reason_text=(
                f"推荐池后置审计调出 total={_fmt_audit_score(row.get('total_score'))}, "
                f"trend={_fmt_audit_score(row.get('pattern_score'))}, "
                f"pnl={_fmt_audit_score(row.get('pnl_score'))}, trigger={row.get('reason')}"
            ),
        )
        print(
            f"   ⬇️ {row.get('ts_code')} ({row.get('name') or row.get('ts_code')}): "
            f"审计低分命中 -> 备选池 (trigger={row.get('reason')})"
        )
    return audit_hits


def run_dzwx_full_flow():
    """
    大象无形完整流程
    1. 持仓/实盘/备选/推荐四池三评分
    2. 推荐股票池摘要
    3. 综合建议
    4. 风险提示
    """
    print('='*60)
    print('🐘 大象无形 - 智能选股系统 v1.0')
    print('='*60)

    print('\n📊 第一步：四池三评分')
    print('-'*40)
    scoring_results = _run_pool_scoring_sequence(
        pools_to_run=get_default_full_score_pools(),
        limit=0,
        min_score=PROMOTE_TOTAL_THRESHOLD,
        promote_trend_score=PROMOTE_TREND_THRESHOLD,
        backup_remove_score=BACKUP_REMOVE_THRESHOLD,
        max_score=DEMOTE_TOTAL_THRESHOLD,
        demote_trend_score=DEMOTE_TREND_THRESHOLD,
        workers=10,
        dry_run=False,
    )

    print('\n📊 第二步：推荐股票池评分')
    print('-'*40)
    recommend_summary = next(
        (item for item in scoring_results if item.get('pool') == normalize_pool_type(POOL_RECOMMENDED)),
        {},
    )
    recommend_rankings = recommend_summary.get('top_rankings', [])
    print(f"推荐池: {recommend_summary.get('total', 0)}只")
    print('股票名称          | 技术分 | 趋势分 | 盈亏分 | 总分')
    print('-'*40)

    for item in recommend_rankings:
        name = str(item.get('name') or item.get('ts_code') or '-')[:12]
        print(
            f"{name:12} | {float(item.get('tech_score') or 50):5.1f} | "
            f"{float(item.get('trending_score') or 50):6.1f} | "
            f"{float(item.get('pnl_score') or 50):5.1f} | "
            f"{float(item.get('total_score') or 50):5.1f}"
        )

    conn = psycopg.connect(DB_URL)
    cur = conn.cursor()

    # 第三步：综合建议
    print('\n📊 第三步：综合建议')
    print('-'*40)
    cur.execute('''
        SELECT source, group_name, title, content, stock_codes, stock_names
        FROM news_data
        ORDER BY created_at DESC
        LIMIT 20
    ''')
    latest_news = cur.fetchall()
    print('\n📰 消息要点提炼:')

    from collections import Counter
    topics = []
    for row in latest_news:
        title = row[2] or ''
        content = row[3] or ''
        if any(k in title or k in content for k in ['光伏', '储能', '太阳能']):
            topics.append(('光伏储能', '太空光伏、迈为股份、奥特维'))
        if any(k in title or k in content for k in ['半导体', '芯片', 'M10', 'IC']):
            topics.append(('半导体', 'M10验证、菲利华'))
        if any(k in title or k in content for k in ['变压器', '电力设备', '出海']):
            topics.append(('电力设备', '变压器出口'))
        if any(k in title or k in content for k in ['机器人', '灵巧手', '人形']):
            topics.append(('机器人', '灵巧手机器人'))
        if any(k in title or k in content for k in ['造船', '船舶', '油轮']):
            topics.append(('造船', '油轮箱船大单'))
        if any(k in title or k in content for k in ['海风', '风电']):
            topics.append(('海风', '欧洲海风出口'))
        if any(k in title or k in content for k in ['茅台', '消费', '食品']):
            topics.append(('消费', '茅台代售制'))
        if any(k in title or k in content for k in ['养殖', '猪']):
            topics.append(('养殖', '大周期'))
        if any(k in title or k in content for k in ['AI', '算力', 'GTC']):
            topics.append(('AI算力', 'GTC大会'))
        if any(k in title or k in content for k in ['航发', '燃机']):
            topics.append(('军工', '航发动力燃机'))

    topic_counts = Counter([t[0] for t in topics])
    print('  🔥 热点主题:')
    for topic, count in topic_counts.most_common(5):
        detail = ''
        for t, d in topics:
            if t == topic:
                detail = d
                break
        print(f'    • {topic}: {detail}')

    print('\n  📈 个股机会:')
    stock_opportunities = []
    for row in latest_news:
        title = row[2] or ''
        content = (row[3] or '')[:300]
        if '迈为' in title or '迈为' in content:
            stock_opportunities.append(('迈为股份', '太空光伏'))
        if '奥特维' in title or '奥特维' in content:
            stock_opportunities.append(('奥特维', '太空光伏'))
        if '菲利华' in title or '菲利华' in content:
            stock_opportunities.append(('菲利华', '半导体M10'))
        if '航发动力' in title or '航发动力' in content:
            stock_opportunities.append(('航发动力', '军工燃机'))
        if '茅台' in title or '茅台' in content:
            stock_opportunities.append(('贵州茅台', '消费代售'))
        if '晶科' in title or '晶科' in content:
            stock_opportunities.append(('晶科能源', '光伏'))

    stock_counts = Counter(stock_opportunities)
    for (stock, reason), count in stock_counts.most_common(5):
        print(f'    • {stock}: {reason}')

    print('\n  💡 投资建议:')
    if topic_counts:
        top_topic = topic_counts.most_common(1)[0][0]
        print(f'    1. 关注热点: {top_topic}板块持续催化')
        print(f'    2. 资金流向: 电力设备出海、太空光伏趋势明确')
        print(f'    3. 风险提示: 美伊局势、油价波动')

    # 第三步：风险提示
    print('\n📊 第四步：风险提示')
    print('-'*40)

    # 使用 UNION ALL 合并所有池的低分股票
    cur.execute('''
        SELECT ts_code, name, COALESCE(s.total_score, 50)
        FROM (
            SELECT ts_code, name FROM pool_recommend WHERE active=true
        ) p
        LEFT JOIN stock_score s ON p.ts_code = s.ts_code
        WHERE s.total_score < 65
    ''')
    low_score_rows = cur.fetchall()
    total = cur.execute("SELECT count(*) FROM pool_recommend WHERE active=true").fetchone()[0]

    print(f'总股票数: {total}')
    print(f'低分股票(<65分): {len(low_score_rows)}只')

    if low_score_rows:
        print('⚠️ 风险提示：部分股票评分偏低，建议关注资金流向')

    print('\n' + '='*60)
    print('✅ 大象无形分析完成')
    print('='*60)

    cur.close()
    conn.close()


def run_enhanced_batch_score(pool_type: str,
                             limit: int = 500,
                             min_score: float = PROMOTE_TOTAL_THRESHOLD,
                             promote_trend_score: float = PROMOTE_TREND_THRESHOLD,
                             backup_remove_score: float = BACKUP_REMOVE_THRESHOLD,
                             max_score: float = DEMOTE_TOTAL_THRESHOLD,
                             demote_trend_score: float = DEMOTE_TREND_THRESHOLD,
                             workers: int = 10,
                             dry_run: bool = False,
                             scorer: BatchStockScoring | None = None,
                             score_cache: dict[str, ScoreResult] | None = None,
                             pattern_cache: dict[str, object] | None = None,
                             pnl_cache: dict[str, dict] | None = None,
                             data_health: dict | None = None):
    """统一处理持仓/实盘/备选/推荐四类股票池评分与调池。"""
    normalized = normalize_pool_type(pool_type)
    scorer = scorer or BatchStockScoring(max_workers=workers, prefetch_latest_pnl=False)
    market_sentiment = scorer.get_market_sentiment()
    pool_scoring_config = load_pool_scoring_config()
    effective_min_score, sentiment_filter_reason = _effective_promote_total_threshold(
        min_score,
        market_sentiment,
        pool_scoring_config,
    )

    print(f"\n🐘 大象无形 - 批量评分与池管理")
    print(f"   源池: {normalized}")
    print(f"   限制: {limit}只")
    print(f"   并发: {workers}")
    print(f"   评分交易日: {scorer.effective_trade_date.isoformat()}")
    print(f"   大盘情绪分: {market_sentiment:.1f}")
    if normalized == to_db(POOL_CANDIDATE):
        print(
            "   调入规则: total/trend/pnl 三项至少2项过线 "
            f"(total>{effective_min_score}, trend>{promote_trend_score}, pnl>{PROMOTE_PNL_THRESHOLD})"
        )
        if sentiment_filter_reason:
            print(f"   大盘情绪过滤: {sentiment_filter_reason}")
        print(f"   备选剔除阈值: total<{backup_remove_score}")
    elif normalized == to_db(POOL_RECOMMENDED):
        print(
            "   调出规则: total/trend/pnl 三项至少2项低于阈值 "
            f"(total<{max_score}, trend<{demote_trend_score}, pnl<{DEMOTE_PNL_THRESHOLD})"
        )
    else:
        print("   模式: 仅评分，不调池")
    print("=" * 50)

    stock_rows = _get_pool_stock_rows(normalized, limit)
    stocks = [row["ts_code"] for row in stock_rows]
    print(f"\n📊 获取到 {len(stocks)} 只股票")

    if not stocks:
        print("❌ 没有股票需要评分")
        return {'pool': normalized, 'total': 0}

    if normalized == to_db(POOL_RECOMMENDED):
        _supplement_recommended_sentiment(stocks, scorer.effective_trade_date, dry_run=dry_run)

    print(f"\n🔄 开始批量评分...")
    results = _score_stocks_with_cache(stocks, scorer, score_cache)

    data_health = data_health or check_key_index_health(DB_URL, scorer.effective_trade_date)
    _apply_data_health_marker(results, data_health)
    if data_health.get('data_health_risk'):
        print(f"\n⚠️ 数据源健康风险: {format_data_health_warning(data_health)}")

    saved_count = 0
    if not dry_run:
        saved_count = scorer.save_scores_to_db(results)
        print(f"\n💾 已保存 {saved_count} 条三维评分记录")
    else:
        print("\n💾 dry-run，三维评分未写入 stock_score")

    trade_date = scorer.effective_trade_date
    trade_date_str = trade_date.strftime('%Y%m%d')
    pattern_results, pnl_results = _compute_aux_scores(
        results,
        trade_date_str,
        pattern_cache=pattern_cache,
        pnl_cache=pnl_cache,
        concurrent=workers > 1,
    )
    pattern_score_map = {
        item.ts_code: (float(item.score), bool(getattr(item, 'is_valid', True)))
        for item in pattern_results
    }
    pnl_score_map = {
        row['ts_code']: float(row['score'])
        for row in pnl_results
        if row.get('score') is not None
    }
    for result in results:
        if result.ts_code in pattern_score_map:
            trend_score, trend_is_valid = pattern_score_map[result.ts_code]
            result.trending_score = trend_score
            result.trending_is_valid = trend_is_valid
        else:
            # 独立趋势评分缺失/无效时，仅保留展示默认值；调池判定通过 trending_is_valid=False 跳过该维度。
            result.trending_score = result.trending_score or 50.0
            result.trending_is_valid = False
        if result.ts_code in pnl_score_map:
            result.pnl_score = pnl_score_map[result.ts_code]
    pattern_saved = _save_pattern_scores(pattern_results, trade_date, dry_run=dry_run)
    pnl_saved = _save_pnl_scores(pnl_results, dry_run=dry_run)
    print(
        f"📐 趋势评分: 计算 {len(pattern_results)} 只"
        + (f"，入库 {pattern_saved} 条" if not dry_run else "，dry-run 未写库")
    )
    print(
        f"💰 PnL评分: 计算 {len(pnl_results)} 只"
        + (f"，入库 {pnl_saved} 条" if not dry_run else "，dry-run 未写库")
    )

    # 🐛 修复: 将趋势评分同步回 stock_score.trending_score（之前只写了 stock_pattern_score_daily）
    if not dry_run and pattern_results:
        _sync_trending_score_to_stock_score(results, trade_date)

    valid_results = [r for r in results if r.error is None and not r.used_tushare_fallback]
    fallback_results = [r for r in results if r.error is None and r.used_tushare_fallback]
    error_count = len([r for r in results if r.error is not None])
    promoted_results = []
    removed_results = []
    demoted_results = []
    kept_results = []
    non_actionable_results = []
    audit_demoted_results: list[dict[str, Any]] = []

    if fallback_results and normalized in (to_db(POOL_CANDIDATE), to_db(POOL_RECOMMENDED)):
        print(f"\n⚠️  跳过 {len(fallback_results)} 只 fallback 股票调池（仅评分入库）:")
        for r in fallback_results:
            print(f"   - {r.ts_code} ({r.name}): 技术面数据来自 Tushare，为避免数据滞后/失真，本轮跳过调池判定")

    for result in valid_results:
        actionable, actionability_reason = is_score_result_actionable(result)
        if not actionable:
            non_actionable_results.append((result, actionability_reason))
            kept_results.append((result, actionability_reason))
            continue

        if normalized == to_db(POOL_CANDIDATE):
            action, reason = classify_backup_pool_action(
                total_score=result.total_score,
                trending_score=result.trending_score if result.trending_is_valid else None,
                pnl_score=result.pnl_score,
                promote_total_threshold=effective_min_score,
                promote_trend_threshold=promote_trend_score,
                remove_threshold=backup_remove_score,
            )
            if action == 'promote':
                promoted_results.append((result, reason))
            elif action == 'remove':
                removed_results.append((result, reason))
            else:
                kept_results.append((result, reason))
        elif normalized == to_db(POOL_RECOMMENDED):
            action, reason = classify_recommend_pool_action(
                total_score=result.total_score,
                trending_score=result.trending_score if result.trending_is_valid else None,
                pnl_score=result.pnl_score,
                demote_total_threshold=max_score,
                demote_trend_threshold=demote_trend_score,
            )
            if action == 'demote':
                demoted_results.append((result, reason))
            else:
                kept_results.append((result, reason))
        else:
            kept_results.append((result, None))

    print(f"\n📈 评分结果统计:")
    print(f"   总评分: {len(results)}只")
    print(f"   成功: {len(valid_results)}只")
    print(f"   失败: {error_count}只")
    sentiment_data_count = len([r for r in valid_results if getattr(r, 'news_sentiment_present', False)])
    sentiment_default_count = len(valid_results) - sentiment_data_count
    print(f"   情绪数据: 有数据 {sentiment_data_count}只，无数据默认50 {sentiment_default_count}只")
    if non_actionable_results and normalized in (to_db(POOL_CANDIDATE), to_db(POOL_RECOMMENDED)):
        print(f"   跳过调池: {len(non_actionable_results)}只非行动评分")
        for result, reason in non_actionable_results[:10]:
            print(
                f"      - {result.ts_code} ({result.name}): total={result.total_score:.1f}, "
                f"trend={result.trending_score:.1f}, reason={reason}"
            )
    if normalized == to_db(POOL_CANDIDATE):
        print(f"   调入推荐池: {len(promoted_results)}只")
        print(f"   备选池剔除: {len(removed_results)}只")
        print(f"   留在备选池: {len(kept_results)}只")
    elif normalized == to_db(POOL_RECOMMENDED):
        print(f"   调出到备选池: {len(demoted_results)}只")
        print(f"   保留在推荐池: {len(kept_results)}只")
    else:
        print(f"   仅评分保留: {len(kept_results)}只")

    print(f"\n🏆 评分前20名:")
    print(f"{'排名':<6}{'代码':<14}{'名称':<10}{'技术':<8}{'消息':<8}{'情绪源':<10}{'资金':<8}{'基本面':<8}{'趋势':<8}{'盈亏':<8}{'总分':<8}")
    print("-" * 110)

    valid_results.sort(key=lambda x: x.total_score, reverse=True)
    for result in valid_results[:20]:
        name = result.name[:8] if result.name else '-'
        fund = getattr(result, 'fund_score', 50.0)
        sentiment_status = '有数据' if getattr(result, 'news_sentiment_present', False) else '默认50'
        print(
            f"{result.rank:<6}{result.ts_code:<14}{name:<10}{result.tech_score:<8.1f}"
            f"{result.news_score:<8.1f}{sentiment_status:<10}{fund:<8.1f}{result.data_score:<8.1f}"
            f"{result.trending_score:<8.1f}{result.pnl_score:<8.1f}{result.total_score:<8.1f}"
            )

    top_rankings = [
        _serialize_score_result(result, rank=index)
        for index, result in enumerate(valid_results[:20], start=1)
    ]

    if normalized in (to_db(POOL_PORTFOLIO), to_db(POOL_LIVE)):
        if dry_run:
            print(f"\n⏸️  预览模式，未执行额外写库")
        print(f"\n⏭️  {normalized}池仅评分，不执行调池")
    elif not dry_run:
        if removed_results:
            print(f"\n🗑️ 开始备选池剔除: {len(removed_results)}只")
            for result, reason in removed_results:
                remove_from_pool(result.ts_code, normalized)
                print(
                    f"   🗑️ {result.ts_code} ({result.name}): total={result.total_score:.1f}, "
                    f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f} -> 从备选池剔除 (trigger={reason})"
                )

        if promoted_results:
            print(f"\n🔄 开始调入推荐池: {len(promoted_results)}只")
            for result, reason in promoted_results:
                update_stock_pool(
                    result.ts_code,
                    normalized,
                    normalize_pool_type(DEFAULT_DEMOTE_POOL),
                    result.total_score,
                    allow_existing=True,
                    reason_text=(
                        f"自动调入推荐池 total={result.total_score:.1f}, "
                        f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f}, trigger={reason}"
                    ),
                )
                print(
                    f"   ✅ {result.ts_code} ({result.name}): total={result.total_score:.1f}, "
                    f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f} -> 推荐池 (trigger={reason})"
                )

        if demoted_results:
            print(f"\n🔄 开始调出到备选池: {len(demoted_results)}只")
            for result, reason in demoted_results:
                update_stock_pool(
                    result.ts_code,
                    normalized,
                    normalize_pool_type(DEFAULT_PROMOTE_POOL),
                    result.total_score,
                    reason_text=(
                        f"自动调出到备选池 from={normalized}, total={result.total_score:.1f}, "
                        f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f}, trigger={reason}"
                    ),
                )
                print(
                    f"   ⬇️ {result.ts_code} ({result.name}): total={result.total_score:.1f}, "
                    f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f} -> 备选池 (from={normalized}, trigger={reason})"
                )

        if not removed_results and not promoted_results and not demoted_results:
            print(f"\n⏭️  本轮无调池动作")
        else:
            print(f"\n✅ 调池完成!")
    else:
        print(f"\n⏸️  预览模式，未执行调池")
        for result, reason in removed_results[:10]:
            print(
                f"   [预览剔除] {result.ts_code}: total={result.total_score:.1f}, "
                f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f}, trigger={reason}"
            )
        for result, reason in promoted_results[:10]:
            print(
                f"   [预览调入] {result.ts_code}: total={result.total_score:.1f}, "
                f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f}, trigger={reason}"
            )
        for result, reason in demoted_results[:10]:
            print(
                f"   [预览调出] {result.ts_code}: total={result.total_score:.1f}, "
                f"trend={result.trending_score:.1f}, pnl={result.pnl_score:.1f}, trigger={reason}"
            )

    if normalized == to_db(POOL_RECOMMENDED):
        audit_demoted_results = audit_and_demote_active_recommend_pool(
            trade_date=trade_date,
            max_score=max_score,
            demote_trend_score=demote_trend_score,
            dry_run=dry_run,
        )

    summary = {
        'pool': normalized,
        'total': len(results),
        'success': len(valid_results),
        'errors': error_count,
        'pattern_computed': len(pattern_results),
        'pattern_saved': pattern_saved,
        'pnl_computed': len(pnl_results),
        'pnl_saved': pnl_saved,
        'market_sentiment': market_sentiment,
        'news_sentiment_with_data': sentiment_data_count,
        'news_sentiment_default_50': sentiment_default_count,
        'promote_total_threshold': effective_min_score if normalized == to_db(POOL_CANDIDATE) else min_score,
        'market_sentiment_filter': sentiment_filter_reason,
        'promoted': len(promoted_results) if not dry_run else 0,
        'removed_from_backup': len(removed_results) if not dry_run else 0,
        'demoted': (len(demoted_results) + len(audit_demoted_results)) if not dry_run else 0,
        'audit_demoted': len(audit_demoted_results) if not dry_run else 0,
        'kept': len(kept_results),
        'promoted_items': [_serialize_score_result(result, reason) for result, reason in promoted_results],
        'removed_items': [_serialize_score_result(result, reason) for result, reason in removed_results],
        'demoted_items': [_serialize_score_result(result, reason) for result, reason in demoted_results],
        'audit_demoted_items': [
            {
                'ts_code': row.get('ts_code'),
                'name': row.get('name'),
                'total_score': row.get('total_score'),
                'trending_score': row.get('pattern_score'),
                'pnl_score': row.get('pnl_score'),
                'reason': row.get('reason'),
                'hit_count': row.get('hit_count'),
            }
            for row in audit_demoted_results
        ],
        'top_rankings': top_rankings,
    }
    if data_health.get('data_health_risk'):
        summary['data_health_risk'] = True
        summary['data_health'] = data_health
    return summary


def batch_score_and_promote(pool_type: str = DEFAULT_PROMOTE_POOL,
                            limit: int = 500,
                            min_score: float = PROMOTE_TOTAL_THRESHOLD,
                            promote_trend_score: float = PROMOTE_TREND_THRESHOLD,
                            backup_remove_score: float = BACKUP_REMOVE_THRESHOLD,
                            workers: int = 10,
                            dry_run: bool = False):
    return run_enhanced_batch_score(
        pool_type=pool_type,
        limit=limit,
        min_score=min_score,
        promote_trend_score=promote_trend_score,
        backup_remove_score=backup_remove_score,
        workers=workers,
        dry_run=dry_run,
    )


def batch_demote_low_scores(pool_type: str = DEFAULT_DEMOTE_POOL,
                            max_score: float = DEMOTE_TOTAL_THRESHOLD,
                            demote_trend_score: float = DEMOTE_TREND_THRESHOLD,
                            workers: int = 10,
                            dry_run: bool = False):
    return run_enhanced_batch_score(
        pool_type=pool_type,
        limit=0,
        max_score=max_score,
        demote_trend_score=demote_trend_score,
        workers=workers,
        dry_run=dry_run,
    )


def _run_pool_scoring_sequence(
    pools_to_run: list[str],
    limit: int,
    min_score: float,
    promote_trend_score: float,
    backup_remove_score: float,
    max_score: float,
    demote_trend_score: float,
    workers: int,
    dry_run: bool,
) -> list[dict]:
    """Run three scoring systems for the requested pools with shared caches."""
    shared_scorer = BatchStockScoring(max_workers=workers, prefetch_latest_pnl=False)
    score_cache: dict[str, ScoreResult] = {}
    pattern_cache: dict[str, object] = {}
    pnl_cache: dict[str, dict] = {}
    data_health = check_key_index_health(DB_URL, shared_scorer.effective_trade_date)

    results = []
    for pool_type in pools_to_run:
        results.append(
            run_enhanced_batch_score(
                pool_type=pool_type,
                limit=limit,
                min_score=min_score,
                promote_trend_score=promote_trend_score,
                backup_remove_score=backup_remove_score,
                max_score=max_score,
                demote_trend_score=demote_trend_score,
                workers=workers,
                dry_run=dry_run,
                scorer=shared_scorer,
                score_cache=score_cache,
                pattern_cache=pattern_cache,
                pnl_cache=pnl_cache,
                data_health=data_health,
            )
        )

    trade_date_str = shared_scorer.effective_trade_date.strftime('%Y%m%d')
    trade_pnl_results = _compute_trade_pnl_results(trade_date_str, pnl_cache=pnl_cache)
    if trade_pnl_results:
        trade_pnl_saved = _save_pnl_scores(trade_pnl_results, dry_run=dry_run)
        print(
            f"💰 当日交易PnL评分: 计算 {len(trade_pnl_results)} 只"
            + (f"，入库 {trade_pnl_saved} 条" if not dry_run else "，dry-run 未写库")
        )
    if not dry_run:
        warn_missing_pnl_score_coverage(trade_date_str)

    # ── 全池统一 total_score 拉伸 ─────────────────────────────────
    # 四池逐池评分/入库时，total 用各池子集基准做了 z-score 拉伸；此处用全部已评分
    # 股票的统一基准重拉一次 total_score，消除持仓(小池)/备选(大池)基准不一致，
    # 并把被加权平均压缩的分布(SD≈6.5)展开为全分布(SD≈13.3)。变换单调不改变池内排序，
    # 故此前各池已完成的调池判定仍然有效。拉伸后轻量 UPDATE stock_score.total_score。
    all_cached = list(score_cache.values())
    if len(all_cached) >= 2:
        stretch_total_scores(all_cached)
        if not dry_run:
            refreshed = shared_scorer.refresh_total_scores_to_db(all_cached)
            print(
                f"📐 全池统一 total 拉伸: {len(all_cached)} 只, "
                f"入库刷新 {refreshed} 条"
            )

    # ── 大盘方向概率预计算 ────────────────────────────────────────
    if not dry_run:
        try:
            from skills.SupremeFormless.scoring.market_direction import compute_and_save_market_direction
            md = compute_and_save_market_direction(trade_date_str)
            print(
                f"📈 大盘方向: {md['direction']} {md['probability']}% "
                f"(composite={md['composite_score']}, breadth={md['breadth_score']})"
            )
        except Exception as exc:
            print(f"⚠️ 大盘方向预计算失败: {exc}")

    return results


def main():
    explicit_pool = any(arg == '--pool' or arg.startswith('--pool=') for arg in sys.argv[1:])
    parser = argparse.ArgumentParser(
        description='大象无形 - 批量评分与池管理',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python batch_score_promote.py
  python batch_score_promote.py --pool 持仓 --limit 50
  python batch_score_promote.py --pool 实盘 --dry-run
  python batch_score_promote.py --pool 备选 --limit 100 --dry-run
  python batch_score_promote.py --pool 备选 --workers 20
  python batch_score_promote.py --demote --pool 推荐 --max-score 70 --demote-trend-score 75
        """
    )

    parser.add_argument('--pool', type=str, default=None,
                       choices=POOL_CLI_CHOICES + list(ALL_POOL_CHOICES),
                       help='指定则仅运行该股票池；all/全部 表示四池全量评分')
    parser.add_argument('--limit', type=int, default=0,
                       help='评分数量限制 (默认: 0 不限制)')
    parser.add_argument('--min-score', type=float, default=PROMOTE_TOTAL_THRESHOLD,
                       help='三维调入阈值 total>=x (默认: 80)')
    parser.add_argument('--promote-trend-score', type=float, default=PROMOTE_TREND_THRESHOLD,
                       help='趋势调入阈值 trend>=x (默认: 80)')
    parser.add_argument('--backup-remove-score', type=float, default=BACKUP_REMOVE_THRESHOLD,
                       help='备选池剔除阈值 total<x (默认: 60)')
    parser.add_argument('--max-score', type=float, default=DEMOTE_TOTAL_THRESHOLD,
                       help=f'三维调出阈值 total<x (默认: {DEMOTE_TOTAL_THRESHOLD})')
    parser.add_argument('--demote-trend-score', type=float, default=DEMOTE_TREND_THRESHOLD,
                       help=f'趋势调出阈值 trend<x (默认: {DEMOTE_TREND_THRESHOLD})')
    parser.add_argument('--workers', type=int, default=10,
                       help='并发数 (默认: 10)')
    parser.add_argument('--demote', action='store_true',
                       help='执行低分调出模式')
    parser.add_argument('--dry-run', action='store_true',
                       help='预览模式，不实际调仓')

    args = parser.parse_args()
    if explicit_pool and args.pool in ALL_POOL_CHOICES:
        pools_to_run = get_default_full_score_pools()
    elif explicit_pool:
        pools_to_run = [normalize_pool_type(args.pool)]
    elif args.demote:
        pools_to_run = [normalize_pool_type(DEFAULT_DEMOTE_POOL)]
    else:
        pools_to_run = get_default_full_score_pools()

    results = _run_pool_scoring_sequence(
        pools_to_run=pools_to_run,
        limit=args.limit,
        min_score=args.min_score,
        promote_trend_score=args.promote_trend_score,
        backup_remove_score=args.backup_remove_score,
        max_score=args.max_score,
        demote_trend_score=args.demote_trend_score,
        workers=args.workers,
        dry_run=args.dry_run,
    )

    print("\n" + "=" * 50)
    print("📊 执行完成!")
    print("=" * 50)
    for result in results:
        print(
            f"   {result.get('pool')}: total={result.get('total', 0)}, "
            f"success={result.get('success', 0)}, "
            f"promoted={result.get('promoted', 0)}, "
            f"removed={result.get('removed_from_backup', 0)}, "
            f"demoted={result.get('demoted', 0)}"
        )



if __name__ == '__main__':
    main()
