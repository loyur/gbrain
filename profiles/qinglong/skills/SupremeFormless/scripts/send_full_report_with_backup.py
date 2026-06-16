#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成并发送 SupremeFormless 五段报告。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

CURRENT_FILE = Path(__file__).resolve()
DAYIN_ROOT = CURRENT_FILE.parents[1]
PREFLIGHT_SCRIPT = DAYIN_ROOT / 'scripts' / 'preflight_check.py'


def _bootstrap_preflight() -> None:
    result = subprocess.run([sys.executable, str(PREFLIGHT_SCRIPT), '--json'], capture_output=True, text=True)
    if result.returncode != 0:
        if result.stdout:
            print(result.stdout.strip())
        if result.stderr:
            print(result.stderr.strip(), file=sys.stderr)
        else:
            print('[sf-preflight] preflight failed', file=sys.stderr)
        raise SystemExit(result.returncode)


_bootstrap_preflight()

import argparse
import json
import os
import re
import tempfile
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from json import JSONDecodeError
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError

import psycopg
from psycopg.rows import dict_row


CURRENT_FILE = Path(__file__).resolve()
DAYIN_ROOT = CURRENT_FILE.parents[1]
WORKSPACE_ROOT = DAYIN_ROOT.parents[1]
MEMORY_DIR = WORKSPACE_ROOT / 'memory'
SF_ROOT = SKILL_ROOT
for _path in (WORKSPACE_ROOT, SF_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.portfolio_risk import evaluate_portfolio_risk, render_portfolio_risk_lines
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.sync.tasks.holding_price_sync import _fetch_latest_close_map, _needs_latest_close_fallback
from skills.SupremeFormless.data.sync.tasks.realtime_price import fetch_realtime_price_values
from skills.SupremeFormless.modules.operations.pre_trade_checks import build_buy_checklist
from skills.SupremeFormless.modules.operations.position_operation_log import ensure_schema as ensure_position_operation_schema
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown
from skills.SupremeFormless.qmt.qmt_snapshot import calculate_cash_from_trade_records
from skills.SupremeFormless.backtest.trade_plan_backtest import (
    ensure_schema as ensure_trade_plan_backtest_schema,
    evaluate_trade_plan,
    fetch_trade_plan_backtest_summary,
    sync_recent_trade_plan_backtests,
)

POSITIVE_KEYWORDS = ['涨停', '增长', '中标', '回购', '增持', '突破', '利好', '订单', '高景气', '走强']
NEGATIVE_KEYWORDS = ['减持', '处罚', '问询', '立案', '亏损', '下滑', '暴雷', '停牌', '风险提示', '商誉减值']


@dataclass
class ModuleResult:
    module: str
    status: str  # OK / FAIL / SKIP
    message: str
    requested: bool


@dataclass
class EmailSendResult:
    ok: bool
    returncode: int | None
    message: str
    stdout: str = ''
    stderr: str = ''


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file(SF_ROOT / '.env')


def get_conn() -> psycopg.Connection:
    return psycopg.connect(get_db_url())


def fmt_num(value: float | None, digits: int = 2, dash: str = '—') -> str:
    if value is None:
        return dash
    return f'{value:.{digits}f}'


def fmt_pct(value: float | None, digits: int = 1, dash: str = '—') -> str:
    if value is None:
        return dash
    return f'{value:.{digits}f}%'


def fmt_money(value: float | None, digits: int = 0, dash: str = '—') -> str:
    if value is None:
        return dash
    return f'{value:,.{digits}f}'


def _normalize_stock_codes(raw_codes: Any) -> list[str]:
    if raw_codes is None:
        return []
    if isinstance(raw_codes, list):
        return [normalize_ts_code(code) for code in raw_codes if normalize_ts_code(code)]
    if isinstance(raw_codes, str):
        text = raw_codes.strip()
        if not text:
            return []
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                return [normalize_ts_code(code) for code in loaded if normalize_ts_code(code)]
        except Exception:
            pass
        return [normalize_ts_code(part) for part in re.split(r'[,，\s]+', text) if normalize_ts_code(part)]
    return []


def _pick_first_float(*values: Any) -> float | None:
    for value in values:
        if value is None or value == '':
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def fetch_latest_price_map(conn: psycopg.Connection, codes: Iterable[str]) -> dict[str, float]:
    normalized_codes = [normalize_ts_code(code) for code in codes if normalize_ts_code(code)]
    if not normalized_codes:
        return {}

    realtime_prices = fetch_realtime_price_values(normalized_codes)
    missing_codes = [code for code in normalized_codes if _needs_latest_close_fallback(realtime_prices, code)]
    latest_close_prices: dict[str, float] = {}
    if missing_codes:
        with conn.cursor() as cur:
            latest_close_prices = _fetch_latest_close_map(cur, missing_codes)

    price_map: dict[str, float] = {}
    for code in normalized_codes:
        price = realtime_prices.get(code)
        if _needs_latest_close_fallback(realtime_prices, code):
            price = latest_close_prices.get(code)
        if price is not None and price > 0:
            price_map[code] = float(price)
    return price_map


def fetch_latest_financial_map(conn: psycopg.Connection, codes: Iterable[str]) -> dict[str, dict[str, float | None]]:
    normalized_codes = [normalize_ts_code(code) for code in codes if normalize_ts_code(code)]
    if not normalized_codes:
        return {}

    result: dict[str, dict[str, float | None]] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.stock_daily_basic')")
        daily_basic_exists = bool((cur.fetchone() or [None])[0])
        cur.execute("SELECT to_regclass('public.stock_fina_indicator')")
        fina_exists = bool((cur.fetchone() or [None])[0])

        if daily_basic_exists:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code)
                    ts_code, trade_date, pe, pe_ttm, pb
                FROM public.stock_daily_basic
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC
                """,
                (normalized_codes,),
            )
            for ts_code, trade_date, pe, pe_ttm, pb in cur.fetchall():
                code = normalize_ts_code(ts_code)
                if not code:
                    continue
                result[code] = {
                    'pe': _pick_first_float(pe),
                    'pe_ttm': _pick_first_float(pe_ttm),
                    'pb': _pick_first_float(pb),
                    'roe': None,
                    'daily_trade_date': str(trade_date) if trade_date is not None else None,
                    'fina_end_date': None,
                }

        if fina_exists:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code)
                    ts_code, end_date, roe, roe_wa, roe_dt
                FROM public.stock_fina_indicator
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, end_date DESC
                """,
                (normalized_codes,),
            )
            for ts_code, end_date, roe, roe_wa, roe_dt in cur.fetchall():
                code = normalize_ts_code(ts_code)
                if not code:
                    continue
                entry = result.setdefault(
                    code,
                    {
                        'pe': None,
                        'pe_ttm': None,
                        'pb': None,
                        'roe': None,
                        'daily_trade_date': None,
                        'fina_end_date': None,
                    },
                )
                entry['roe'] = _pick_first_float(roe, roe_wa, roe_dt)
                entry['fina_end_date'] = str(end_date) if end_date is not None else None

    return result


def _fetch_cash_amount_from_db(conn: psycopg.Connection) -> float:
    return float(read_cash_breakdown(conn).own_cash)


def _fetch_cash_breakdown_from_db(conn: psycopg.Connection) -> dict[str, float | bool]:
    return read_cash_breakdown(conn).as_float_dict()


def fetch_holdings(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], float, dict[str, float | bool]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                ts_code,
                name,
                filled_shares AS shares,
                cost_price,
                current_price,
                0 AS pnl,
                0 AS pnl_pct,
                0 AS pe,
                0 AS pe_ttm,
                0 AS pb,
                0 AS roe
            FROM sf.live_trading_pool
            WHERE status = 'holding'
              AND COALESCE(filled_shares, 0) > 0
            ORDER BY ts_code
            """
        )
        rows = [dict(row) for row in cur.fetchall()]

    cash_breakdown = _fetch_cash_breakdown_from_db(conn)
    try:
        from skills.SupremeFormless.qmt.qmt_snapshot import get_cash_from_db

        cash_amount = float(get_cash_from_db())
        cash_breakdown['own_cash'] = max(cash_amount, 0.0)
        if cash_amount < 0:
            cash_breakdown['margin_used'] = max(float(cash_breakdown.get('margin_used') or 0.0), abs(cash_amount))
        cash_breakdown['net_cash'] = float(cash_breakdown.get('own_cash') or 0.0) - float(cash_breakdown.get('margin_used') or 0.0)
    except Exception:
        cash_amount = float(cash_breakdown.get('own_cash') or 0.0)

    codes = [normalize_ts_code(row.get('ts_code')) for row in rows if normalize_ts_code(row.get('ts_code'))]
    latest_price_map = fetch_latest_price_map(conn, codes)
    latest_financial_map = fetch_latest_financial_map(conn, codes)

    holdings: list[dict[str, Any]] = []
    total_market_value = 0.0
    for row in rows:
        code = normalize_ts_code(row.get('ts_code'))
        if not code:
            continue
        shares = int(float(row.get('shares') or 0) or 0)
        cost_price = _pick_first_float(row.get('cost_price'))
        db_current_price = _pick_first_float(row.get('current_price'))
        current_price = latest_price_map.get(code) or db_current_price
        effective_price = current_price if current_price is not None else cost_price
        market_value = shares * effective_price if (shares > 0 and effective_price is not None) else None
        pnl_value = (
            shares * (current_price - cost_price)
            if (current_price is not None and cost_price is not None)
            else _pick_first_float(row.get('pnl'))
        )
        pnl_pct = (
            (current_price - cost_price) / cost_price * 100.0
            if (current_price is not None and cost_price not in (None, 0))
            else _pick_first_float(row.get('pnl_pct'))
        )
        financials = latest_financial_map.get(code, {})
        pe = _pick_first_float(row.get('pe'), financials.get('pe'))
        pe_ttm = _pick_first_float(row.get('pe_ttm'), financials.get('pe_ttm'))
        pb = _pick_first_float(row.get('pb'), financials.get('pb'))
        roe = _pick_first_float(row.get('roe'), financials.get('roe'))
        total_market_value += market_value or 0.0
        holdings.append(
            {
                'ts_code': code,
                'name': row.get('name') or code,
                'shares': shares,
                'cost_price': cost_price,
                'current_price': current_price,
                'market_value': market_value,
                'pnl': pnl_value,
                'pnl_pct': pnl_pct,
                'pe': pe,
                'pe_ttm': pe_ttm,
                'pb': pb,
                'roe': roe,
                'weight_pct': None,
            }
        )

    total_assets = total_market_value + float(cash_breakdown.get('own_cash') or cash_amount or 0.0)
    for item in holdings:
        market_value = item['market_value']
        item['weight_pct'] = (market_value / total_assets * 100) if (market_value is not None and total_assets > 0) else None

    holdings.sort(key=lambda item: item['market_value'] or 0.0, reverse=True)
    return holdings, float(cash_amount or 0.0), cash_breakdown


def fetch_live_trading_pool(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], float]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ts_code, name, filled_shares, cost_price, current_price, status
            FROM sf.live_trading_pool
            WHERE status = 'holding'
              AND COALESCE(filled_shares, 0) > 0
            ORDER BY id DESC
            """
        )
        pool_rows = cur.fetchall()
        live_cash = calculate_cash_from_trade_records(conn)

        latest_price_map: dict[str, float] = {}
        normalized_codes = [normalize_ts_code(row[0]) for row in pool_rows if normalize_ts_code(row[0])]
        if normalized_codes:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code) ts_code, latest_price
                FROM public.stock_realtime
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC, update_time DESC
                """,
                (normalized_codes,),
            )
            for ts_code, latest_price in cur.fetchall():
                code = normalize_ts_code(ts_code)
                if code and latest_price is not None:
                    latest_price_map[code] = float(latest_price)

            missing_codes = [code for code in normalized_codes if code not in latest_price_map]
            if missing_codes:
                cur.execute(
                    """
                    SELECT DISTINCT ON (ts_code) ts_code, close
                    FROM public.stock_daily
                    WHERE ts_code = ANY(%s)
                    ORDER BY ts_code, trade_date DESC
                    """,
                    (missing_codes,),
                )
                for ts_code, close_price in cur.fetchall():
                    code = normalize_ts_code(ts_code)
                    if code and close_price is not None:
                        latest_price_map[code] = float(close_price)

    holdings: list[dict[str, Any]] = []
    total_market_value = 0.0
    # Enrich with pe/pb/roe financial data
    normalized_codes_for_financial = [normalize_ts_code(row[0]) for row in pool_rows if normalize_ts_code(row[0])]
    latest_financial_map = {}
    if normalized_codes_for_financial:
        latest_financial_map = fetch_latest_financial_map(conn, normalized_codes_for_financial)
    for row in pool_rows:
        ts_code, name, filled_shares, cost_price_raw, current_price_raw, status = row
        code = normalize_ts_code(ts_code)
        shares = int(filled_shares or 0)
        cost_price = float(cost_price_raw) if cost_price_raw is not None else None
        current_price = (
            float(current_price_raw)
            if current_price_raw is not None
            else latest_price_map.get(code)
        )
        effective_price = current_price if current_price is not None else cost_price
        market_value = (effective_price * shares) if (effective_price is not None and shares > 0) else None
        pnl_value = None
        pnl_pct = None
        if current_price is not None and cost_price is not None:
            pnl_value = (current_price - cost_price) * shares
            pnl_pct = (current_price - cost_price) / cost_price * 100.0
        financials = latest_financial_map.get(code, {})
        total_market_value += market_value or 0.0
        holdings.append(
            {
                'ts_code': code,
                'name': name or code,
                'shares': shares,
                'cost_price': cost_price,
                'current_price': current_price,
                'market_value': market_value,
                'pnl': pnl_value,
                'pnl_pct': pnl_pct,
                'pe': financials.get('pe'),
                'pe_ttm': financials.get('pe_ttm'),
                'pb': financials.get('pb'),
                'roe': financials.get('roe'),
                'status': status,
            }
        )

    total_assets = total_market_value + live_cash
    for item in holdings:
        market_value = item['market_value']
        item['weight_pct'] = (market_value / total_assets * 100) if (market_value is not None and total_assets > 0) else None

    holdings.sort(key=lambda item: item['market_value'] or 0.0, reverse=True)
    return holdings, live_cash




def fetch_scores(conn: psycopg.Connection, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
    code_list = [normalize_ts_code(code) for code in codes if normalize_ts_code(code)]
    if not code_list:
        return {}

    result: dict[str, dict[str, Any]] = {}
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    ts_code,
                    score_date AS trade_date,
                    tech_score,
                    fund_score,
                    data_score,
                    news_score,
                    four_dim_score AS total_score,
                    COALESCE(pattern_score, trending_score) AS trend_score,
                    pnl_score,
                    pattern_date,
                    pnl_date
                FROM public.v_pool_score_summary
                WHERE ts_code = ANY(%s)
                """,
                (code_list,),
            )
            for row in cur.fetchall():
                result[normalize_ts_code(row['ts_code'])] = {
                    'trade_date': str(row.get('trade_date') or ''),
                    'tech_score': float(row.get('tech_score') or 50),
                    'fund_score': float(row.get('fund_score') or 50),
                    'data_score': float(row.get('data_score') or 50),
                    'news_score': float(row.get('news_score') or 50),
                    'total_score': float(row.get('total_score') or 50),
                    'trend_score': float(row.get('trend_score') or 50),
                    'pnl_score': float(row.get('pnl_score') or 50),
                    'pattern_date': str(row.get('pattern_date') or ''),
                    'pnl_date': str(row.get('pnl_date') or ''),
                    'dimension_details': {},
                    'fallback_flags': [],
                }
    except Exception:
        result = {}

    missing_codes = [code for code in code_list if code not in result]
    if missing_codes:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code)
                    ts_code, trade_date, tech_score, fund_score, data_score, news_score,
                    total_score, trending_score, dimension_details, fallback_flags
                FROM stock_score
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC, created_at DESC, id DESC
                """,
                (missing_codes,),
            )
            rows = cur.fetchall()

        for row in rows:
            ts_code, trade_date, tech, fund, data, news, total, trend, dimension_details, fallback_flags = row
            result[normalize_ts_code(ts_code)] = {
                'trade_date': str(trade_date),
                'tech_score': float(tech or 50),
                'fund_score': float(fund or 50),
                'data_score': float(data or 50),
                'news_score': float(news or 50),
                'total_score': float(total or 50),
                'trend_score': float(trend or 50),
                'pnl_score': 50.0,
                'dimension_details': dimension_details or {},
                'fallback_flags': fallback_flags or [],
            }
    return result


def fetch_recent_news(conn: psycopg.Connection, holdings: list[dict[str, Any]], days: int = 3) -> list[dict[str, Any]]:
    cutoff = datetime.now() - timedelta(days=days)
    holding_codes = {item['ts_code'] for item in holdings}
    holding_names = {item['name'] for item in holdings}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, content, stock_codes, stock_names, source, COALESCE(pub_date, created_at) AS ts
            FROM news_data
            WHERE COALESCE(pub_date, created_at) >= %s
            ORDER BY COALESCE(pub_date, created_at) DESC, id DESC
            LIMIT 300
            """,
            (cutoff,),
        )
        rows = cur.fetchall()

    news_items: list[dict[str, Any]] = []
    for row in rows:
        news_id, title, content, stock_codes, stock_names, source, ts = row
        codes = set(_normalize_stock_codes(stock_codes))
        names = set(stock_names or []) if isinstance(stock_names, list) else set()
        title_text = str(title or '')
        content_text = str(content or '')
        matched = sorted(codes & holding_codes)
        if not matched:
            for holding in holdings:
                if holding['name'] and (holding['name'] in title_text or holding['name'] in content_text or holding['name'] in names):
                    matched.append(holding['ts_code'])
        if not matched:
            continue
        news_items.append(
            {
                'id': news_id,
                'title': title_text.strip(),
                'content': content_text.strip(),
                'source': source or 'unknown',
                'ts': ts,
                'matched_codes': sorted(set(matched)),
            }
        )
    return news_items


def classify_sentiment(text: str) -> str:
    pos = sum(1 for kw in POSITIVE_KEYWORDS if kw in text)
    neg = sum(1 for kw in NEGATIVE_KEYWORDS if kw in text)
    if neg > pos:
        return '偏空'
    if pos > neg:
        return '偏多'
    return '中性'


def _extract_trade_plan(score: dict[str, Any]) -> dict[str, Any]:
    details = score.get('dimension_details') or {}
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except Exception:
            details = {}
    if not isinstance(details, dict):
        return {}
    trade_plan = details.get('trade_plan') or ((details.get('tech') or {}).get('trade_plan') or {})
    return trade_plan if isinstance(trade_plan, dict) else {}


def _normalize_checklist_sentiment(value: str) -> str:
    text = str(value or '').strip()
    if text in {'偏多', '看多'}:
        return 'positive'
    if text in {'偏空', '看空'}:
        return 'negative'
    lowered = text.lower()
    if lowered in {'positive', 'bullish'}:
        return 'positive'
    if lowered in {'negative', 'bearish'}:
        return 'negative'
    return 'neutral'


def _parse_reason_blob(text: Any) -> list[str]:
    raw = str(text or '').strip()
    if not raw:
        return []
    parts = [segment.strip('：:；;，, ') for segment in re.split(r'[；;\n]+', raw) if segment.strip()]
    return [part for part in parts if part]


def _build_trade_plan_missing_summary(row: dict[str, Any], validation: dict[str, Any]) -> tuple[str, list[str]]:
    recommendation_bits = []
    reason_summary = str(row.get('reason_summary') or '').strip()
    recommendation_reason = str(row.get('recommendation_reason') or '').strip()
    final_recommendation = str(row.get('final_recommendation') or '').strip()
    risk_level = str(row.get('risk_level') or '').strip()
    stop_loss_rule = str(row.get('stop_loss_rule') or '').strip()
    stop_loss_price = row.get('stop_loss_price')

    if final_recommendation:
        recommendation_bits.append(f'当时建议：{final_recommendation}')
    if risk_level:
        recommendation_bits.append(f'风险等级：{risk_level}')
    if stop_loss_rule:
        recommendation_bits.append(f'止损规则：{stop_loss_rule}')
    elif stop_loss_price is not None:
        recommendation_bits.append(f'止损价：{fmt_num(stop_loss_price, 2)}')

    reason_candidates = _parse_reason_blob(reason_summary)[:2] or _parse_reason_blob(recommendation_reason)[:2]
    fallback_reason = '；'.join(reason_candidates) if reason_candidates else '未找到 trade_plan，建议在入场时补充计划字段（买点/止损/止盈/持有期）。'
    summary = '；'.join(recommendation_bits + [fallback_reason]) if recommendation_bits else fallback_reason

    reasons = validation.get('reasons') or []
    normalized_reasons = [str(item) for item in reasons if str(item).strip()]
    if not normalized_reasons:
        normalized_reasons = ['当前信号未记录 trade_plan，建议在入场时补充。']
    else:
        normalized_reasons = [
            '当前信号未记录 trade_plan，建议在入场时补充。' if '未找到 trade_plan' in item else item
            for item in normalized_reasons
        ]
    if reason_candidates:
        normalized_reasons.append(f"可回看当时推荐理由：{'；'.join(reason_candidates)}")
    return summary, normalized_reasons[:4]


def _load_trade_plan_validation_rows(conn: psycopg.Connection, limit: int = 5) -> list[dict[str, Any]]:
    ensure_position_operation_schema(conn, commit=False)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                pol.ts_code,
                pol.name,
                pol.price,
                pol.trade_date,
                pol.recommendation_snapshot_id,
                rs.reason_summary,
                rs.recommendation_reason,
                rs.final_recommendation,
                rs.risk_level,
                rs.stop_loss_rule,
                rs.stop_loss_price,
                rs.report_excerpt,
                COALESCE(pol.trade_time, pol.created_at, pol.trade_date::timestamp) AS event_time
            FROM position_operation_log pol
            LEFT JOIN recommendation_snapshot rs
              ON rs.id = pol.recommendation_snapshot_id
            WHERE pol.operation_type IN ('buy', 'add', 'swap_in')
              AND pol.recommendation_snapshot_id IS NOT NULL
            ORDER BY event_time DESC, pol.id DESC
            LIMIT %s
            """,
            (limit,),
        )
        return [dict(row) for row in cur.fetchall()]


def _build_trade_plan_validation_items(conn: psycopg.Connection, limit: int = 5) -> list[dict[str, Any]]:
    rows = _load_trade_plan_validation_rows(conn, limit=limit)
    if not rows:
        return []

    scores = fetch_scores(conn, [row.get('ts_code') for row in rows])
    items: list[dict[str, Any]] = []
    for row in rows:
        code = normalize_ts_code(row.get('ts_code'))
        score = scores.get(code, {})
        snapshot_id = _extract_recommendation_snapshot_id(row, score)
        if not snapshot_id:
            continue
        try:
            validation = evaluate_trade_plan(snapshot_id, {'ts_code': code}, conn=conn, persist=True)
        except Exception as exc:  # pragma: no cover - 报告侧兜底，避免单条数据拖垮整段
            validation = {
                'recommendation_snapshot_id': snapshot_id,
                'ts_code': code,
                'verdict': 'fail',
                'passed': False,
                'reasons': [f'AI 验证异常：{exc}'],
                'summary': f'AI 验证异常：{exc}',
                'trade_plan': {},
                'backtest_result': None,
            }

        missing_trade_plan = not bool((validation or {}).get('trade_plan'))
        if missing_trade_plan:
            improved_summary, improved_reasons = _build_trade_plan_missing_summary(row, validation)
            validation = {
                **validation,
                'summary': improved_summary,
                'reasons': improved_reasons,
                'missing_trade_plan': True,
            }
        else:
            validation = {
                **validation,
                'missing_trade_plan': False,
            }

        items.append(
            {
                'name': row.get('name') or code,
                'ts_code': code,
                'trade_date': row.get('trade_date'),
                'recommendation_snapshot_id': snapshot_id,
                'row': row,
                'validation': validation,
            }
        )
    return items


def _build_trade_plan_missing_aggregate(items: list[dict[str, Any]]) -> list[str]:
    missing_items = [item for item in items if (item.get('validation') or {}).get('missing_trade_plan')]
    if not missing_items:
        return []
    latest = missing_items[0]
    latest_row = latest.get('row') or {}
    latest_reason_bits = _parse_reason_blob(latest_row.get('reason_summary'))[:2] or _parse_reason_blob(latest_row.get('recommendation_reason'))[:2]
    lines = [
        f"- 最近 {len(missing_items)} 条带 snapshot 的买入/加仓信号均未记录 trade_plan 字段。",
        '- 当前回测链路会优先回查 signal_event.metadata → signal_snapshot.details → stock_score.dimension_details，但本批样本均未命中。',
    ]
    if latest_reason_bits:
        lines.append(f"- 最近一条可回看的推荐理由：{'；'.join(latest_reason_bits)}")
    lines.append('- 建议：后续在入场时至少补齐 planned_entry / stop_loss / take_profit / holding_period_days。')
    return lines


def _extract_recommendation_snapshot_id(row: dict[str, Any], score: dict[str, Any]) -> str | None:
    candidates = [
        row.get('recommendation_snapshot_id'),
        ((score.get('dimension_details') or {}).get('recommendation_snapshot_id') if isinstance(score.get('dimension_details'), dict) else None),
        score.get('recommendation_snapshot_id'),
    ]
    for value in candidates:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None



def build_section_trade_plan_validations(live_holdings: list[dict[str, Any]], limit: int = 5) -> str:
    live_codes = {item['ts_code'] for item in live_holdings}
    with get_conn() as conn:
        validations = _build_trade_plan_validation_items(conn, limit=limit)

    # Filter to only show stocks currently in live_trading_pool
    validations = [v for v in validations if v['ts_code'] in live_codes]

    lines = ['## 2.7 trade_plan AI验证', '']
    if not validations:
        lines.append('- 近期暂无带 recommendation_snapshot_id 的当前持仓买入/加仓记录，无法执行 AI 验证。')
        return '\n'.join(lines)

    aggregate_lines = _build_trade_plan_missing_aggregate(validations)
    if aggregate_lines:
        lines.extend(aggregate_lines)
        lines.append('')

    for item in validations:
        validation = item['validation'] or {}
        verdict = 'PASS' if validation.get('passed') else 'FAIL'
        emoji = '✅' if validation.get('passed') else '❌'
        reasons = validation.get('reasons') or []
        lines.append(f"**{item['name']}（{item['ts_code']}）** {emoji} {verdict}")
        lines.append(f"- 交易日期：{item.get('trade_date') or '—'}")
        lines.append(f"- 结论：{validation.get('summary') or '—'}")
        if reasons:
            lines.append(f"- 说明：{'；'.join(str(r) for r in reasons[:4])}")
        backtest_result = validation.get('backtest_result') or {}
        if backtest_result:
            lines.append(
                "- 回测结果：状态={status}；计划买点={entry}；止损={stop}；止盈={tp}".format(
                    status=backtest_result.get('result_status') or '—',
                    entry=fmt_num(backtest_result.get('planned_entry'), 2),
                    stop=fmt_num(backtest_result.get('stop_loss_price'), 2),
                    tp=fmt_num(backtest_result.get('take_profit_price'), 2),
                )
            )
        lines.append('')
    return '\n'.join(lines).rstrip()



def fetch_recent_buy_operations(conn: psycopg.Connection, holdings: list[dict[str, Any]], cash: float, limit: int = 5) -> list[dict[str, Any]]:
    ensure_position_operation_schema(conn, commit=False)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                pol.ts_code,
                pol.name,
                pol.quantity,
                pol.price,
                pol.trade_date,
                COALESCE(pol.trade_time, pol.created_at, pol.trade_date::timestamp) AS event_time,
                rs.risk_level
            FROM position_operation_log pol
            LEFT JOIN recommendation_snapshot rs
              ON rs.id = pol.recommendation_snapshot_id
            WHERE pol.operation_type IN ('buy', 'add', 'swap_in')
            ORDER BY event_time DESC, pol.id DESC
            LIMIT %s
            """,
            (limit,),
        )
        rows = [dict(row) for row in cur.fetchall()]

    if not rows:
        return []

    scores = fetch_scores(conn, [row['ts_code'] for row in rows])
    news_items = fetch_recent_news(conn, holdings)

    total_market_value = sum((item.get('market_value') or 0.0) for item in holdings)
    total_assets = total_market_value + cash
    total_position = (total_market_value / total_assets * 100) if total_assets > 0 else 0.0

    news_by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in news_items:
        for code in item.get('matched_codes', []):
            news_by_code[code].append(item)

    operations: list[dict[str, Any]] = []
    for row in rows:
        code = normalize_ts_code(row.get('ts_code'))
        score = scores.get(code, {})
        trade_plan = _extract_trade_plan(score)
        related_news = news_by_code.get(code, [])
        sentiment_text = classify_sentiment(' '.join((item['title'] + ' ' + item['content']) for item in related_news)) if related_news else '中性'
        operations.append(
            {
                'ts_code': code,
                'name': row.get('name') or code,
                'price': float(row.get('price') or 0.0),
                'trade_date': row.get('trade_date'),
                'event_time': row.get('event_time'),
                'bias_pct': float(trade_plan.get('bias_pct') or 0.0),
                'total_score': score.get('total_score'),
                'total_position': total_position,
                'risk_level': row.get('risk_level') or 'medium',
                'news_count': len(related_news),
                'sentiment': _normalize_checklist_sentiment(sentiment_text),
            }
        )
    return operations


def build_section_trade_checklists(holdings: list[dict[str, Any]], cash: float, limit: int = 5) -> str:
    """从最近操作日志生成操作检查清单 section。

    输出结构：每只股票合并为一行，列出关键指标 + 结论（避免重复大段文字）。
    """
    with get_conn() as conn:
        recent_ops = fetch_recent_buy_operations(conn, holdings, cash, limit=limit)

    # Filter to only show operations on stocks currently in live_trading_pool
    live_codes = {item['ts_code'] for item in holdings}
    recent_ops = [op for op in recent_ops if op['ts_code'] in live_codes]

    lines = ['## 操作检查清单', '']
    if not recent_ops:
        lines.append('- 近期暂无当前持仓的买入/加仓操作日志。')
        return '\n'.join(lines)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for op in recent_ops:
        grouped.setdefault(op['ts_code'], []).append(op)

    lines.append('| 股票 | 最近成交价 | 乖离% | 总分 | 风险 | 新闻 | 总仓位 | 结论 |')
    lines.append('|------|------------|------|------|------|------|--------|------|')

    for ts_code, ops in grouped.items():
        first = ops[0]
        checklist = build_buy_checklist(
            ts_code=ts_code,
            price=first['price'],
            bias_pct=first.get('bias_pct', 0.0),
            total_score=first.get('total_score'),
            total_position=first.get('total_position', 0.0),
            risk_level=first.get('risk_level', 'medium'),
            news_count=first.get('news_count', 0),
            sentiment=first.get('sentiment', 'neutral'),
        )
        metrics = checklist.get('metrics') if isinstance(checklist.get('metrics'), dict) else {}

        bias_value = metrics.get('bias_pct', {}).get('value') if isinstance(metrics.get('bias_pct'), dict) else first.get('bias_pct')
        score_value = metrics.get('total_score', {}).get('value') if isinstance(metrics.get('total_score'), dict) else first.get('total_score')
        risk_value = metrics.get('risk_level', {}).get('value') if isinstance(metrics.get('risk_level'), dict) else first.get('risk_level')
        news_value = metrics.get('news_count', {}).get('value') if isinstance(metrics.get('news_count'), dict) else first.get('news_count')
        position_value = metrics.get('total_position', {}).get('value') if isinstance(metrics.get('total_position'), dict) else first.get('total_position')

        lines.append(
            '| {code} | {price} | {bias} | {score} | {risk} | {news} | {pos} | {conclusion} |'.format(
                code=ts_code,
                price=fmt_num(first.get('price'), 2),
                bias=fmt_pct(bias_value, 1),
                score=fmt_num(score_value, 1),
                risk=str(risk_value or '—'),
                news=str(news_value if news_value is not None else '—'),
                pos=fmt_pct(position_value, 0),
                conclusion=str(checklist.get('conclusion') or '—'),
            )
        )

    lines.append('')
    lines.append('阈值口径：乖离率≤3%安全/3-5%偏热/>5%追高风险；总仓位<70%安全/70-84%偏高/≥85%过高；评分≥70强/55-69可跟踪/45-54偏弱/<45不宜加仓。')
    return '\n'.join(lines).rstrip()


def build_section_scores(holdings: list[dict[str, Any]], scores: dict[str, dict[str, Any]]) -> str:
    lines = ['## 1. 持仓股票池详细三维评分', '']
    lines.append('| 股票 | 技术 | 资金 | 数据 | 消息 | 总分 | 趋势 | 盈亏 | PE | PB | ROE |')
    lines.append('|------|------|------|------|------|------|------|------|----|----|-----|')
    for item in holdings:
        score = scores.get(item['ts_code'], {})
        pe_display = item['pe_ttm'] if item['pe_ttm'] is not None else item['pe']
        lines.append(
            '| {name} | {tech:.1f} | {fund:.1f} | {data:.1f} | {news:.1f} | **{total:.1f}** | {trend:.1f} | {pnl:.1f} | {pe} | {pb} | {roe} |'.format(
                name=item['name'],
                tech=score.get('tech_score', 50.0),
                fund=score.get('fund_score', 50.0),
                data=score.get('data_score', 50.0),
                news=score.get('news_score', 50.0),
                total=score.get('total_score', 50.0),
                trend=score.get('trend_score', 50.0),
                pnl=score.get('pnl_score', 50.0),
                pe=fmt_num(pe_display, 2),
                pb=fmt_num(item['pb'], 2),
                roe=fmt_pct(item['roe'], 2),
            )
        )

    lines.append('')
    for item in holdings:
        score = scores.get(item['ts_code'], {})
        warnings = []
        if score.get('total_score', 50.0) < 50:
            warnings.append('综合评分偏弱')
        if item['roe'] is not None and item['roe'] < 0:
            warnings.append('ROE 为负')
        if item['pb'] is not None and item['pb'] > 8:
            warnings.append('PB 偏高')
        if not warnings:
            warnings.append('当前三维无明显硬伤')
        lines.append(f"- {item['name']}：总分 {score.get('total_score', 50.0):.1f}；备注：{'；'.join(warnings)}")
    return '\n'.join(lines)


def build_section_holdings(
    holdings: list[dict[str, Any]],
    cash: float,
    cash_breakdown: dict[str, float | bool] | None = None,
) -> str:
    lines = ['## 2. 持仓股票池实时行情', '']
    own_cash = float((cash_breakdown or {}).get('own_cash') or max(cash, 0.0))
    margin_used = float((cash_breakdown or {}).get('margin_used') or max(-cash, 0.0))
    lines.append('- 仓位口径说明：以下“仓位%”统一按占总资产计算，即 股票市值 ÷（股票市值 + 自有资金）。')
    lines.append('')
    lines.append('| 股票 | 持股数 | 成本 | 现价 | 市值 | 盈亏 | 仓位% |')
    lines.append('|------|--------|------|------|------|--------|-------|')
    total_market_value = 0.0
    total_pnl = 0.0
    for item in holdings:
        total_market_value += item['market_value'] or 0.0
        total_pnl += item['pnl'] or 0.0
        pnl_value = item['pnl']
        pnl_text = fmt_money(pnl_value, 0)
        if pnl_value is not None and pnl_value > 0:
            pnl_text = '+' + pnl_text
        lines.append(
            '| {name} | {shares:,} | {cost:.3f} | {price} | {mv} | {pnl} | {weight} |'.format(
                name=item['name'],
                shares=item['shares'],
                cost=item['cost_price'],
                price=fmt_num(item['current_price'], 2),
                mv=fmt_money(item['market_value'], 0),
                pnl=pnl_text,
                weight=fmt_pct(item['weight_pct'], 1),
            )
        )
    total_assets = total_market_value + own_cash
    lines.append(f'| **持仓合计** |  |  |  | **{fmt_money(total_market_value, 0)}** | **{total_pnl:+,.0f}** | **{fmt_pct((total_market_value / total_assets * 100) if total_assets else 0.0, 1)}** |')
    lines.append(f'| **自有资金** |  |  |  | {own_cash:,.2f} |  | **{fmt_pct((own_cash / total_assets * 100) if total_assets else 0.0, 1)}** |')
    if margin_used > 0:
        lines.append(f'| **融资使用** |  |  |  | {margin_used:,.2f} |  |  |')
    lines.append(f'| **总资产** |  |  |  | **{total_assets:,.2f}** |  |  |')
    return '\n'.join(lines)


def build_section_live_trading_pool(live_holdings: list[dict[str, Any]] | None, live_cash: float | None) -> str:
    # 防御性 None 处理
    if live_holdings is None:
        live_holdings = []
    if live_cash is None:
        live_cash = 0.0

    lines = ['## 2.4 实盘股票池（QMT账户）', '']
    if not live_holdings:
        lines.append('当前无持仓，QMT权限开通后对接')
        lines.append('')
        lines.append('备注：QMT操作账户，张良全权负责')
        return '\n'.join(lines)

    lines.append('名称         股数       成本       现价         市值         浮盈       仓位')
    lines.append('--------------------------------------------------------------------------')

    total_market_value = 0.0
    for item in live_holdings:
        total_market_value += item['market_value'] or 0.0
    total_assets = total_market_value + live_cash

    for item in live_holdings:
        pnl_value = item.get('pnl')
        pnl_text = fmt_money(pnl_value, 0)
        if pnl_value is not None and pnl_value > 0:
            pnl_text = '+' + pnl_text
        lines.append(
            '{name:<10} {shares:>8} {cost:>10} {price:>10} {mv:>12} {pnl:>10} {weight:>8}'.format(
                name=str(item['name'])[:10],
                shares=f"{item['shares']:,}",
                cost=fmt_num(item.get('cost_price'), 3),
                price=fmt_num(item.get('current_price'), 2),
                mv=fmt_money(item.get('market_value'), 0),
                pnl=pnl_text,
                weight=fmt_pct(item.get('weight_pct'), 2),
            )
        )
    lines.append('--------------------------------------------------------------------------')
    lines.append(
        '{label:<10} {shares:>8} {cost:>10} {price:>10} {mv:>12} {pnl:>10} {weight:>8}'.format(
            label='现金',
            shares='',
            cost='',
            price='',
            mv=fmt_money(live_cash, 0),
            pnl='',
            weight=fmt_pct((live_cash / total_assets * 100) if total_assets else 0.0, 2),
        )
    )
    lines.append(f"{'':>43}总市值  {fmt_money(total_market_value, 0)}")
    lines.append(f"{'':>43}总资产  {fmt_money(total_assets, 0)}")
    lines.append('')
    lines.append('备注：QMT操作账户，张良全权负责')
    return '\n'.join(lines)


def derive_risk_rating(summary: dict[str, Any], holdings: list[dict[str, Any]], scores: dict[str, dict[str, Any]]) -> tuple[str, str]:
    breach_count = len(summary.get('single_position_breaches') or []) + len(summary.get('topic_breaches') or []) + len(summary.get('event_day_blocks') or [])
    low_score_count = sum(1 for item in holdings if scores.get(item['ts_code'], {}).get('total_score', 50.0) < 50)
    if summary.get('portfolio_summary', {}).get('max_drawdown_breached') or breach_count >= 2 or low_score_count >= 2:
        return '高', '建议把总仓位压到 50%-60%，优先处理超限与弱势持仓。'
    if breach_count >= 1 or low_score_count >= 1:
        return '中', '建议控制在 60%-75% 仓位，新增仓位只做强势确认品种。'
    return '低', '组合约束仍可控，可维持现有仓位并等待更清晰催化。'


def build_section_risk(holdings: list[dict[str, Any]], scores: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    candidate_stocks = [(item['ts_code'], item['name']) for item in holdings]
    summary = evaluate_portfolio_risk(candidate_stocks=candidate_stocks)
    total_market_value = sum((item['market_value'] or 0.0) for item in holdings)
    total_cost_value = sum(item['cost_price'] * item['shares'] for item in holdings)
    summary['portfolio_summary']['holding_count'] = len(holdings)
    summary['portfolio_summary']['total_market_value'] = round(total_market_value, 2)
    summary['portfolio_summary']['total_cost_value'] = round(total_cost_value, 2)
    if total_cost_value > 0:
        summary['portfolio_summary']['portfolio_drawdown_pct'] = round((total_market_value / total_cost_value - 1) * 100, 2)
        summary['portfolio_summary']['max_drawdown_breached'] = summary['portfolio_summary']['portfolio_drawdown_pct'] <= summary.get('rule_config', {}).get('portfolio_max_drawdown_pct', -8.0)
    risk_lines = render_portfolio_risk_lines(summary)
    rating, suggestion = derive_risk_rating(summary, holdings, scores)
    lines = ['## 3. 个性化风险模型建议', '']
    lines.append(f'- 综合风险评级：**{rating}**')
    lines.append(f'- 仓位建议：{suggestion}')
    lines.extend(risk_lines)
    return '\n'.join(lines), summary


def build_section_topics(holdings: list[dict[str, Any]], news_items: list[dict[str, Any]]) -> str:
    lines = ['## 4. 热点话题分析', '']
    by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in news_items:
        for code in item['matched_codes']:
            by_code[code].append(item)

    if not news_items:
        lines.append('- 近 3 日暂无直接命中持仓的增量消息，主题面以存量预期博弈为主。')
        return '\n'.join(lines)

    for holding in holdings:
        related = by_code.get(holding['ts_code'], [])[:3]
        if not related:
            lines.append(f"- {holding['name']}：近 3 日暂无直接催化，走势仍以盘面和估值修复为主。")
            continue
        sentiment = classify_sentiment(' '.join((item['title'] + ' ' + item['content']) for item in related))
        headlines = '；'.join(item['title'] for item in related if item['title'])
        lines.append(f"- {holding['name']}：近 3 日相关消息 {len(by_code.get(holding['ts_code'], []))} 条，情绪 {sentiment}。关注点：{headlines}")
    return '\n'.join(lines)


def build_section_warnings(holdings: list[dict[str, Any]], scores: dict[str, dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = ['## 5. 风险提示', '']
    warnings: list[str] = []
    for item in holdings:
        score = scores.get(item['ts_code'], {})
        total_score = score.get('total_score', 50.0)
        if total_score < 45:
            warnings.append(f"{item['name']} 总分仅 {total_score:.1f}，处于明显弱势区")
        if item['roe'] is not None and item['roe'] < 0:
            warnings.append(f"{item['name']} ROE 为 {item['roe']:.2f}%，基本面仍弱")
        if item['weight_pct'] is not None and item['weight_pct'] > 35:
            warnings.append(f"{item['name']} 仓位 {item['weight_pct']:.1f}% ，超过单票 35% 阈值")
        if item['pnl_pct'] is not None and item['pnl_pct'] < -8:
            warnings.append(f"{item['name']} 盈亏 {item['pnl_pct']:.1f}% ，需防继续扩亏")

    for event in (summary.get('event_day_blocks') or [])[:5]:
        warnings.append(f"{event['name']} 命中事件风险：《{event['headline']}》")

    if not warnings:
        lines.append('- 当前未触发新增硬性风险事件，但仍需遵守单票/主题集中度纪律。')
        return '\n'.join(lines)

    for text in warnings[:10]:
        lines.append(f'- {text}')
    return '\n'.join(lines)


def build_section_trade_plan_backtest(live_holdings: list[dict[str, Any]], limit: int = 20) -> str:
    live_codes = {item['ts_code'] for item in live_holdings}
    with get_conn() as conn:
        ensure_trade_plan_backtest_schema(conn, commit=False)
        sync_recent_trade_plan_backtests(conn, limit=limit)
        summary = fetch_trade_plan_backtest_summary(conn, limit=limit)

    lines = ['## 2.6 AI回测验证', '']
    # Filter to only include stocks currently in live_trading_pool
    recent_items = [item for item in (summary.get('recent_items') or []) if item.get('ts_code') in live_codes]
    sample_count = len(recent_items)
    if sample_count <= 0:
        lines.append('- 当前持仓暂无 trade_plan 回测记录。')
        lines.append('- 已完成建表与写入闭环，后续一旦 recommendation_snapshot / signal_event 带上 trade_plan，将自动进入统计。')
        return '\n'.join(lines)

    lines.append(f'- 最近样本数：**{sample_count}**')
    lines.append(f"- 方向胜率：**{fmt_pct(summary.get('direction_win_rate'), 2)}**")
    lines.append(f"- 止盈命中率：**{fmt_pct(summary.get('take_profit_hit_rate'), 2)}**")
    lines.append(f"- 止损命中率：**{fmt_pct(summary.get('stop_loss_hit_rate'), 2)}**")
    lines.append(f"- 持仓期平均回报：**{fmt_pct(summary.get('average_holding_return_pct'), 2)}**")
    lines.append('')
    lines.append('| 股票 | 计划日 | 结果 | 持仓回报 | 实际买入 | 实际卖出 |')
    lines.append('|------|--------|------|----------|----------|----------|')
    if recent_items:
        for item in recent_items:
            lines.append(
                '| {name} | {plan_date} | {status} | {ret} | {entry} | {exit} |'.format(
                    name=item.get('name') or item.get('ts_code') or '—',
                    plan_date=item.get('plan_date') or '—',
                    status=item.get('result_status') or '—',
                    ret=fmt_pct(item.get('holding_return_pct'), 2),
                    entry=fmt_num(item.get('executed_entry'), 2),
                    exit=fmt_num(item.get('executed_exit'), 2),
                )
            )
    else:
        lines.append('| — | — | — | — | — | — |')
    return '\n'.join(lines)


def generate_report() -> tuple[str, dict[str, Any]]:
    with get_conn() as conn:
        # 统一数据源：只从 live_trading_pool 读取持仓，废弃 portfolio_holding
        holdings, cash = fetch_live_trading_pool(conn)
        scores = fetch_scores(conn, [item['ts_code'] for item in holdings])
        news_items = fetch_recent_news(conn, holdings)
        section_backtest = build_section_trade_plan_backtest(holdings)
        # live_trading_pool 即实盘，下面的 section_live_trading 直接复用 holdings
        section_live_trading = build_section_live_trading_pool(holdings, cash)
        section_validations = build_section_trade_plan_validations(holdings)
        # 归因模块内部会在独立连接上做 schema ensure / 写库；
        # 这里先显式结束当前只读事务，避免被后续 DDL 锁住。
        conn.commit()

    generated_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    section3, risk_summary = build_section_risk(holdings, scores)
    section2 = build_section_holdings(holdings, cash)
    # 防御性 None 检查：在 join 前逐段验证，防止 None 引发 TypeError
    _sections = [
        f'刷新时间：{generated_at}',
        f'刷新持仓数：{len(holdings)}',
        build_section_scores(holdings, scores),
        section2,
        section_live_trading if section_live_trading is not None else '## 2.4 实盘股票池（QMT账户）\n\n（暂无数据）',
        section_backtest if section_backtest is not None else '## 2.6 AI回测验证\n\n（暂无数据）',
        section_validations if section_validations is not None else '## 3. 交易计划验证\n\n（暂无数据）',
        section3,  # build_section_risk already returns (str, dict) tuple correctly unpacked above
        build_section_trade_checklists(holdings, cash),
        build_section_topics(holdings, news_items),
        build_section_warnings(holdings, scores, risk_summary),
    ]
    # 防御性过滤：移除 None / 非字符串元素，防止 join 报 TypeError
    # Bugfix: numpy None 或隐式 None 可能通过 isinstance(str) 但 join 时报 NoneType
    # 修复：显式 s is not None 前置检查 + join 时对每个元素做 str() 转换 + None 跳过
    _sections = [s for s in _sections if s is not None and isinstance(s, str) and (not hasattr(s, '__len__') or len(s) > 0)]
    report = '\n\n'.join(str(s) if s is not None else '' for s in _sections)
    meta = {
        'generated_at': generated_at,
        'holding_count': len(holdings),
        'risk_summary': risk_summary,
    }
    return report, meta


def send_email(report: str, subject: str) -> EmailSendResult:
    with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8', delete=False) as tmp:
        tmp.write(report)
        tmp_path = tmp.name
    cmd = [
        sys.executable,
        str(SF_ROOT / 'scripts' / 'report' / 'send_report.py'),
        '--file',
        tmp_path,
        '--subject',
        subject,
        '--channel',
        'email',
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
        message = 'email sent' if result.returncode == 0 else f'email sender exit code={result.returncode}'
        return EmailSendResult(
            ok=result.returncode == 0,
            returncode=result.returncode,
            message=message,
            stdout=(result.stdout or '').strip(),
            stderr=(result.stderr or '').strip(),
        )
    except subprocess.TimeoutExpired as exc:
        return EmailSendResult(
            ok=False,
            returncode=None,
            message='email sender timeout after 90s',
            stdout=(exc.stdout or '').strip() if exc.stdout else '',
            stderr=(exc.stderr or '').strip() if exc.stderr else '',
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def read_keychain_secret(account: str, service: str = 'sf') -> str:
    try:
        result = subprocess.run(
            ['security', 'find-generic-password', '-s', service, '-a', account, '-w'],
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception:
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def get_feishu_webhook() -> str:
    return (
        os.environ.get('FEISHU_WEBHOOK', '').strip()
        or os.environ.get('FEISHU_WEBHOOK_URL', '').strip()
        or read_keychain_secret('FEISHU_WEBHOOK')
        or read_keychain_secret('FEISHU_WEBHOOK_URL')
    )


def split_text(text: str, limit: int = 2800) -> list[str]:
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind('\n', 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip('\n')
    return chunks


def send_feishu(report: str) -> tuple[bool, str]:
    """通过飞书自定义机器人 webhook 发送报告。

    注意：此通道为可选的备用推送方式。主推送通道为 OpenClaw cron delivery.channel=feishu，
    报告由 agent 响应自动投递到飞书，不依赖 webhook。

    如需启用此通道，在 macOS keychain 中添加 FEISHU_WEBHOOK（service=sf），
    或设置环境变量 FEISHU_WEBHOOK / FEISHU_WEBHOOK_URL。
    """
    webhook = get_feishu_webhook()
    if not webhook:
        return False, 'feishu webhook 未配置（非必须，主通道由 OpenClaw delivery 投递）'
    chunks = split_text(report)
    for idx, chunk in enumerate(chunks, 1):
        prefix = f'【SupremeFormless 报告 {idx}/{len(chunks)}】\n' if len(chunks) > 1 else '【SupremeFormless 报告】\n'
        payload = json.dumps({'msg_type': 'text', 'content': {'text': prefix + chunk}}).encode('utf-8')
        req = urllib.request.Request(webhook, data=payload, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except (HTTPError, URLError, TimeoutError, JSONDecodeError) as exc:
            return False, f'feishu send failed (chunk {idx}/{len(chunks)}): {exc}'
        if data.get('StatusCode') not in (0, None):
            return False, f"feishu send failed: {data}"
    return True, f'feishu sent {len(chunks)} chunk(s)'


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', delete=False, dir=str(path.parent), suffix='.tmp') as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        tmp_path.replace(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def backup_report(report: str, now: datetime | None = None) -> tuple[bool, str]:
    if now is None:
        now = datetime.now()
    reports_dir = DAYIN_ROOT / 'logs' / 'supremeformless'
    latest_path = reports_dir / 'sf_report_latest.md'
    timestamp_path = reports_dir / f'sf_report_{now:%Y%m%d_%H%M%S}.md'
    _atomic_write_text(latest_path, report)
    _atomic_write_text(timestamp_path, report)
    return True, f'backup written: {latest_path.name}, {timestamp_path.name}'


def build_status_summary(results: list[ModuleResult]) -> str:
    lines = ['[delivery-summary]']
    for result in results:
        lines.append(f'- {result.module}: {result.status} - {result.message}')
    return '\n'.join(lines)


def build_delivery_summary_block(results: list[ModuleResult]) -> str:
    lines = ['## Delivery Summary', '']
    for result in results:
        lines.append(f"- {result.module}: **{result.status}** ({result.message})")
    return '\n'.join(lines)


def run_module(
    module: str,
    requested: bool,
    action: Callable[[], tuple[bool, str]],
    *,
    skip_message: str = 'not requested',
) -> ModuleResult:
    if not requested:
        return ModuleResult(module=module, status='SKIP', message=skip_message, requested=False)
    try:
        ok, message = action()
        return ModuleResult(module=module, status='OK' if ok else 'FAIL', message=message, requested=True)
    except Exception as exc:
        return ModuleResult(module=module, status='FAIL', message=str(exc), requested=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='SupremeFormless 五段报告生成/发送脚本')
    parser.add_argument('--kind', default='report', choices=['report'], help='报告类型（only report is supported）')
    parser.add_argument('--email', action='store_true', help='发送邮件备份')
    parser.add_argument('--feishu', action='store_true', help='飞书 webhook 推送（若已配置）')
    parser.add_argument('--no-backup', action='store_true', help='禁用本地备份（默认开启）')
    parser.add_argument('--quiet-status', action='store_true', help='尽量不输出状态日志，仅输出报告正文')
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report, meta = generate_report()
    subject = f"SupremeFormless {datetime.now():%Y-%m-%d %H:%M} 报告"

    results: list[ModuleResult] = []

    backup_requested = not args.no_backup
    results.append(
        run_module(
            'backup',
            backup_requested,
            lambda: backup_report(report),
        )
    )

    def _run_email() -> tuple[bool, str]:
        email_result = send_email(report, subject)
        detail_parts = []
        if email_result.stderr:
            detail_parts.append(f"stderr={email_result.stderr}")
        if email_result.stdout and not email_result.ok:
            detail_parts.append(f"stdout={email_result.stdout}")
        detail_suffix = f" ({'; '.join(detail_parts)})" if detail_parts else ''
        return email_result.ok, email_result.message + detail_suffix

    results.append(
        run_module(
            'email',
            args.email,
            _run_email,
        )
    )

    def _run_feishu() -> tuple[bool, str]:
        webhook = get_feishu_webhook()
        if not webhook:
            return False, 'feishu webhook 未配置'
        return send_feishu(report)

    results.append(
        run_module(
            'feishu',
            args.feishu,
            _run_feishu,
        )
    )

    report_with_delivery = report + '\n\n---\n\n' + build_delivery_summary_block(results)

    if not args.quiet_status:
        print(build_status_summary(results), file=sys.stderr)

    print(report_with_delivery)
    has_failed_requested = any(item.status == 'FAIL' and item.requested for item in results)
    return 1 if has_failed_requested else 0


if __name__ == '__main__':
    raise SystemExit(main())
