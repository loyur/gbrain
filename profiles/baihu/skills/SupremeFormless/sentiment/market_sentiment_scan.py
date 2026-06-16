#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""大盘散户情绪扫描并写入日表。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import date
from html import unescape
from pathlib import Path
from typing import Any, Optional

import psycopg
import requests
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, get_db_url
from skills.SupremeFormless.sentiment.weibo_sentiment_scan import scan_weibo_sentiment
from skills.SupremeFormless.modules.news import NewsAIScorer

ensure_project_paths()

DEFAULT_TIMEOUT = 10
BILIBILI_SOURCE = 'B站热搜'
TOUTIAO_SOURCE = '头条热词'
XIAOHONGSHU_SOURCE = '小红书热榜'

BULLISH_WORDS = ('上涨', '突破', '利好', '增持', '回购', '盈利', '修复', '走强')
BEARISH_WORDS = ('下跌', '暴跌', '利空', '减持', '亏损', '风险', '处罚', '退市')

HTTP_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/124.0.0.0 Safari/537.36'
    ),
    'Accept': 'application/json, text/plain, */*',
}
TOPHUB_HEADERS = {
    **HTTP_HEADERS,
    'Referer': 'https://tophub.today/',
}

TOPHUB_URLS = {
    BILIBILI_SOURCE: 'https://tophub.today/n/74KvxwokxM',
    TOUTIAO_SOURCE: 'https://tophub.today/n/x9ozB4KoXb',
    XIAOHONGSHU_SOURCE: 'https://tophub.today/n/L4MdA5ldxD',
}

BILIBILI_SEARCH_KEYWORDS = ('股市', '美股', '港股', '基金', '芯片', 'AI', '新能源')
MARKET_KEYWORDS = frozenset({
    '股', 'A股', '港股', '美股', '股市', '大盘', '指数', '基金', 'ETF', '债', '债券',
    '央行', '降息', '加息', '通胀', '经济', 'GDP', 'CPI', 'PMI', 'PPI', '贸易', '关税',
    '上市', 'IPO', '退市', '并购', '重组', '涨停', '跌停', '暴涨', '暴跌', '证监会',
    '监管', '比特币', '数字货币', '加密', '黄金', '原油', '石油', '房地产', '楼市', '房价',
    '科技', '芯片', '半导体', 'AI', '人工智能', '算力', '新能源', '光伏', '锂电',
    '人民币', '汇率', '美元', '欧元', '财报', '营收', '利润', '盈利', '亏损', '融资',
    '消费', '财政', '政策', '产业', '市场', '投资', '券商', '信贷', '银行', '险资',
    *BULLISH_WORDS,
    *BEARISH_WORDS,
})


# Stopwords: 高频无意义词，不参与热点词统计
STOPWORDS = {
    # 通用虚词/助词
    '的', '了', '在', '是', '和', '与', '及', '或', '以及', '等', '等等', '之', '于', '从', '到', '把', '被', '让', '给', '对', '为', '以', '而',
    # 常见副词/连词
    '也', '都', '还', '又', '很', '就', '但', '但是', '所以', '因为', '如果', '虽然', '然而', '因此', '而且', '或者', '既然', '只要', '除非',
    # 代词
    '我', '你', '他', '她', '它', '我们', '你们', '他们', '她们', '它们', '这', '那', '这个', '那个', '这些', '那些', '自己',
    # 数量词
    '一个', '一些', '每个', '各个', '此', '各', '每', '第一', '第二', '万', '亿',
    # 常见财经/市场中性词
    '今日', '今日市场', '今日A股', 'A股市场', '沪深两市', '上证指数', '深证成指', '盘中', '收盘', '开盘', '午盘', '早盘', '尾盘', '全天', '市场分析', '市场走势', '市场热点', '板块', '行业', '公司', '企业', '股份', '股票', '股价', '指数', '最新', '最新消息', '最新公告', '最新行情', '投资者', '机构', '散户', '行情', '数据', '消息', '报道',
    # 新闻标题常见词
    '表示', '认为', '指出', '称', '据悉', '了解到', '获悉', '公告', '发布', '公告称', '披露', '报告',
    # 时间词
    '昨日', '本周', '本月', '今年', '去年', '明年', '周一', '周二', '周三', '周四', '周五', '周末',
    # 来源/平台名
    '东方财富', '财联社', '同花顺', '新浪财经', '上证报', '新华社', '央视新闻', '韭研公社',
    # 敏感/无效词
    '涉事', '相关', '详情', '具体情况', '具体情况如何', '究竟', '为何', '何时',
    # 社交平台噪音词
    '热搜', '热搜榜', '榜一', '评论区', '网友', '网友评论', '网友表示',
    # 娱乐/八卦噪音
    '明星', '粉丝', '偶像', '恋爱', '结婚', '离婚', '出轨', '八卦', '吃瓜',
}

TOPIC_RE = re.compile(r'[\u4e00-\u9fa5]{2,8}')

# 日期词 stopword（匹配形如 "4月9日"、"10月1日"、"2023年12月31日"）
DATE_TOKEN_RE = re.compile(r'^\d{1,4}(?:[年\.]\d{1,2})?(?:[月\.]\d{1,2})?(?:日)?$|^\d{1,2}月\d{1,2}日$')

# 纯数字/字母无意义 token
JUNK_TOKEN_RE = re.compile(r'^(?:\d+[\.\-]?)+$|^(?:[A-Za-z]+)$')

# 需要至少包含一个中文字符才视为有效 topic
MUST_HAVE_HAN_RE = re.compile(r'[\u4e00-\u9fa5]')


def _classify(score: float | None, sentiment: str | None, l2_sentiment: str | None, text: str) -> str:
    normalized_l2 = str(l2_sentiment).lower() if l2_sentiment else None
    if normalized_l2 in {'bullish', 'positive', 'slightly_positive'}:
        return 'bullish'
    if normalized_l2 in {'bearish', 'negative', 'slightly_negative'}:
        return 'bearish'
    if normalized_l2 == 'neutral':
        return 'neutral'

    if sentiment:
        s = str(sentiment).lower()
        if 'positive' in s:
            return 'bullish'
        if 'negative' in s:
            return 'bearish'

    if score is not None:
        if score >= 60:
            return 'bullish'
        if score <= 40:
            return 'bearish'

    bull_hits = sum(1 for w in BULLISH_WORDS if w in text)
    bear_hits = sum(1 for w in BEARISH_WORDS if w in text)
    if bull_hits > bear_hits:
        return 'bullish'
    if bear_hits > bull_hits:
        return 'bearish'
    return 'neutral'


def classify_sentiment(
    l2_sentiment: str | None,
    sentiment: str | None = None,
    score: float | None = None,
    text: str = '',
) -> str:
    return _classify(score, sentiment, l2_sentiment, text)


def _clean_text(value: Any) -> str:
    if value is None:
        return ''
    text = unescape(str(value))
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def _normalize_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return max(0, int(value))

    text = _clean_text(value).replace(',', '')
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


def _remaining_timeout(deadline: float | None) -> float:
    if deadline is None:
        return float(DEFAULT_TIMEOUT)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('请求超时')
    return float(max(1.0, min(DEFAULT_TIMEOUT, remaining)))


def _request_json(url: str, *, params: Optional[dict[str, Any]] = None,
                  headers: Optional[dict[str, str]] = None,
                  deadline: float | None = None) -> dict[str, Any]:
    response = requests.get(
        url,
        params=params,
        headers={**HTTP_HEADERS, **(headers or {})},
        timeout=_remaining_timeout(deadline),
    )
    response.raise_for_status()
    return response.json()


def _request_text(url: str, *, params: Optional[dict[str, Any]] = None,
                  headers: Optional[dict[str, str]] = None,
                  deadline: float | None = None) -> str:
    response = requests.get(
        url,
        params=params,
        headers={**HTTP_HEADERS, **(headers or {})},
        timeout=_remaining_timeout(deadline),
    )
    response.raise_for_status()
    return response.text


def _is_market_related(text: str) -> bool:
    cleaned = _clean_text(text)
    return any(keyword in cleaned for keyword in MARKET_KEYWORDS)


def _append_topic_tokens(topic_counter: Counter[str], text: str) -> None:
    for token in TOPIC_RE.findall(text):
        if (len(token) >= 3
                and MUST_HAVE_HAN_RE.search(token)
                and token not in STOPWORDS
                and not DATE_TOKEN_RE.match(token)
                and not JUNK_TOKEN_RE.match(token)
                and token not in {'今天市场', '公司公告', '东方财富', '财联社', '同花顺', '新浪财经'}):
            topic_counter[token] += 1


def _empty_source_result(*, error: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        'bullish': 0,
        'bearish': 0,
        'neutral': 0,
        'sentiment_score': 50.0,
        'hot_items': [],
    }
    if error:
        result['error'] = error
    return result


def _score_hot_item(title: str, content: str, source: str, scorer: NewsAIScorer) -> tuple[float, str]:
    score = float(scorer.calculate_score(title=title, content=content, source=source))
    sentiment = _classify(score, None, None, f'{title} {content}')

    if sentiment == 'bullish' and score < 60:
        score = 60.0
    elif sentiment == 'bearish' and score > 40:
        score = 40.0

    return round(score, 2), sentiment


def _select_candidate_items(items: list[dict[str, Any]], limit: int = 20) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()

    for item in sorted(items, key=lambda row: row.get('hot_value', 0), reverse=True):
        title = _clean_text(item.get('title'))
        if not title:
            continue
        dedupe_key = f"{item.get('id') or ''}|{title}"
        if dedupe_key in seen or title in seen:
            continue
        seen.add(dedupe_key)
        seen.add(title)
        normalized = {
            'id': item.get('id') or title,
            'title': title,
            'content': _clean_text(item.get('content')),
            'hot_value': max(1, _normalize_int(item.get('hot_value'))),
        }
        deduped.append(normalized)

    market_items = [item for item in deduped if _is_market_related(f"{item['title']} {item['content']}")]
    if market_items:
        return market_items[:limit]
    return deduped[: min(limit, 10)]


def _build_sentiment_result(items: list[dict[str, Any]], source: str) -> dict[str, Any]:
    selected_items = _select_candidate_items(items)
    if not selected_items:
        return _empty_source_result()

    scorer = NewsAIScorer()
    try:
        bullish = bearish = neutral = 0
        total_weight = 0.0
        weighted_score = 0.0
        hot_items: list[dict[str, Any]] = []

        for item in selected_items:
            title = item['title']
            content = item['content']
            hot_value = max(1, _normalize_int(item['hot_value']))
            score, sentiment = _score_hot_item(title, content, source, scorer)

            if sentiment == 'bullish':
                bullish += 1
            elif sentiment == 'bearish':
                bearish += 1
            else:
                neutral += 1

            total_weight += hot_value
            weighted_score += score * hot_value
            hot_items.append(
                {
                    'title': title,
                    'score': score,
                    'sentiment': sentiment,
                    'hot_value': hot_value,
                }
            )

        sentiment_score = weighted_score / total_weight if total_weight > 0 else 50.0
        return {
            'bullish': bullish,
            'bearish': bearish,
            'neutral': neutral,
            'sentiment_score': round(sentiment_score, 2),
            'hot_items': hot_items[:10],
        }
    finally:
        scorer.close()


def _extract_bilibili_items(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items, start=1):
        title = _clean_text(item.get('title'))
        if not title:
            continue

        stat = item.get('stat') if isinstance(item.get('stat'), dict) else {}
        author = _clean_text(item.get('author') or item.get('owner', {}).get('name') if isinstance(item.get('owner'), dict) else '')
        desc = _clean_text(item.get('desc') or item.get('description') or item.get('dynamic'))
        tags = _clean_text(item.get('tag') or item.get('tname'))

        view = _normalize_int(item.get('play') or item.get('view') or stat.get('view'))
        like = _normalize_int(item.get('like') or stat.get('like'))
        coin = _normalize_int(item.get('coin') or stat.get('coin'))
        favorite = _normalize_int(item.get('favorites') or item.get('favorite') or stat.get('favorite'))
        danmaku = _normalize_int(item.get('danmaku') or item.get('video_review') or stat.get('reply'))
        hot_value = max(1, view // 100 + like + coin * 2 + favorite * 2 + danmaku)

        items.append(
            {
                'id': item.get('bvid') or item.get('aid') or item.get('id') or f'bili-{idx}',
                'title': title,
                'content': ' '.join(part for part in (desc, author, tags) if part).strip(),
                'hot_value': hot_value,
            }
        )
    return items


def _fetch_tophub_items(url: str, source: str, deadline: float | None = None) -> list[dict[str, Any]]:
    html = _request_text(url, headers=TOPHUB_HEADERS, deadline=deadline)
    if '安全验证' in html or '异常访问' in html:
        return []

    soup = BeautifulSoup(html, 'html.parser')
    items: list[dict[str, Any]] = []
    for idx, anchor in enumerate(soup.select('a[itemid]'), start=1):
        box = anchor.select_one('.cc-cd-cb-ll')
        title = _clean_text(box.select_one('.t').get_text(' ', strip=True) if box and box.select_one('.t') else anchor.get_text(' ', strip=True))
        if len(re.sub(r'\W+', '', title)) < 2:
            continue

        metric_text = _clean_text(box.select_one('.e').get_text(' ', strip=True) if box and box.select_one('.e') else '')
        rank_text = _clean_text(box.select_one('.s').get_text(' ', strip=True) if box and box.select_one('.s') else '')
        rank = _normalize_int(rank_text)
        hot_value = _normalize_int(metric_text)
        if hot_value <= 0:
            hot_value = max(1, 100 - rank if rank > 0 else 100 - idx)

        items.append(
            {
                'id': anchor.get('itemid') or anchor.get('href') or f'{source}-{idx}',
                'title': title,
                'content': metric_text,
                'hot_value': hot_value,
            }
        )
    return items


def _fetch_xiaohongshu_explore_items(deadline: float | None = None) -> list[dict[str, Any]]:
    html = _request_text(
        'https://www.xiaohongshu.com/explore',
        headers={'Referer': 'https://www.xiaohongshu.com/'},
        deadline=deadline,
    )
    soup = BeautifulSoup(html, 'html.parser')

    items: list[dict[str, Any]] = []
    for idx, note in enumerate(soup.select('section.note-item'), start=1):
        title_node = note.select_one('.title') or note.select_one('[class*=title]')
        title = _clean_text(title_node.get_text(' ', strip=True) if title_node else '')
        if not title:
            continue

        author_node = note.select_one('.author') or note.select_one('[class*=author]')
        count_node = note.select_one('.count') or note.select_one('[class*=count]')
        author = _clean_text(author_node.get_text(' ', strip=True) if author_node else '')
        liked = _clean_text(count_node.get_text(' ', strip=True) if count_node else '')
        hot_value = _normalize_int(liked)
        if hot_value <= 0:
            hot_value = max(1, 100 - idx)

        href_node = note.select_one('a[href]')
        items.append(
            {
                'id': href_node.get('href') if href_node else f'xhs-{idx}',
                'title': title,
                'content': ' '.join(part for part in (author, liked) if part).strip(),
                'hot_value': hot_value,
            }
        )
    return items


def scan_bilibili_sentiment() -> dict[str, Any]:
    """爬取 B 站热搜/热词，返回统一情绪结构。"""
    deadline = time.monotonic() + DEFAULT_TIMEOUT
    items: list[dict[str, Any]] = []

    try:
        payload = _request_json(
            'https://api.bilibili.com/x/web-interface/ranking/v2',
            headers={'Referer': 'https://www.bilibili.com/'},
            deadline=deadline,
        )
        if payload.get('code') == 0:
            data = payload.get('data') or {}
            if isinstance(data, list):
                items.extend(_extract_bilibili_items(data))
            elif isinstance(data, dict):
                candidate = data.get('list') or data.get('items') or data.get('archives') or []
                if isinstance(candidate, list):
                    items.extend(_extract_bilibili_items(candidate))
    except Exception:
        pass

    try:
        payload = _request_json(
            'https://api.bilibili.com/x/web-interface/popular',
            params={'pn': 1, 'ps': 50},
            headers={'Referer': 'https://www.bilibili.com/'},
            deadline=deadline,
        )
        if payload.get('code') == 0:
            popular_items = payload.get('data', {}).get('list') or []
            if isinstance(popular_items, list):
                items.extend(_extract_bilibili_items(popular_items))
    except Exception:
        pass

    for keyword in BILIBILI_SEARCH_KEYWORDS:
        if sum(1 for item in items if _is_market_related(f"{item.get('title', '')} {item.get('content', '')}")) >= 12:
            break
        try:
            payload = _request_json(
                'https://api.bilibili.com/x/web-interface/search/type',
                params={
                    'search_type': 'video',
                    'keyword': keyword,
                    'page': 1,
                    'page_size': 6,
                    'order': 'click',
                },
                headers={'Referer': 'https://search.bilibili.com/'},
                deadline=deadline,
            )
            if payload.get('code') == 0:
                search_items = payload.get('data', {}).get('result') or []
                if isinstance(search_items, list):
                    items.extend(_extract_bilibili_items(search_items))
        except Exception:
            continue

    if not items:
        try:
            items.extend(_fetch_tophub_items(TOPHUB_URLS[BILIBILI_SOURCE], BILIBILI_SOURCE, deadline=deadline))
        except Exception:
            pass

    return _build_sentiment_result(items, BILIBILI_SOURCE)


def scan_toutiao_sentiment() -> dict[str, Any]:
    """爬取头条热词/热搜，返回统一情绪结构。"""
    deadline = time.monotonic() + DEFAULT_TIMEOUT
    items: list[dict[str, Any]] = []

    try:
        payload = _request_json(
            'https://www.toutiao.com/hot-event/hot-board/',
            params={'origin': 'toutiao_pc'},
            headers={'Referer': 'https://www.toutiao.com/'},
            deadline=deadline,
        )
        raw_items = payload.get('data') or []
        if isinstance(raw_items, list):
            for idx, item in enumerate(raw_items, start=1):
                title = _clean_text(item.get('Title') or item.get('title'))
                if not title:
                    continue
                metric_text = _clean_text(item.get('HotValue') or item.get('hot_value'))
                hot_value = _normalize_int(metric_text)
                if hot_value <= 0:
                    hot_value = max(1, 100 - idx)
                items.append(
                    {
                        'id': item.get('ClusterId') or item.get('Url') or f'toutiao-{idx}',
                        'title': title,
                        'content': ' '.join(
                            part for part in (
                                _clean_text(item.get('Label')),
                                _clean_text(item.get('LabelDesc')),
                                metric_text,
                            )
                            if part
                        ).strip(),
                        'hot_value': hot_value,
                    }
                )
    except Exception:
        pass

    if not items:
        try:
            items.extend(_fetch_tophub_items(TOPHUB_URLS[TOUTIAO_SOURCE], TOUTIAO_SOURCE, deadline=deadline))
        except Exception:
            pass

    return _build_sentiment_result(items, TOUTIAO_SOURCE)


def scan_xiaohongshu_sentiment() -> dict[str, Any]:
    """爬取小红书热词/热搜，返回统一情绪结构。"""
    deadline = time.monotonic() + DEFAULT_TIMEOUT
    items: list[dict[str, Any]] = []

    try:
        items.extend(_fetch_tophub_items(TOPHUB_URLS[XIAOHONGSHU_SOURCE], XIAOHONGSHU_SOURCE, deadline=deadline))
    except Exception:
        pass

    if not items:
        try:
            items.extend(_fetch_xiaohongshu_explore_items(deadline=deadline))
        except Exception:
            pass

    return _build_sentiment_result(items, XIAOHONGSHU_SOURCE)


def _merge_source_result(by_source: dict[str, dict[str, Any]], topic_counter: Counter[str],
                         source_name: str, result: dict[str, Any],
                         bullish: float, bearish: float, neutral: float) -> tuple[float, float, float]:
    source_bullish = float(result.get('bullish', 0) or 0)
    source_bearish = float(result.get('bearish', 0) or 0)
    source_neutral = float(result.get('neutral', 0) or 0)

    by_source[source_name] = {
        'bullish': round(source_bullish, 2),
        'bearish': round(source_bearish, 2),
        'neutral': round(source_neutral, 2),
        'sentiment_score': float(result.get('sentiment_score', 50.0) or 50.0),
        'hot_items': result.get('hot_items', []),
    }
    if result.get('error'):
        by_source[source_name]['error'] = result['error']

    for item in result.get('hot_items', []):
        _append_topic_tokens(topic_counter, _clean_text(item.get('title')))

    return bullish + source_bullish, bearish + source_bearish, neutral + source_neutral


def scan_market_sentiment() -> dict[str, Any]:
    """执行市场情绪聚合并返回 runner 友好的结构化结果。"""
    print('🧭 开始执行大盘散户情绪扫描...')

    weibo_result: Optional[dict[str, Any]] = None
    bilibili_result: dict[str, Any] = _empty_source_result()
    toutiao_result: dict[str, Any] = _empty_source_result()
    xiaohongshu_result: dict[str, Any] = _empty_source_result()

    try:
        weibo_result = scan_weibo_sentiment()
    except Exception as exc:
        print(f'⚠️ 微博热搜情绪扫描失败，跳过微博来源: {exc}')

    for source_name, scanner in (
        (BILIBILI_SOURCE, scan_bilibili_sentiment),
        (TOUTIAO_SOURCE, scan_toutiao_sentiment),
        (XIAOHONGSHU_SOURCE, scan_xiaohongshu_sentiment),
    ):
        try:
            result = scanner()
        except Exception as exc:
            print(f'⚠️ {source_name}情绪扫描失败，使用空结果兜底: {exc}')
            result = _empty_source_result(error=str(exc))

        if source_name == BILIBILI_SOURCE:
            bilibili_result = result
        elif source_name == TOUTIAO_SOURCE:
            toutiao_result = result
        else:
            xiaohongshu_result = result

    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT source, title, content, score, sentiment, l2_sentiment, COALESCE(pub_date, created_at)
                FROM news_data
                WHERE COALESCE(pub_date, created_at, NOW()) >= NOW() - INTERVAL '12 hours'
                  AND COALESCE(source, '') NOT ILIKE '%%知识星球%%'
                  AND COALESCE(source, '') NOT ILIKE '%%zsxq%%'
                ORDER BY COALESCE(pub_date, created_at, NOW()) DESC
                LIMIT 2000
                """,
            )
            rows = cur.fetchall()

            news_bullish = news_bearish = news_neutral = 0
            by_source: dict[str, dict[str, Any]] = {}
            topic_counter: Counter[str] = Counter()

            for source, title, content, score, sentiment, l2_sentiment, _ in rows:
                source_name = str(source or '未知来源')
                text = f'{title or ""} {content or ""}'
                cls = _classify(score, sentiment, l2_sentiment, text)

                by_source.setdefault(source_name, {'bullish': 0, 'bearish': 0, 'neutral': 0})
                by_source[source_name][cls] += 1

                if cls == 'bullish':
                    news_bullish += 1
                elif cls == 'bearish':
                    news_bearish += 1
                else:
                    news_neutral += 1

                _append_topic_tokens(topic_counter, text)

            bullish = float(news_bullish)
            bearish = float(news_bearish)
            neutral = float(news_neutral)

            if weibo_result:
                weibo_bullish = float(weibo_result.get('weibo_bullish', 0.0) or 0.0)
                weibo_bearish = float(weibo_result.get('weibo_bearish', 0.0) or 0.0)
                weibo_neutral = float(weibo_result.get('weibo_neutral', 0.0) or 0.0)
                by_source['微博热搜'] = {
                    'bullish': round(weibo_bullish, 2),
                    'bearish': round(weibo_bearish, 2),
                    'neutral': round(weibo_neutral, 2),
                    'sentiment_score': float(weibo_result.get('weibo_sentiment_score', 50.0) or 50.0),
                    'hot_items': weibo_result.get('weibo_breakdown', []),
                    'skipped': weibo_result.get('weibo_skipped', 0),
                }
                bullish += weibo_bullish
                bearish += weibo_bearish
                neutral += weibo_neutral
                for item in weibo_result.get('weibo_breakdown', []):
                    _append_topic_tokens(topic_counter, _clean_text(item.get('title')))

            bullish, bearish, neutral = _merge_source_result(
                by_source, topic_counter, BILIBILI_SOURCE, bilibili_result, bullish, bearish, neutral
            )
            bullish, bearish, neutral = _merge_source_result(
                by_source, topic_counter, TOUTIAO_SOURCE, toutiao_result, bullish, bearish, neutral
            )
            bullish, bearish, neutral = _merge_source_result(
                by_source, topic_counter, XIAOHONGSHU_SOURCE, xiaohongshu_result, bullish, bearish, neutral
            )

            total = bullish + bearish + neutral
            sentiment_score = 50.0
            if total > 0:
                sentiment_score = max(0.0, min(100.0, 50 + (bullish - bearish) * 100 / total))

            if sentiment_score >= 60:
                label = '乐观'
            elif sentiment_score <= 40:
                label = '悲观'
            else:
                label = '中性'

            top_topics = [k for k, _ in topic_counter.most_common(10)]
            trade_date = date.today()

            cur.execute(
                """
                INSERT INTO sf.market_sentiment_daily
                (trade_date, bullish_count, bearish_count, total_count, sentiment_score, sentiment_label, platform_breakdown, top_topics)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (trade_date) DO UPDATE SET
                    bullish_count = EXCLUDED.bullish_count,
                    bearish_count = EXCLUDED.bearish_count,
                    total_count = EXCLUDED.total_count,
                    sentiment_score = EXCLUDED.sentiment_score,
                    sentiment_label = EXCLUDED.sentiment_label,
                    platform_breakdown = EXCLUDED.platform_breakdown,
                    top_topics = EXCLUDED.top_topics
                """,
                (
                    trade_date,
                    int(round(bullish)),
                    int(round(bearish)),
                    int(round(total)),
                    round(sentiment_score, 2),
                    label,
                    json.dumps(by_source, ensure_ascii=False),
                    json.dumps(top_topics, ensure_ascii=False),
                ),
            )
            conn.commit()

    print('📊 情绪扫描结果')
    print(f'- 时间: {date.today()}')
    print(f'- 总样本: {int(round(total))}')
    print(f'- 看多: {bullish:.2f} | 看空: {bearish:.2f} | 中性: {neutral:.2f}')
    print(f'- 情绪分: {sentiment_score:.2f} ({label})')
    print(f"- 热点: {'、'.join(top_topics[:5]) if top_topics else '暂无'}")
    print('- 来源拆分:')
    for source_name, payload in by_source.items():
        source_score = payload.get('sentiment_score')
        score_text = f' | 分 {float(source_score):.2f}' if source_score is not None else ''
        print(
            f"  * {source_name}: 多 {float(payload.get('bullish', 0)):.2f}"
            f" | 空 {float(payload.get('bearish', 0)):.2f}"
            f" | 中 {float(payload.get('neutral', 0)):.2f}{score_text}"
        )
    print('✅ 市场情绪日表已更新')

    return {
        'status': 'success',
        'items_crawled': int(round(total)),
        'trade_date': trade_date.isoformat(),
        'sentiment_score': round(sentiment_score, 2),
        'sentiment_label': label,
        'top_topics': top_topics,
        'platform_breakdown': by_source,
        'note': f'微博市场情绪已更新 ({label} {round(sentiment_score, 2)})',
    }


def run() -> int:
    scan_market_sentiment()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='🧭 大盘散户情绪扫描')
    parser.parse_args()
    return run()


if __name__ == '__main__':
    raise SystemExit(main())
