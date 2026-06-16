#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 news_data.stocks 提取股票并同步到 pool_candidate。"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parents[1]
for p in (str(WORKSPACE_ROOT), str(PROJECT_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from skills.SupremeFormless.core.normalization import normalize_ts_code
from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.core.stock_identity import normalize_stock_payloads

ensure_project_paths()

TS_CODE_RE = re.compile(r"^\d{5,6}\.(?:SH|SZ|BJ|HK)$", re.IGNORECASE)
VALID_TS_CODE_RE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ|HK)$", re.IGNORECASE)
DIGIT_CODE_RE = re.compile(r"^\d{5,6}$")
WHITESPACE_RE = re.compile(r"\s+")
PURE_GAIN_TITLE_RE = re.compile(r"涨(?:超)?\s*\d+(?:\.\d+)?%")
URL_TEXT_RE = re.compile(r"https?://|www\.|[A-Za-z0-9.-]+\.(?:com|cn|net|cc|io)\b", re.IGNORECASE)
LONG_DIGIT_RE = re.compile(r"\d{4,}")

ST_PATTERNS = ('ST', '*ST', '(退)', '退市')
TITLE_HIGH_QUALITY_KEYWORDS = ('涨停', '突破', '增持', '回购', '重大合同')
TITLE_WEAK_SIGNAL_KEYWORDS = ('业绩快报', '概念成分')
TITLE_SKIP_KEYWORDS = ('市场驱动因素', 'A股快讯')
NULL_LIKE_VALUES = {'NULL', 'NONE', 'N/A', 'NA'}
NAME_AD_KEYWORDS = ('验证码', '广告', '开户链接', '点击', '下载', '进群', '加微', '微信', '客服', '咨询', '直播', '扫码')


@dataclass(slots=True)
class StockRow:
    ts_code: str
    symbol: str
    name: str


@dataclass(slots=True)
class CandidateRecord:
    news_id: int
    source: str
    title: str
    effective_time: datetime | None
    ts_code: str
    name: str
    reason: str


@dataclass(slots=True)
class ResolveResult:
    ts_code: str | None
    name: str | None
    status: str


class StockResolver:
    def __init__(self, stock_rows: Iterable[dict[str, Any]]) -> None:
        self.rows: list[StockRow] = []
        self.by_ts_code: dict[str, StockRow] = {}
        self.by_symbol: dict[str, list[StockRow]] = {}
        self.by_name_exact: dict[str, list[StockRow]] = {}

        for row in stock_rows:
            stock = StockRow(
                ts_code=str(row.get('ts_code') or '').strip().upper(),
                symbol=str(row.get('symbol') or '').strip(),
                name=str(row.get('name') or '').strip(),
            )
            if not stock.ts_code:
                continue
            self.rows.append(stock)
            self.by_ts_code[stock.ts_code] = stock
            if stock.symbol:
                self.by_symbol.setdefault(stock.symbol, []).append(stock)
            if stock.name:
                self.by_name_exact.setdefault(normalize_name(stock.name), []).append(stock)

    def resolve(self, payload: Any) -> ResolveResult:
        if isinstance(payload, str):
            return self._resolve_from_parts(code=payload, name=None)
        if isinstance(payload, dict):
            raw_ts_code = clean_text(payload.get('ts_code'))
            if raw_ts_code and TS_CODE_RE.match(raw_ts_code.upper()):
                return self._from_ts_code(raw_ts_code)
            raw_code = clean_text(payload.get('code'))
            raw_name = clean_text(payload.get('name'))
            return self._resolve_from_parts(code=raw_code, name=raw_name)
        return ResolveResult(ts_code=None, name=None, status='unsupported_payload')

    def _resolve_from_parts(self, code: str | None, name: str | None) -> ResolveResult:
        code = clean_text(code)
        name = clean_text(name)

        if code and TS_CODE_RE.match(code.upper()):
            return self._from_ts_code(code)

        if code and DIGIT_CODE_RE.match(code):
            return self._from_symbol(code, name)

        if name:
            return self._from_name(name, preferred_symbol=code)

        return ResolveResult(ts_code=None, name=None, status='missing_code_and_name')

    def _from_ts_code(self, ts_code: str) -> ResolveResult:
        normalized = ts_code.strip().upper()
        stock = self.by_ts_code.get(normalized)
        if stock:
            return ResolveResult(ts_code=stock.ts_code, name=stock.name or stock.ts_code, status='resolved_by_ts_code')
        return ResolveResult(ts_code=normalized, name=normalized, status='resolved_by_raw_ts_code')

    def _from_symbol(self, symbol: str, name: str | None) -> ResolveResult:
        candidates = list(self.by_symbol.get(symbol, []))
        if not candidates and len(symbol) == 5:
            hk_code = f'{symbol}.HK'
            stock = self.by_ts_code.get(hk_code)
            if stock:
                candidates = [stock]

        chosen = self._pick_row(candidates, desired_name=name, symbol=symbol)
        if chosen:
            return ResolveResult(ts_code=chosen.ts_code, name=chosen.name or chosen.ts_code, status='resolved_by_symbol')

        if name:
            return self._from_name(name, preferred_symbol=symbol)

        return ResolveResult(ts_code=None, name=None, status='symbol_not_found')

    def _from_name(self, name: str, preferred_symbol: str | None = None) -> ResolveResult:
        normalized_name = normalize_name(name)
        exact = self.by_name_exact.get(normalized_name, [])
        chosen = self._pick_row(exact, desired_name=name, symbol=preferred_symbol)
        if chosen:
            return ResolveResult(ts_code=chosen.ts_code, name=chosen.name or chosen.ts_code, status='resolved_by_exact_name')

        fuzzy: list[StockRow] = []
        for row in self.rows:
            row_name = normalize_name(row.name)
            if not row_name:
                continue
            if normalized_name in row_name or row_name in normalized_name:
                fuzzy.append(row)
                if len(fuzzy) > 20:
                    break

        chosen = self._pick_row(fuzzy, desired_name=name, symbol=preferred_symbol)
        if chosen:
            return ResolveResult(ts_code=chosen.ts_code, name=chosen.name or chosen.ts_code, status='resolved_by_fuzzy_name')
        if fuzzy:
            return ResolveResult(ts_code=None, name=None, status='ambiguous_name')
        return ResolveResult(ts_code=None, name=None, status='name_not_found')

    @staticmethod
    def _pick_row(rows: list[StockRow], desired_name: str | None, symbol: str | None) -> StockRow | None:
        if not rows:
            return None
        if len(rows) == 1:
            return rows[0]

        normalized_desired = normalize_name(desired_name) if desired_name else ''
        if normalized_desired:
            exact = [row for row in rows if normalize_name(row.name) == normalized_desired]
            if len(exact) == 1:
                return exact[0]

        if symbol:
            exact_symbol = [row for row in rows if row.symbol == symbol]
            if len(exact_symbol) == 1:
                return exact_symbol[0]
            rows = exact_symbol or rows

        if symbol and len(symbol) == 5:
            hk_rows = [row for row in rows if row.ts_code.endswith('.HK')]
            if len(hk_rows) == 1:
                return hk_rows[0]
        if symbol and len(symbol) == 6:
            a_rows = [row for row in rows if row.ts_code.endswith(('.SH', '.SZ', '.BJ'))]
            if len(a_rows) == 1:
                return a_rows[0]

        return None


def clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_name(value: str | None) -> str:
    if not value:
        return ''
    return WHITESPACE_RE.sub('', str(value)).upper()


def compact_text(value: str | None) -> str:
    return WHITESPACE_RE.sub(' ', value or '').strip()


def is_null_like(value: str | None) -> bool:
    normalized = clean_text(value)
    return bool(normalized and normalized.upper() in NULL_LIKE_VALUES)


def is_st_name(name: str | None) -> bool:
    normalized = normalize_name(name)
    return bool(normalized and any(pattern.upper() in normalized for pattern in ST_PATTERNS))


def is_dirty_name(name: str | None) -> bool:
    normalized = clean_text(name)
    if not normalized or is_null_like(normalized):
        return True
    if URL_TEXT_RE.search(normalized):
        return True
    if any(keyword in normalized for keyword in NAME_AD_KEYWORDS):
        return True
    if LONG_DIGIT_RE.search(normalized):
        return True
    return False


def classify_title_quality(title: str | None) -> str:
    excerpt = compact_text(title)[:80]
    if not excerpt:
        return 'normal'
    if any(keyword in excerpt for keyword in TITLE_HIGH_QUALITY_KEYWORDS):
        return 'high'
    if any(keyword in excerpt for keyword in TITLE_SKIP_KEYWORDS) or PURE_GAIN_TITLE_RE.search(excerpt):
        return 'skip'
    if any(keyword in excerpt for keyword in TITLE_WEAK_SIGNAL_KEYWORDS):
        return 'weak'
    return 'normal'


def shorten_reason(title: str, news_id: int, quality: str = 'normal') -> str:
    compact = compact_text(title)
    compact = compact[:80] if compact else '无标题'
    if quality == 'weak':
        compact = f'弱信号:{compact}'
    return f'{compact} [news_id={news_id}]'


def get_active_pool_counts(cur: psycopg.Cursor[Any]) -> tuple[int, int]:
    cur.execute('SELECT COUNT(*) AS cnt FROM pool_candidate WHERE active = TRUE')
    candidate_row = cur.fetchone()
    candidate_count = int(candidate_row['cnt'] if candidate_row else 0)
    cur.execute('SELECT COUNT(*) AS cnt FROM pool_recommend WHERE active = TRUE')
    recommend_row = cur.fetchone()
    recommend_count = int(recommend_row['cnt'] if recommend_row else 0)
    return candidate_count, recommend_count


def fetch_recent_news(cur: psycopg.Cursor[Any], days: int) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT
            id,
            source,
            title,
            stocks,
            COALESCE(pub_date, created_at, updated_at) AS effective_time
        FROM news_data
        WHERE stocks IS NOT NULL
          AND jsonb_typeof(stocks) = 'array'
          AND jsonb_array_length(stocks) > 0
          AND COALESCE(pub_date, created_at, updated_at) >= NOW() - (%s * INTERVAL '1 day')
        ORDER BY effective_time DESC NULLS LAST, id DESC
        """,
        (days,),
    )
    return [dict(row) for row in cur.fetchall()]


def fetch_stock_basic(cur: psycopg.Cursor[Any]) -> list[dict[str, Any]]:
    cur.execute('SELECT ts_code, symbol, name FROM stock_basic')
    return [dict(row) for row in cur.fetchall()]


def fetch_active_ts_codes(cur: psycopg.Cursor[Any]) -> set[str]:
    cur.execute(
        """
        SELECT ts_code FROM pool_candidate WHERE active = TRUE
        UNION
        SELECT ts_code FROM pool_recommend WHERE active = TRUE
        """
    )
    results: set[str] = set()
    for row in cur.fetchall():
        ts_code = row['ts_code'] if isinstance(row, dict) else row[0]
        if ts_code:
            normalized = normalize_ts_code(str(ts_code))
            if normalized:
                results.add(normalized)
    return results


def build_candidates(news_rows: list[dict[str, Any]], resolver: StockResolver, existing_active: set[str]) -> tuple[list[CandidateRecord], dict[str, int]]:
    stats = {
        'news_rows': len(news_rows),
        'mentions_total': 0,
        'resolved_mentions': 0,
        'skipped_empty_payload': 0,
        'skipped_unresolved': 0,
        'skipped_invalid_ts_code': 0,
        'skipped_empty_name': 0,
        'skipped_dirty_name': 0,
        'skipped_st_name': 0,
        'skipped_bj_stock': 0,
        'skipped_low_quality_title': 0,
        'skipped_duplicate_same_news': 0,
        'skipped_existing_active': 0,
        'skipped_duplicate_in_batch': 0,
        'weak_signal_retained': 0,
        'high_quality_retained': 0,
        'candidate_count': 0,
    }

    results: list[CandidateRecord] = []
    planned_ts_codes: set[str] = set()

    for row in news_rows:
        stocks, _, _ = normalize_stock_payloads(row.get('stocks') or [])
        if not stocks:
            continue

        title = str(row.get('title') or '').strip()
        title_quality = classify_title_quality(title)

        seen_in_news: set[str] = set()
        for payload in stocks:
            stats['mentions_total'] += 1
            if title_quality == 'skip':
                stats['skipped_low_quality_title'] += 1
                continue

            resolved = resolver.resolve(payload)
            if not resolved.ts_code:
                if payload in ({}, '', None):
                    stats['skipped_empty_payload'] += 1
                else:
                    stats['skipped_unresolved'] += 1
                continue

            ts_code = normalize_ts_code(resolved.ts_code or '') or str(resolved.ts_code or '').strip().upper()
            name = clean_text(resolved.name)

            if not VALID_TS_CODE_RE.match(ts_code):
                stats['skipped_invalid_ts_code'] += 1
                continue
            if not name or is_null_like(name):
                stats['skipped_empty_name'] += 1
                continue
            if is_dirty_name(name):
                stats['skipped_dirty_name'] += 1
                continue
            if is_st_name(name):
                stats['skipped_st_name'] += 1
                continue
            if ts_code.endswith('.BJ'):
                stats['skipped_bj_stock'] += 1
                continue

            if ts_code in seen_in_news:
                stats['skipped_duplicate_same_news'] += 1
                continue
            seen_in_news.add(ts_code)
            stats['resolved_mentions'] += 1

            if ts_code in existing_active:
                stats['skipped_existing_active'] += 1
                continue
            if ts_code in planned_ts_codes:
                stats['skipped_duplicate_in_batch'] += 1
                continue

            planned_ts_codes.add(ts_code)
            news_id = int(row.get('id'))
            if title_quality == 'weak':
                stats['weak_signal_retained'] += 1
            elif title_quality == 'high':
                stats['high_quality_retained'] += 1
            results.append(
                CandidateRecord(
                    news_id=news_id,
                    source=str(row.get('source') or 'unknown').strip() or 'unknown',
                    title=title,
                    effective_time=row.get('effective_time'),
                    ts_code=ts_code,
                    name=name,
                    reason=shorten_reason(title, news_id, quality=title_quality),
                )
            )

    stats['candidate_count'] = len(results)
    return results, stats


def preview_candidates(records: list[CandidateRecord], limit: int = 20) -> None:
    print(f'预览前 {min(limit, len(records))} 条候选:')
    for idx, record in enumerate(records[:limit], start=1):
        when = record.effective_time.strftime('%Y-%m-%d %H:%M:%S') if isinstance(record.effective_time, datetime) else 'unknown'
        print(
            f'{idx:02d}. {record.ts_code} {record.name} | source={record.source} | time={when} | reason={record.reason}'
        )


def insert_candidates(cur: psycopg.Cursor[Any], records: list[CandidateRecord]) -> int:
    inserted = 0
    for record in records:
        cur.execute(
            """
            INSERT INTO pool_candidate
            (ts_code, name, add_date, reason, source, active, created_at, updated_at)
            VALUES (%s, %s, CURRENT_DATE, %s, %s, TRUE, NOW(), NOW())
            ON CONFLICT (ts_code, active) DO UPDATE SET
                active = TRUE,
                updated_at = NOW()
            """,
            (record.ts_code, record.name, record.reason, record.source),
        )
        inserted += 1
    return inserted


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='将 news_data 中提及的股票同步到备选池')
    parser.add_argument('--days', type=int, default=3, help='扫描最近 N 天新闻，默认 3')
    parser.add_argument('--dry-run', action='store_true', help='仅预览，不写入数据库')
    return parser.parse_args()


def run(days: int, dry_run: bool) -> int:
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            before_candidate_active, before_recommend_active = get_active_pool_counts(cur)
            news_rows = fetch_recent_news(cur, days=days)
            resolver = StockResolver(fetch_stock_basic(cur))
            existing_active = fetch_active_ts_codes(cur)
            candidates, stats = build_candidates(news_rows, resolver, existing_active)

            print('📥 news -> candidate pool 同步开始')
            print(f'- 扫描天数: {days}')
            print(f'- 命中新闻: {stats["news_rows"]}')
            print(f'- 股票提及: {stats["mentions_total"]}')
            print(f'- 成功解析: {stats["resolved_mentions"]}')
            print(f'- 标题低质量跳过: {stats["skipped_low_quality_title"]}')
            print(f'- 无效 ts_code 跳过: {stats["skipped_invalid_ts_code"]}')
            print(f'- 空 name 跳过: {stats["skipped_empty_name"]}')
            print(f'- 脏 name 跳过: {stats["skipped_dirty_name"]}')
            print(f'- ST/退市跳过: {stats["skipped_st_name"]}')
            print(f'- 北交所跳过: {stats["skipped_bj_stock"]}')
            print(f'- 已在激活池中跳过: {stats["skipped_existing_active"]}')
            print(f'- 同新闻内重复跳过: {stats["skipped_duplicate_same_news"]}')
            print(f'- 本批重复跳过: {stats["skipped_duplicate_in_batch"]}')
            print(f'- 未解析跳过: {stats["skipped_unresolved"] + stats["skipped_empty_payload"]}')
            print(f'- 弱信号保留: {stats["weak_signal_retained"]}')
            print(f'- 高质量标题保留: {stats["high_quality_retained"]}')
            print(f'- 待写入候选: {len(candidates)}')
            print(f'- pool_candidate active(before): {before_candidate_active}')
            print(f'- pool_recommend active(now): {before_recommend_active}')

            if candidates:
                preview_candidates(candidates, limit=20)
            else:
                print('无待写入候选。')

            if dry_run:
                print('🧪 dry-run 模式，未写入数据库。')
                return 0

            inserted = insert_candidates(cur, candidates)
            conn.commit()

            after_candidate_active, after_recommend_active = get_active_pool_counts(cur)
            print('✅ 写入完成')
            print(f'- 实际写入数量: {inserted}')
            print(f'- pool_candidate active(before -> after): {before_candidate_active} -> {after_candidate_active}')
            print(f'- pool_recommend active(before -> after): {before_recommend_active} -> {after_recommend_active}')
    return 0


def main() -> int:
    args = parse_args()
    if args.days <= 0:
        raise SystemExit('--days 必须大于 0')
    return run(days=args.days, dry_run=args.dry_run)


if __name__ == '__main__':
    raise SystemExit(main())
