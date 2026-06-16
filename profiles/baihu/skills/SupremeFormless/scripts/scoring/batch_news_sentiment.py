#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量补全新闻 L1/L2 情绪评分。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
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
from skills.SupremeFormless.modules.news import NewsAIScorer

ensure_project_paths()

POS_TITLE = ('涨停', '突破', '中标', '业绩预增', '回购', '增持', '利好', '创新高')
NEG_TITLE = ('跌停', '减持', '立案', '处罚', '预亏', '暴雷', '退市', '利空')


def _extract_stock_codes(row: tuple[Any, ...]) -> list[str]:
    stock_codes = row[6]
    stocks_field = row[7]
    result: set[str] = set()

    if isinstance(stock_codes, list):
        result.update(str(x) for x in stock_codes if x)
    elif isinstance(stock_codes, str) and stock_codes.strip():
        parts = [p.strip() for p in stock_codes.replace('{', '').replace('}', '').split(',')]
        result.update(p for p in parts if p)

    if stocks_field:
        try:
            payload = stocks_field if isinstance(stocks_field, (dict, list)) else json.loads(stocks_field)
            if isinstance(payload, list):
                for item in payload:
                    if isinstance(item, str):
                        if re.match(r'\d{6}\.(SH|SZ|BJ)', item):
                            result.add(item)
                    elif isinstance(item, dict):
                        code = str(item.get('ts_code') or item.get('code') or '').strip()
                        if code:
                            result.add(code)
        except Exception:
            pass
    return sorted(result)


def _heuristic_l2(title: str, content: str, l1_score: float, stock_codes: list[str]) -> tuple[str, float]:
    text = f'{title or ""} {content or ""}'
    delta = 0.0

    if len(stock_codes) >= 3:
        delta += 8
    elif len(stock_codes) == 2:
        delta += 4

    for kw in POS_TITLE:
        if kw in text:
            delta += 6
    for kw in NEG_TITLE:
        if kw in text:
            delta -= 6

    if '财联社' in text or '公告' in text or '证监会' in text:
        delta += 2

    l2_score = max(0.0, min(100.0, round(float(l1_score) + delta, 1)))
    if l2_score >= 67:
        sentiment = 'bullish'
    elif l2_score <= 40:
        sentiment = 'bearish'
    else:
        sentiment = 'neutral'
    return sentiment, l2_score


def run(limit: int) -> int:
    print('📰 开始批量补全新闻情绪评分（L1 + L2）...')
    scorer = NewsAIScorer()

    sql = """
    SELECT id, msg_id, title, content, source, pub_date, stock_codes, stocks
    FROM news_data
    WHERE COALESCE(updated_at, created_at, NOW()) >= NOW() - INTERVAL '3 days'
      AND (l2_sentiment IS NULL OR l2_score IS NULL)
    ORDER BY COALESCE(pub_date, created_at, NOW()) DESC
    LIMIT %s
    """

    processed = 0
    failed = 0
    bullish = 0
    bearish = 0

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (limit,))
            rows = cur.fetchall()

            print(f'📦 待处理新闻: {len(rows)} 条')
            update_vals: list[tuple[Any, ...]] = []
            for idx, row in enumerate(rows, start=1):
                try:
                    news_id, msg_id, title, content, source = row[0], row[1], row[2] or '', row[3] or '', row[4] or ''
                    stock_codes = _extract_stock_codes(row)

                    l1_score = scorer.calculate_score(title, content, source)
                    l1_sentiment = scorer.get_sentiment(l1_score)
                    l2_sentiment, l2_score = _heuristic_l2(title, content, l1_score, stock_codes)

                    if l2_sentiment == 'bullish':
                        bullish += 1
                    elif l2_sentiment == 'bearish':
                        bearish += 1

                    update_vals.append((l1_score, l1_sentiment, l2_sentiment, l2_score, news_id))
                    processed += 1
                    print(f'✅ [{idx}/{len(rows)}] {msg_id or news_id} -> L1:{l1_score:.1f} L2:{l2_score:.1f} {l2_sentiment}')
                except Exception as exc:
                    failed += 1
                    print(f'❌ [{idx}/{len(rows)}] 处理失败: {exc}')
            if update_vals:
                cur.executemany(
                    """
                    UPDATE news_data
                    SET score = %s,
                        sentiment = %s,
                        l2_sentiment = %s,
                        l2_score = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    update_vals,
                )
            conn.commit()

    print('\n📊 处理汇总')
    print(f'- 成功: {processed}')
    print(f'- 失败: {failed}')
    print(f'- 看多: {bullish}')
    print(f'- 看空: {bearish}')
    print(f'- 中性: {max(0, processed - bullish - bearish)}')
    scorer.close()
    return 0 if failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description='🧠 批量新闻情绪补算（L1+L2）')
    parser.add_argument('--limit', type=int, default=1000, help='最大处理条数，默认1000')
    args = parser.parse_args()
    return run(limit=args.limit)


if __name__ == '__main__':
    raise SystemExit(main())
