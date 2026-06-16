#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主持仓夜报生成脚本。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from json import JSONDecodeError
from pathlib import Path
from typing import Any, Iterable
from urllib.error import HTTPError, URLError

import psycopg
from psycopg.rows import dict_row

CURRENT_FILE = Path(__file__).resolve()
DAYIN_ROOT = CURRENT_FILE.parents[1]
WORKSPACE_ROOT = DAYIN_ROOT.parents[1]
SF_ROOT = SKILL_ROOT
for _path in (WORKSPACE_ROOT, SKILL_ROOT, SF_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.sync.tasks.holding_price_sync import _fetch_latest_close_map, _needs_latest_close_fallback
from skills.SupremeFormless.data.sync.tasks.realtime_price import fetch_realtime_price_values
from skills.SupremeFormless.portfolio.cash_balance import read_cash_breakdown
try:  # 模拟盘(qmt)模块已退役，保留 import 容错
    from skills.SupremeFormless.qmt.qmt_snapshot import get_cash_from_db
except ImportError:
    get_cash_from_db = None  # type: ignore[assignment]


def load_env_file(path: Path) -> None:
    """Load a simple KEY=VALUE env file."""
    if not path.exists():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file(SF_ROOT / '.env')


def log(message: str) -> None:
    """Write status logs to stderr only."""
    print(message, file=sys.stderr)


def get_conn() -> psycopg.Connection:
    """Create a PostgreSQL connection."""
    return psycopg.connect(get_db_url())


def fmt_num(value: float | None, digits: int = 2) -> str:
    """Format a generic numeric value."""
    if value is None:
        return '—'
    return f'{value:.{digits}f}'


def fmt_pct(value: float | None, digits: int = 1) -> str:
    """Format a percent value."""
    if value is None:
        return '—'
    return f'{value:.{digits}f}%'


def fmt_money(value: float | None, digits: int = 0) -> str:
    """Format a money value."""
    if value is None:
        return '—'
    return f'{value:,.{digits}f}'


def _to_float(value: Any) -> float | None:
    """Convert arbitrary value to float when possible."""
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_title(text: str, limit: int = 26) -> str:
    """Trim long titles to keep markdown short."""
    clean = ' '.join(str(text or '').split())
    if len(clean) <= limit:
        return clean or '无标题'
    return clean[: limit - 1] + '…'


def _safe_name(value: str | None, fallback: str) -> str:
    """Return display name or fallback code."""
    text = str(value or '').strip()
    return text or fallback


def _now_like(value: datetime | None) -> datetime:
    """Return now() with matching tz-awareness for the given datetime."""
    if value is not None and value.tzinfo is not None:
        return datetime.now(value.tzinfo)
    return datetime.now()


def _latest_price_value(price_map: dict[str, Any], ts_code: str) -> float | None:
    """Extract a numeric realtime price from vendor payload."""
    quote = price_map.get(ts_code)
    if quote is None:
        return None
    if isinstance(quote, dict):
        return _to_float(quote.get('price'))
    return _to_float(quote)


def fetch_latest_price_map(conn: psycopg.Connection, codes: Iterable[str]) -> dict[str, float]:
    """Fetch realtime prices with latest-close fallback."""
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
        price = _latest_price_value(realtime_prices, code)
        if _needs_latest_close_fallback(realtime_prices, code):
            price = latest_close_prices.get(code)
        if price is not None and price > 0:
            price_map[code] = price
    return price_map


def _fetch_cash_amount_from_db(cur: psycopg.Cursor) -> float:
    """Fallback cash source from DB snapshot."""
    return float(read_cash_breakdown(cur.connection).own_cash)


def _fetch_cash_breakdown_from_db(conn: psycopg.Connection) -> dict[str, float | bool]:
    return read_cash_breakdown(conn).as_float_dict()


def fetch_holdings(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], float, dict[str, float | bool]]:
    """Fetch main portfolio holdings and cash, then recalculate market value and weight."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                ts_code,
                name,
                shares,
                cost_price,
                current_price,
                pnl,
                pnl_pct,
                pe,
                pe_ttm,
                pb,
                roe
            FROM public.portfolio_holding
            WHERE COALESCE(status, 'active') = 'active'
              AND COALESCE(shares, 0) > 0
            ORDER BY updated_at DESC, id DESC
            """
        )
        rows = [dict(row) for row in cur.fetchall()]
        cash_breakdown = _fetch_cash_breakdown_from_db(conn)
        try:
            if get_cash_from_db is None:
                raise RuntimeError('qmt 模块已退役')
            cash_amount = float(get_cash_from_db())
            cash_breakdown['own_cash'] = max(cash_amount, 0.0)
            if cash_amount < 0:
                cash_breakdown['margin_used'] = max(float(cash_breakdown.get('margin_used') or 0.0), abs(cash_amount))
            cash_breakdown['net_cash'] = float(cash_breakdown.get('own_cash') or 0.0) - float(cash_breakdown.get('margin_used') or 0.0)
        except Exception as exc:
            log(f'[chicang-night-review][warn] SSH 获取 QMT 现金失败，回退 portfolio_cash_balance: {exc}')
            cash_amount = float(cash_breakdown.get('own_cash') or 0.0)

    codes = [normalize_ts_code(row.get('ts_code')) for row in rows if normalize_ts_code(row.get('ts_code'))]
    latest_price_map = fetch_latest_price_map(conn, codes)

    holdings: list[dict[str, Any]] = []
    total_market_value = 0.0
    for row in rows:
        code = normalize_ts_code(row.get('ts_code'))
        if not code:
            continue
        shares = _to_float(row.get('shares')) or 0.0
        cost_price = _to_float(row.get('cost_price'))
        db_current_price = _to_float(row.get('current_price'))
        current_price = latest_price_map.get(code) or db_current_price
        effective_price = current_price if current_price is not None else cost_price
        market_value = shares * effective_price if (shares > 0 and effective_price is not None) else None
        pnl_value = shares * (current_price - cost_price) if (current_price is not None and cost_price is not None) else _to_float(row.get('pnl'))
        pnl_pct = ((current_price - cost_price) / cost_price * 100.0) if (current_price is not None and cost_price not in (None, 0)) else _to_float(row.get('pnl_pct'))
        total_market_value += market_value or 0.0
        holdings.append(
            {
                'ts_code': code,
                'name': _safe_name(row.get('name'), code),
                'shares': shares,
                'cost_price': cost_price,
                'current_price': current_price,
                'pnl': pnl_value,
                'pnl_pct': pnl_pct,
                'pe': _to_float(row.get('pe')),
                'pe_ttm': _to_float(row.get('pe_ttm')),
                'pb': _to_float(row.get('pb')),
                'roe': _to_float(row.get('roe')),
                'market_value': market_value,
                'weight_pct': None,
            }
        )

    total_assets = total_market_value + float(cash_breakdown.get('own_cash') or cash_amount or 0.0)
    for holding in holdings:
        market_value = holding.get('market_value')
        holding['weight_pct'] = (market_value / total_assets * 100.0) if (market_value is not None and total_assets > 0) else None

    holdings.sort(key=lambda item: item.get('market_value') or 0.0, reverse=True)
    return holdings, float(cash_amount or 0.0), cash_breakdown


def fetch_scores(conn: psycopg.Connection, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Fetch the latest stock score per holding."""
    code_list = [normalize_ts_code(code) for code in codes if normalize_ts_code(code)]
    if not code_list:
        return {}

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (ts_code)
                ts_code,
                trade_date,
                tech_score,
                fund_score,
                data_score,
                news_score,
                total_score
            FROM public.stock_score
            WHERE ts_code = ANY(%s)
            ORDER BY ts_code, trade_date DESC, updated_at DESC NULLS LAST, id DESC
            """,
            (code_list,),
        )
        rows = [dict(row) for row in cur.fetchall()]

    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = normalize_ts_code(row.get('ts_code'))
        if not code:
            continue
        result[code] = {
            'trade_date': row.get('trade_date'),
            'tech_score': _to_float(row.get('tech_score')),
            'fund_score': _to_float(row.get('fund_score')),
            'data_score': _to_float(row.get('data_score')),
            'news_score': _to_float(row.get('news_score')),
            'total_score': _to_float(row.get('total_score')),
        }
    return result


def fetch_today_trades(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Fetch today's trades from the main portfolio trade log."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT code, ts_code, name, trade_type, quantity, price, trade_date
            FROM public.stock_trades
            WHERE trade_date::date = CURRENT_DATE
            ORDER BY trade_date ASC, id ASC
            """
        )
        return [dict(row) for row in cur.fetchall()]


def fetch_related_news(conn: psycopg.Connection, codes: Iterable[str], days: int = 3) -> list[dict[str, Any]]:
    """Fetch up to two recent related news items per code."""
    code_list = [normalize_ts_code(code) for code in codes if normalize_ts_code(code)]
    if not code_list:
        return []

    cutoff = datetime.now() - timedelta(days=days)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT
                id,
                title,
                source,
                COALESCE(pub_date, created_at) AS pub_ts,
                sentiment,
                l2_sentiment,
                stock_codes
            FROM public.news_data
            WHERE stock_codes && %s::text[]
              AND COALESCE(pub_date, created_at) >= %s
            ORDER BY COALESCE(pub_date, created_at) DESC, relevance_score DESC NULLS LAST, id DESC
            LIMIT 200
            """,
            (code_list, cutoff),
        )
        rows = [dict(row) for row in cur.fetchall()]

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        raw_codes = row.get('stock_codes') or []
        related_codes = [normalize_ts_code(code) for code in raw_codes if normalize_ts_code(code)]
        matched_codes = [code for code in related_codes if code in code_list]
        if not matched_codes:
            continue
        for code in matched_codes:
            if len(grouped[code]) >= 2:
                continue
            grouped[code].append(
                {
                    'ts_code': code,
                    'title': str(row.get('title') or '').strip(),
                    'source': str(row.get('source') or '未知来源').strip() or '未知来源',
                    'pub_ts': row.get('pub_ts'),
                    'sentiment': row.get('sentiment') or row.get('l2_sentiment') or 'neutral',
                    'l2_sentiment': row.get('l2_sentiment') or 'neutral',
                }
            )

    items: list[dict[str, Any]] = []
    for code in code_list:
        items.extend(grouped.get(code, []))
    return items


def check_data_freshness(conn: psycopg.Connection) -> dict[str, Any]:
    """Check key market data freshness without hard-failing the report."""
    warnings: list[str] = []
    scores_fresh = True
    news_fresh = True
    prices_fresh = True

    with conn.cursor() as cur:
        cur.execute("SELECT MAX(trade_date) FROM public.stock_score")
        score_date = cur.fetchone()[0]
        cur.execute("SELECT MAX(COALESCE(pub_date, created_at)) FROM public.news_data")
        news_ts = cur.fetchone()[0]
        cur.execute("SELECT to_regclass('public.stock_realtime')")
        realtime_exists = bool((cur.fetchone() or [None])[0])
        price_ts = None
        if realtime_exists:
            cur.execute("SELECT MAX(update_time) FROM public.stock_realtime")
            price_ts = cur.fetchone()[0]

    today = date.today()
    if score_date is None or (today - score_date).days > 2:
        scores_fresh = False
        warnings.append(f'stock_score 最新日期异常: {score_date or "缺失"}')
    if news_ts is None or (_now_like(news_ts) - news_ts).total_seconds() > 86400:
        news_fresh = False
        warnings.append(f'news_data 最新时间异常: {news_ts or "缺失"}')
    if not realtime_exists:
        prices_fresh = False
        warnings.append('stock_realtime 表不存在')
    elif price_ts is None or (_now_like(price_ts) - price_ts).total_seconds() > 86400:
        prices_fresh = False
        warnings.append(f'stock_realtime 最新时间异常: {price_ts or "缺失"}')

    return {
        'scores_fresh': scores_fresh,
        'news_fresh': news_fresh,
        'prices_fresh': prices_fresh,
        'warnings': warnings,
    }


def build_advice(total_score: float | None, pnl_pct: float | None) -> str:
    """Build concise holding advice."""
    advice: list[str] = []
    if total_score is None:
        advice.append('数据待补')
    elif total_score >= 70:
        advice.append('持有')
    elif total_score >= 55:
        advice.append('关注')
    else:
        advice.append('谨慎/考虑减仓')

    if pnl_pct is not None and pnl_pct < -5:
        advice.append('止损预警')
    elif pnl_pct is not None and pnl_pct > 5:
        advice.append('考虑止盈')
    return '，'.join(advice)


def _score_value(score_row: dict[str, Any], key: str) -> str:
    """Format a score field or fallback dash."""
    return fmt_num(_to_float(score_row.get(key)), 0)


def generate_section_scores(
    holdings: list[dict[str, Any]],
    scores: dict[str, dict[str, Any]],
    cash_amount: float,
    cash_breakdown: dict[str, float | bool] | None = None,
) -> str:
    """Generate section 1 markdown."""
    own_cash = float((cash_breakdown or {}).get('own_cash') or max(cash_amount, 0.0))
    margin_used = float((cash_breakdown or {}).get('margin_used') or max(-cash_amount, 0.0))
    lines = ['## 持仓评分与盈亏']
    if not holdings:
        lines.append('')
        lines.append('当前主组合无持仓，仅保留自有资金。')
        lines.append(f'自有资金：{fmt_money(own_cash, 2)} 元')
        if margin_used > 0:
            lines.append(f'融资使用：{fmt_money(margin_used, 2)} 元')
        return '\n'.join(lines)

    lines.extend(
        [
            '',
            '| 股票 | 技术 | 资金 | 数据 | 消息 | 总分 | 盈亏 | 盈亏% | 操作建议 |',
            '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |',
        ]
    )
    for holding in holdings:
        code = holding['ts_code']
        score = scores.get(code, {})
        total_score = _to_float(score.get('total_score'))
        pnl = _to_float(holding.get('pnl'))
        pnl_pct = _to_float(holding.get('pnl_pct'))
        lines.append(
            '| '
            + ' | '.join(
                [
                    _safe_name(holding.get('name'), code),
                    _score_value(score, 'tech_score'),
                    _score_value(score, 'fund_score'),
                    _score_value(score, 'data_score'),
                    _score_value(score, 'news_score'),
                    fmt_num(total_score, 0),
                    fmt_money(pnl, 0),
                    fmt_pct(pnl_pct, 1),
                    build_advice(total_score, pnl_pct),
                ]
            )
            + ' |'
        )

    total_market = sum((_to_float(item.get('market_value')) or 0.0) for item in holdings)
    total_assets = total_market + own_cash
    lines.append('')
    summary = f'合计市值：{fmt_money(total_market, 0)} 元，自有资金：{fmt_money(own_cash, 2)} 元，总资产：{fmt_money(total_assets, 0)} 元'
    if margin_used > 0:
        summary += f'，融资使用：{fmt_money(margin_used, 2)} 元'
    lines.append(summary)
    return '\n'.join(lines)


def generate_section_trades(trades: list[dict[str, Any]]) -> str:
    """Generate section 2 markdown."""
    lines = ['## 当日操作记录', '']
    if not trades:
        lines.append('今日无操作记录')
        return '\n'.join(lines)

    lines.extend(
        [
            '| 时间 | 股票 | 操作 | 数量 | 价格 | 金额 |',
            '| --- | --- | --- | ---: | ---: | ---: |',
        ]
    )
    for trade in trades:
        trade_time = trade.get('trade_date')
        if isinstance(trade_time, datetime):
            time_text = trade_time.strftime('%H:%M')
        else:
            time_text = str(trade_time)[11:16] if trade_time else '—'
        quantity = _to_float(trade.get('quantity'))
        price = _to_float(trade.get('price'))
        amount = quantity * price if (quantity is not None and price is not None) else None
        name = _safe_name(trade.get('name'), normalize_ts_code(trade.get('ts_code') or trade.get('code')) or '—')
        lines.append(
            f'| {time_text} | {name} | {trade.get("trade_type") or "—"} | '
            f'{fmt_num(quantity, 0)} | {fmt_num(price, 2)} | {fmt_money(amount, 0)} |'
        )
    return '\n'.join(lines)


def generate_section_news(holdings: list[dict[str, Any]], news_items: list[dict[str, Any]]) -> str:
    """Generate section 3 markdown."""
    lines = ['## 相关消息摘要', '']
    news_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in news_items:
        code = normalize_ts_code(item.get('ts_code'))
        if code:
            news_map[code].append(item)

    if not holdings:
        lines.append('当前无持仓，暂无相关消息摘要')
        return '\n'.join(lines)

    has_any = False
    for holding in holdings:
        code = holding['ts_code']
        name = _safe_name(holding.get('name'), code)
        items = news_map.get(code, [])[:2]
        if not items:
            continue
        has_any = True
        for item in items:
            pub_ts = item.get('pub_ts')
            if isinstance(pub_ts, datetime):
                time_text = pub_ts.strftime('%m-%d %H:%M')
            else:
                time_text = str(pub_ts)[:16] if pub_ts else '—'
            lines.append(
                f'- {name} - {_safe_title(item.get("title") or "")} '
                f'(情绪: {item.get("sentiment") or "neutral"}) - {item.get("source")} - {time_text}'
            )
    if not has_any:
        lines.append('近期暂无直接相关消息')
    return '\n'.join(lines)


def generate_section_risks(
    holdings: list[dict[str, Any]],
    scores: dict[str, dict[str, Any]],
    news_items: list[dict[str, Any]],
) -> str:
    """Generate section 4 markdown."""
    lines = ['## 风险提示', '']
    risk_lines: list[str] = []
    negative_sentiments = {'negative', 'slightly_negative', 'bearish'}
    news_sentiment_map: dict[str, list[str]] = defaultdict(list)
    for item in news_items:
        code = normalize_ts_code(item.get('ts_code'))
        if code:
            news_sentiment_map[code].append(str(item.get('sentiment') or item.get('l2_sentiment') or 'neutral'))

    for holding in holdings:
        code = holding['ts_code']
        name = _safe_name(holding.get('name'), code)
        total_score = _to_float((scores.get(code) or {}).get('total_score'))
        pnl_pct = _to_float(holding.get('pnl_pct'))
        weight_pct = _to_float(holding.get('weight_pct'))
        if total_score is not None and total_score < 55:
            risk_lines.append(f'⚠️ {name}: 总分 {fmt_num(total_score, 0)}，评分偏弱')
        if weight_pct is not None and weight_pct > 30:
            risk_lines.append(f'⚠️ {name}: 仓位占比 {fmt_pct(weight_pct, 1)}，存在集中度风险')
        if pnl_pct is not None and pnl_pct < -5:
            risk_lines.append(f'⚠️ {name}: 浮亏 {fmt_pct(pnl_pct, 1)}，触发止损预警')
        if any(sentiment in negative_sentiments for sentiment in news_sentiment_map.get(code, [])):
            risk_lines.append(f'⚠️ {name}: 近 3 日出现偏空消息，需复核基本面与节奏')

    if not risk_lines:
        lines.append('当前持仓未触发明显风险信号')
    else:
        lines.extend(risk_lines[:12])
    return '\n'.join(lines)


def read_keychain_secret(account: str, service: str = 'sf') -> str:
    """Read a secret from macOS keychain."""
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
    """Get feishu webhook from env or keychain."""
    return (
        os.environ.get('FEISHU_WEBHOOK', '').strip()
        or os.environ.get('FEISHU_WEBHOOK_URL', '').strip()
        or read_keychain_secret('FEISHU_WEBHOOK')
        or read_keychain_secret('FEISHU_WEBHOOK_URL')
    )


def split_text(text: str, limit: int = 2800) -> list[str]:
    """Split long report into smaller webhook-friendly chunks."""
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


def send_feishu_webhook(report: str) -> tuple[bool, str]:
    """Send report to Feishu webhook."""
    webhook = get_feishu_webhook()
    if not webhook:
        return False, 'feishu webhook 未配置'

    chunks = split_text(report)
    for idx, chunk in enumerate(chunks, 1):
        prefix = f'【持仓夜报 {idx}/{len(chunks)}】\n' if len(chunks) > 1 else '【持仓夜报】\n'
        payload = json.dumps({'msg_type': 'text', 'content': {'text': prefix + chunk}}).encode('utf-8')
        req = urllib.request.Request(webhook, data=payload, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except (HTTPError, URLError, TimeoutError, JSONDecodeError) as exc:
            return False, f'feishu send failed: {exc}'
        if data.get('StatusCode') not in (0, None):
            return False, f'feishu send failed: {data}'
    return True, f'feishu sent {len(chunks)} chunk(s)'


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write text content."""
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


def backup_report(report: str, now: datetime) -> tuple[bool, str]:
    """Backup the report under sf logs."""
    reports_dir = DAYIN_ROOT / 'logs' / 'supremeformless'
    path = reports_dir / f'chicang_night_review_{now:%Y%m%d}.md'
    _atomic_write_text(path, report)
    return True, f'backup written: {path.name}'


def build_report(
    holdings: list[dict[str, Any]],
    cash_amount: float,
    cash_breakdown: dict[str, float | bool] | None,
    scores: dict[str, dict[str, Any]],
    trades: list[dict[str, Any]],
    news_items: list[dict[str, Any]],
    now: datetime,
    notes: list[str] | None = None,
) -> str:
    """Assemble the final markdown report."""
    sections = [f'# 📊 持仓股票池夜报 {now:%Y-%m-%d %H:%M}']
    if notes:
        sections.append('\n'.join(f'> ⚠️ {note}' for note in notes[:5]))
    sections.extend(
        [
            generate_section_scores(holdings, scores, cash_amount, cash_breakdown),
            generate_section_trades(trades),
            generate_section_news(holdings, news_items),
            generate_section_risks(holdings, scores, news_items),
        ]
    )
    return '\n\n'.join(section.strip() for section in sections if section.strip())


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser."""
    parser = argparse.ArgumentParser(description='主组合持仓夜报生成脚本')
    parser.add_argument('--dry-run', action='store_true', help='仅生成报告，不推送不备份')
    parser.add_argument('--feishu', action='store_true', help='通过飞书 webhook 发送报告')
    parser.add_argument('--no-backup', action='store_true', help='跳过本地备份')
    return parser


def main() -> int:
    """Generate, optionally deliver, and print the main portfolio night review."""
    args = build_parser().parse_args()
    now = datetime.now()
    log(f'[chicang-night-review] start at {now.isoformat(timespec="seconds")}')

    notes: list[str] = []
    holdings: list[dict[str, Any]] = []
    cash_amount = 0.0
    cash_breakdown: dict[str, float | bool] = {}
    scores: dict[str, dict[str, Any]] = {}
    trades: list[dict[str, Any]] = []
    news_items: list[dict[str, Any]] = []

    try:
        with get_conn() as conn:
            freshness = check_data_freshness(conn)
            for warning in freshness['warnings']:
                log(f'[chicang-night-review][warn] {warning}')
            notes.extend(freshness['warnings'])

            holdings, cash_amount, cash_breakdown = fetch_holdings(conn)
            codes = [item['ts_code'] for item in holdings]
            scores = fetch_scores(conn, codes)
            trades = fetch_today_trades(conn)
            news_items = fetch_related_news(conn, codes, days=3)
    except Exception as exc:
        message = f'数据库读取失败: {exc}'
        log(f'[chicang-night-review][warn] {message}')
        notes.append(message)

    report = build_report(holdings, cash_amount, cash_breakdown, scores, trades, news_items, now, notes=notes)

    if not args.dry_run and args.feishu:
        ok, message = send_feishu_webhook(report)
        log(f'[chicang-night-review] {message}')
        if not ok:
            log('[chicang-night-review][warn] 飞书发送失败，不影响 stdout 报告输出')

    if not args.dry_run and not args.no_backup:
        ok, message = backup_report(report, now)
        log(f'[chicang-night-review] {message if ok else "backup failed"}')

    print(report)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
