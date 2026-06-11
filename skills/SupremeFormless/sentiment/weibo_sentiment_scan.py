#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微博热搜情绪扫描。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths
from skills.SupremeFormless.data.akshare_client import default_client as akshare_client
from skills.SupremeFormless.modules.news import NewsAIScorer

ensure_project_paths()

WEIBO_SOURCE = '微博热搜'
DEFAULT_TIMEOUT = 10


def _normalize_hot_value(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return max(0, int(value))

    text = str(value).strip().replace(',', '')
    if not text:
        return 0

    multiplier = 1
    if text.endswith('亿'):
        multiplier = 100000000
        text = text[:-1]
    elif text.endswith('万'):
        multiplier = 10000
        text = text[:-1]

    try:
        return max(0, int(float(text) * multiplier))
    except (TypeError, ValueError):
        digits = ''.join(ch for ch in text if ch.isdigit())
        return int(digits) if digits else 0


def _extract_title(record: dict[str, Any]) -> str:
    for key in ('title', 'keyword', 'word', 'note', 'desc'):
        value = record.get(key)
        if value:
            return str(value).strip()
    return ''


def _extract_hot_value(record: dict[str, Any]) -> int:
    for key in ('hotValue', 'hot_value', 'raw_hot', 'num', 'hot', 'score'):
        hot_value = _normalize_hot_value(record.get(key))
        if hot_value > 0:
            return hot_value
    return 0


def _extract_content(record: dict[str, Any]) -> str:
    for key in ('content', 'text', 'full_text', 'detail_text', 'description', 'detail', 'summary'):
        value = record.get(key)
        if value:
            return str(value).strip()
    return ''


def _fetch_weibo_hot_search_from_akshare() -> pd.DataFrame:
    rows = akshare_client.fetch_weibo_hot_search()
    if rows:
        return pd.DataFrame(rows)
    raise AttributeError('akshare 未返回可用的微博热搜数据')


def _fetch_weibo_hot_search_from_ajax() -> pd.DataFrame:
    url = 'https://weibo.com/ajax/side/hotSearch'
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': 'https://weibo.com/hot/search',
        'Accept': 'application/json, text/plain, */*',
    }
    response = requests.get(url, headers=headers, timeout=DEFAULT_TIMEOUT)
    response.raise_for_status()
    payload = response.json()

    items = payload.get('data', {}).get('realtime') or []
    normalized_items: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue

        title = _extract_title(item)
        if not title:
            continue

        hot_value = _extract_hot_value(item)
        if hot_value <= 0:
            hot_value = max(1, len(items) - idx + 1)

        normalized_items.append(
            {
                'rank': item.get('realpos') or item.get('rank') or idx,
                'title': title,
                'content': _extract_content(item),
                'hotValue': hot_value,
                'label_name': item.get('label_name') or item.get('category') or '',
            }
        )

    return pd.DataFrame(normalized_items)


def fetch_weibo_hot_search_df() -> pd.DataFrame:
    """获取微博热搜主榜数据。"""
    last_error: Optional[Exception] = None

    for loader in (_fetch_weibo_hot_search_from_akshare, _fetch_weibo_hot_search_from_ajax):
        try:
            df = loader()
            if isinstance(df, pd.DataFrame) and not df.empty:
                return df
        except Exception as exc:  # pragma: no cover - 网络依赖兜底
            last_error = exc

    if last_error is not None:
        raise RuntimeError(f'获取微博热搜失败: {last_error}') from last_error
    raise RuntimeError('获取微博热搜失败: 返回空数据')


# 金融相关关键词 — 用于过滤非金融微博热搜
FINANCE_KEYWORDS = frozenset({
    '股', 'A股', '港股', '美股', '股市', '大盘', '指数', '沪指', '深成指',
    '基金', 'ETF', '债', '利率', '央行', '降息', '加息', '通胀',
    '经济', 'GDP', 'CPI', 'PMI', 'PPI',
    '贸易', '关税', '出口', '进口',
    '上市', 'IPO', '退市', '并购', '重组',
    '涨停', '跌停', '暴涨', '暴跌', '熔断',
    '央行', '银保', '证监会', '监管', '罚款',
    '比特币', '数字货币', '加密', '黄金', '原油', '石油',
    '房地产', '楼市', '房价',
    '科技', '芯片', '半导体', 'AI', '人工智能', '新能源', '光伏', '锂电',
    '人民币', '汇率', '美元', '欧元',
    '财报', '营收', '利润', '盈利', '亏损',
    '仓位', '持仓', '杠杆', '融资', '北向', '南向',
})


def _is_finance_related(title: str) -> bool:
    """判断热搜标题是否与金融/市场相关。"""
    return any(kw in title for kw in FINANCE_KEYWORDS)


def _classify_sentiment(sentiment: str) -> str:
    if sentiment in {'positive', 'slightly_positive'}:
        return 'bullish'
    if sentiment in {'negative', 'slightly_negative'}:
        return 'bearish'
    return 'neutral'


def scan_weibo_sentiment(limit: int = 50) -> dict[str, Any]:
    """扫描微博热搜情绪并返回加权汇总。"""
    scorer = NewsAIScorer()
    try:
        raw_df = fetch_weibo_hot_search_df()
        records = raw_df.to_dict(orient='records')

        breakdown: list[dict[str, Any]] = []
        bullish_weight = 0.0
        bearish_weight = 0.0
        neutral_weight = 0.0
        total_weight = 0.0
        weighted_score = 0.0
        bullish_count = 0
        bearish_count = 0
        neutral_count = 0
        skipped_count = 0

        for idx, record in enumerate(records[:limit], start=1):
            title = _extract_title(record)
            if not title:
                continue

            content = _extract_content(record)

            # 过滤非金融相关热搜
            if not _is_finance_related(title):
                skipped_count += 1
                continue

            hot_value = _extract_hot_value(record)
            if hot_value <= 0:
                hot_value = max(1, limit - idx + 1)

            score = scorer.calculate_score(title=title, content=content, source=WEIBO_SOURCE)
            sentiment = scorer.get_sentiment(score)
            sentiment_class = _classify_sentiment(sentiment)

            total_weight += hot_value
            weighted_score += score * hot_value
            if sentiment_class == 'bullish':
                bullish_weight += hot_value
                bullish_count += 1
            elif sentiment_class == 'bearish':
                bearish_weight += hot_value
                bearish_count += 1
            else:
                neutral_weight += hot_value
                neutral_count += 1

            breakdown.append(
                {
                    'rank': record.get('rank') or record.get('realpos') or idx,
                    'title': title,
                    'hotValue': hot_value,
                    'score': round(score, 2),
                    'sentiment': sentiment_class,
                }
            )

        if total_weight <= 0:
            total_weight = 1.0

        sentiment_score = weighted_score / total_weight
        return {
            # 样本计数（用于 market_sentiment_scan 的 bullish/bearish/neutral 统计）
            'weibo_bullish': float(bullish_count),
            'weibo_bearish': float(bearish_count),
            'weibo_neutral': float(neutral_count),
            # 权重信息（仅用于参考/调试）
            'weibo_bullish_weight': round(bullish_weight, 2),
            'weibo_bearish_weight': round(bearish_weight, 2),
            'weibo_neutral_weight': round(neutral_weight, 2),
            'weibo_sentiment_score': round(sentiment_score, 2),
            'weibo_breakdown': breakdown,
            'weibo_skipped': skipped_count,
        }
    finally:
        scorer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description='微博热搜情绪扫描')
    parser.add_argument('--limit', type=int, default=50, help='扫描条数')
    args = parser.parse_args()

    result = scan_weibo_sentiment(limit=max(1, args.limit))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
