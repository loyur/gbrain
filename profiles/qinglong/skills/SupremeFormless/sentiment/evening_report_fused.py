#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
融合版晚间报告 (21:00)

合并：
  - 18:30 每日市场复盘 (skills/daily-review/scripts/daily_review_job.py)
  - 21:00 大象无形晚间报告 (skills/SupremeFormless/scripts/scoring/three_dimension_report.py)

融合后报告结构（6 段）：
  第一部分：市场全景（重磅财经 + 大盘表现）
  第二部分：推荐股票池 + 持仓股票池
  雪球×韭研持仓个股情绪：融合情绪分 + 多空比 + 关键词 + 采样观点
  第三部分：投资建议
  第四部分：综合分析 — 推荐关注和规避的A股题材板块
  第五部分：详细且明确的风险提示

输出：
  - OpenClaw cron 摘要：主报告（五段式，控制在 28KB 内）
  - 邮件：完整报告（含深度技术分析附录）
  - 文件归档：skills/SupremeFormless/public/evening_report/YYYY-MM-DD.md
"""

from __future__ import annotations

import argparse
import re
import logging
import os
import subprocess
import sys
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import psycopg
except ImportError:
    psycopg = None  # type: ignore[assignment]

# ─── Path setup ──────────────────────────────────────────────────
FUSED_PATH = Path(__file__).resolve()
SF_ROOT = FUSED_PATH.parents[1]  # skills/SupremeFormless/
WORKSPACE_ROOT = SF_ROOT.parents[1]  # workspace/

for p in (str(WORKSPACE_ROOT), str(SF_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

# ─── Logging (before importing modules that configure their own) ─
LOG_DIR = WORKSPACE_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stderr),
        logging.FileHandler(LOG_DIR / "evening_report_fused.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("evening_report_fused")

# ─── Import from source scripts ──────────────────────────────────
# daily_review_job has been merged into SupremeFormless as skills/SupremeFormless/scripts/report/daily_review_job.py
# It is not present on disk; the evening report now runs standalone.
# We inline the needed helpers from daily_review_job below.

# Inline stubs for daily_review_job helpers that fused report still references
import datetime as _dt

def _safe_float(val, default=0.0):
    try:
        return float(val) if val is not None else default
    except (ValueError, TypeError):
        return default

def _format_pct(val):
    v = _safe_float(val)
    return f"{v:+.2f}%" if v != 0 else "0.00%"

def _format_turnover_wanyi(val):
    v = _safe_float(val)
    return f"{v/1e8:.1f}亿元" if v else "暂无数据"

def _format_stock_list(stocks, max_items=10):
    items = []
    for s in (stocks or [])[:max_items]:
        name = s.get("name") or s.get("ts_code", "")
        pct = s.get("pct_chg")
        items.append(f"{name}({_format_pct(pct)})")
    return "、".join(items) or "暂无"

try:
    from skills.SupremeFormless.sentiment.fused_sentiment import get_fused_portfolio_sentiments
except ImportError:
    get_fused_portfolio_sentiments = None

# Placeholder stubs for functions that may be called from _build_part4_sector_analysis
# These are best-effort; if the real daily_review_job existed they'd be imported.
def _match_sector_news(sector_name, sector_data):
    return None, {}

def _sector_tech_sentence(info):
    return info.get("tech_summary", "技术面待评估")

# Placeholder for get_today_or_last_trade_date
def get_today_or_last_trade_date():
    today = _dt.date.today()
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT to_date(MAX(left(replace(trade_date::text, '-', ''), 8)), 'YYYYMMDD')
                    FROM public.stock_daily
                    WHERE left(replace(trade_date::text, '-', ''), 8) <= %s
                    """,
                    (today.strftime("%Y%m%d"),),
                )
                row = cur.fetchone()
                if row and row[0]:
                    return row[0]
    except Exception as exc:
        logger.warning("交易日回退查询失败，使用周末启发式: %s", exc)

    wd = today.weekday()
    if wd >= 5:
        today -= _dt.timedelta(days=wd - 4)
    return today

DAILY_NEWS_IMPORTANT_DIR = WORKSPACE_ROOT / "state" / "reports" / "daily_news_important"
DAILY_INFO_WIKI_DIR = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled" / "每日信息汇总"
NO_IMPORTANT_NEWS_TEXT = "今日重磅财经暂无数据"
PART3_DEEPSEEK_MODEL = os.environ.get("SF_PART3_DEEPSEEK_MODEL", "deepseek/deepseek-v4-flash")

INDEX_CODES = {
    "000001.SH": "上证指数",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "000688.SH": "科创50",
    "000300.SH": "沪深300",
}


def _coerce_trade_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip().replace("-", "")[:8]
    if len(text) == 8 and text.isdigit():
        return datetime.strptime(text, "%Y%m%d").date()
    return get_today_or_last_trade_date()


def _compact_trade_date(value: Any) -> str:
    return _coerce_trade_date(value).strftime("%Y%m%d")


def _daily_news_important_path(trade_date: Any) -> Path:
    return DAILY_NEWS_IMPORTANT_DIR / f"{_coerce_trade_date(trade_date).isoformat()}.json"


def _read_daily_info_wiki(trade_date: Any) -> Optional[str]:
    """从每日信息汇总 wiki markdown 文件读取当日内容。"""
    td = _coerce_trade_date(trade_date)
    wiki_path = DAILY_INFO_WIKI_DIR / f"{td.isoformat()}.md"
    if not wiki_path.exists():
        logger.debug("每日信息汇总 wiki 不存在: %s", wiki_path)
        return None
    try:
        return wiki_path.read_text(encoding="utf-8")
    except Exception as exc:
        logger.warning("每日信息汇总 wiki 读取失败: %s (%s)", wiki_path, exc)
        return None


_A_SHARE_CODE_RE = re.compile(r"(?<!\d)(?:[036]\d{5})(?:\.(?:SH|SZ|BJ))?(?!\d)", re.IGNORECASE)
_DAILY_INFO_DETAIL_MARKERS = (
    "详细条目",
    "纪要明细",
    "纪要详情",
    "股票列表",
    "相关标的",
    "个股列表",
)


def _is_daily_info_wiki_noise(text: str) -> bool:
    """过滤每日信息汇总里不适合作为重磅新闻的明细/股票池型文本。"""
    clean = str(text or "").strip()
    if not clean:
        return True
    if any(marker in clean for marker in _DAILY_INFO_DETAIL_MARKERS):
        return True
    code_count = len(_A_SHARE_CODE_RE.findall(clean))
    return code_count >= 3 or (code_count >= 2 and len(clean) <= 80)


def _parse_daily_info_wiki(markdown_text: str) -> Optional[Dict[str, Any]]:
    """解析每日信息汇总 wiki markdown 为结构化数据。

    返回与现有 JSON 格式兼容的 dict：
    - formatted_summary: 编译后的文本摘要
    - important_news_summary: 同上（兼容）
    - items: 结构化列表
    """
    if not markdown_text or not markdown_text.strip():
        return None

    import re as _re

    # 跳过 front matter
    body = markdown_text
    if body.startswith("---"):
        end = body.find("---", 3)
        if end != -1:
            body = body[end + 3:]

    lines = body.splitlines()
    items: List[str] = []
    current_section = ""

    for line in lines:
        stripped = line.strip()
        # 跳过空行、标题分隔线、纯引用行
        if not stripped or stripped == "---":
            continue
        # ## 一级主题（如 ## 一、AI硬件 / 算力产业链）
        m_h2 = _re.match(r"^##\s+(.+)", stripped)
        if m_h2:
            current_section = m_h2.group(1).strip()
            continue
        # ### 子主题（如 ### 1.1 PCB & 覆铜板）
        m_h3 = _re.match(r"^###\s+(.+)", stripped)
        if m_h3:
            text = f"【{current_section}】{m_h3.group(1).strip()}" if current_section else m_h3.group(1).strip()
            if not _is_daily_info_wiki_noise(text):
                items.append(text)
            continue
        # **粗体标题行**（非表格内）
        m_bold = _re.match(r"^\*\*(.+?)\*\*[:：]?\s*(.*)", stripped)
        if m_bold and not stripped.startswith("|"):
            bold_title = m_bold.group(1).strip()
            rest = m_bold.group(2).strip()
            if rest:
                text = f"  · {bold_title}: {rest}" if items else f"{bold_title}: {rest}"
            else:
                text = f"  · {bold_title}" if items else bold_title
            if not _is_daily_info_wiki_noise(text):
                items.append(text)
            continue
        # - 列表项含实质内容（排除纯表格线）
        if stripped.startswith("-") and not stripped.startswith("---") and not stripped.startswith("|-"):
            content = stripped.lstrip("- ").strip()
            if content and len(content) > 6 and not _is_daily_info_wiki_noise(content):
                items.append(f"  - {content}")
                continue

    # 控制总长度：截取前 2000 字符以保证嵌入邮件报告合适
    if not items:
        # fallback：直接取 body 前 1500 字符作为 summary
        clean_lines = [line.strip() for line in body.splitlines() if not _is_daily_info_wiki_noise(line)]
        clean = "\n".join(clean_lines).strip()[:1500]
        if not clean:
            return None
        return {
            "formatted_summary": clean,
            "important_news_summary": clean,
            "items": [],
        }

    formatted = "\n".join(items)
    if len(formatted) > 2000:
        formatted = formatted[:2000] + "\n...(截断)"

    return {
        "formatted_summary": formatted,
        "important_news_summary": formatted,
        "items": items,
    }


def load_daily_news_important_summary(trade_date: Any) -> str:
    # 1. 优先读取 daily_news_important 结构化产物
    path = _daily_news_important_path(trade_date)
    json_missing = not path.exists()
    if json_missing:
        logger.debug("daily news 重磅财经 JSON 产物不存在: %s，将尝试 fallback", path)
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("daily news 重磅财经产物读取失败: %s (%s)", path, exc)
        else:
            summary = data.get("formatted_summary") or data.get("important_news_summary")
            if isinstance(summary, str) and summary.strip():
                return summary.strip()

            items_json = data.get("summary_items") or data.get("items") or []
            if isinstance(items_json, list):
                lines = [str(item).strip() for item in items_json if str(item).strip()]
                if lines:
                    return "\n".join(f"{idx}. {line}" for idx, line in enumerate(lines, 1))

    # 2. DB fallback：使用 news_data 中已评分的重磅新闻
    fallback = load_daily_important_news(trade_date, min_score=3.0, limit=8)
    if fallback:
        lines = [str(item.get("title") or "").strip() for item in fallback if str(item.get("title") or "").strip()]
        if lines:
            if json_missing:
                logger.info("结构化 JSON 缺失，已使用 news_data fallback 获取当日重磅财经, trade_date=%s", _compact_trade_date(trade_date))
            else:
                logger.info("news_data 兜底已获取当日重磅财经标题，trade_date=%s", _compact_trade_date(trade_date))
            return "\n".join(f"{idx}. {line}" for idx, line in enumerate(lines, 1))

    # 3. 最后才读每日信息汇总 wiki，且过滤明细/股票代码密集内容
    wiki_md = _read_daily_info_wiki(trade_date)
    if wiki_md:
        result = _parse_daily_info_wiki(wiki_md)
        if result and result.get("formatted_summary"):
            logger.info("已从每日信息汇总 wiki 兜底获取重磅财经摘要，trade_date=%s", _coerce_trade_date(trade_date).isoformat())
            return result["formatted_summary"]

    return NO_IMPORTANT_NEWS_TEXT


def load_daily_important_news(trade_date: Any, *, min_score: float = 3.0, limit: int = 0) -> List[Dict[str, Any]]:
    """Load structured important news rows for downstream fact consumers."""
    if psycopg is None:
        logger.warning("缺少 psycopg，无法读取 news_data 重磅新闻")
        return []

    def _format_dt(value: Any) -> Any:
        return value.isoformat(sep=" ", timespec="seconds") if hasattr(value, "isoformat") else value

    start_dt = datetime.combine(_coerce_trade_date(trade_date), datetime.min.time())
    end_dt = start_dt + timedelta(days=1)
    limit_clause = "LIMIT %s" if limit > 0 else ""
    params = (start_dt, end_dt, min_score, limit) if limit > 0 else (start_dt, end_dt, min_score)
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        id,
                        title,
                        content,
                        source,
                        sentiment,
                        score,
                        created_at,
                        pub_date,
                        COALESCE(source_url, url, '') AS url,
                        stock_codes,
                        stock_names
                    FROM public.news_data
                    WHERE created_at >= %s
                      AND created_at < %s
                      AND score >= %s
                    ORDER BY score DESC, created_at DESC, id DESC
                    {limit_clause}
                    """,
                    params,
                )
                rows = [dict(row) for row in cur.fetchall()]
    except Exception as exc:
        logger.warning("读取 news_data 重磅新闻失败: %s", exc)
        return []

    items: List[Dict[str, Any]] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        content = str(row.get("content") or "").strip()
        created_at = row.get("created_at")
        pub_date = row.get("pub_date")
        items.append(
            {
                "id": row.get("id"),
                "title": title,
                "content": content[:300],
                "source": str(row.get("source") or "未知来源").strip(),
                "sentiment": row.get("sentiment"),
                "score": _safe_float(row.get("score"), 0.0),
                "created_at": _format_dt(created_at),
                "pub_date": _format_dt(pub_date),
                "url": str(row.get("url") or "").strip(),
                "stock_codes": row.get("stock_codes") or [],
                "stock_names": row.get("stock_names") or [],
            }
        )
    return items


def _important_news_topic_key(title: str, *, prefix_len: int = 20) -> str:
    """Use a compact normalized title prefix as a lightweight topic key."""
    text = "".join(str(title or "").strip().split())
    return text[:prefix_len]


def load_daily_important_news_deduped(
    trade_date: Any,
    *,
    min_score: float = 3.0,
    max_per_source: int = 3,
    max_total: int = 25,
) -> List[Dict[str, Any]]:
    """
    从 news_data 取重磅新闻，按来源和标题主题去重。

    策略：
    1. 底层候选集按 score DESC 读取，确保同主题优先保留最高分新闻。
    2. 每个 source 最多保留 max_per_source 条。
    3. 同 source 下标题前 20 字归为同一主题，只保留第一条。
    4. 跨 source 的同标题主题最多保留 2 条，总量不超过 max_total。
    """
    candidates = load_daily_important_news(trade_date, min_score=min_score, limit=0)
    if not candidates or max_per_source <= 0 or max_total <= 0:
        return []

    source_counts: Counter = Counter()
    source_topic_seen: set[Tuple[str, str]] = set()
    topic_counts: Counter = Counter()
    selected: List[Dict[str, Any]] = []

    for item in candidates:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        source = str(item.get("source") or "未知来源").strip() or "未知来源"
        topic_key = _important_news_topic_key(title)
        if not topic_key:
            continue
        if source_counts[source] >= max_per_source:
            continue
        if (source, topic_key) in source_topic_seen:
            continue
        if topic_counts[topic_key] >= 2:
            continue

        selected.append(item)
        source_counts[source] += 1
        source_topic_seen.add((source, topic_key))
        topic_counts[topic_key] += 1
        if len(selected) >= max_total:
            break

    return selected


def _analyze_index_technical(rows: List[Dict[str, Any]], breadth_score: float = 0.0) -> Dict[str, Any]:
    if not rows:
        return {"direction": "震荡", "probability": 55, "tech_summary": "指数技术数据不足"}

    # ── 优先读取 DB 预计算结果 ────────────────────────────────────
    try:
        from skills.SupremeFormless.scoring.market_direction import fetch_market_direction
        latest = rows[-1]
        trade_date = latest.get("trade_date")
        if trade_date:
            md = fetch_market_direction(trade_date)
            if md:
                return {
                    "direction": md["direction"],
                    "probability": int(md["probability"]),
                    "ma5": None,
                    "ma10": None,
                    "ma20": None,
                    "ma60": None,
                    "pct_5d": None,
                    "pct_20d": None,
                    "volume_ratio": None,
                    "technical_score": float(md.get("composite_score") or 0),
                    "tech_summary": (
                        f"{md['direction']}{int(md['probability'])}%："
                        f"综合分{md.get('composite_score')} "
                        f"(趋势{md.get('trend_score')} 动量{md.get('momentum_score')} "
                        f"量能{md.get('volume_score')} 广度{md.get('breadth_score')})"
                    ),
                }
    except Exception:
        pass  # 降级到实时计算

    latest = rows[-1]
    closes = [_safe_float(row.get("close")) for row in rows if row.get("close") is not None]
    amounts = [_safe_float(row.get("amount")) for row in rows if row.get("amount") is not None]
    close = closes[-1] if closes else 0.0

    def ma(n: int) -> Optional[float]:
        return sum(closes[-n:]) / n if len(closes) >= n else None

    def pct(n: int) -> Optional[float]:
        if len(closes) <= n or closes[-n - 1] == 0:
            return None
        return (closes[-1] / closes[-n - 1] - 1.0) * 100

    ma5, ma10, ma20, ma60 = ma(5), ma(10), ma(20), ma(60)
    pct5, pct20 = pct(5), pct(20)
    amount = amounts[-1] if amounts else 0.0
    amount_ma20 = sum(amounts[-20:]) / 20 if len(amounts) >= 20 else None
    volume_ratio = amount / amount_ma20 if amount_ma20 else None

    trend_points = 0.0
    for avg, weight in ((ma5, 0.30), (ma10, 0.25), (ma20, 0.25), (ma60, 0.20)):
        if avg:
            trend_points += (1 if close >= avg else -1) * weight
    momentum_points = ((_safe_float(pct5) / 3.0) * 0.45) + ((_safe_float(pct20) / 8.0) * 0.55)
    momentum_points = max(-1.0, min(1.0, momentum_points))
    volume_points = 0.0
    if volume_ratio is not None:
        latest_pct = _safe_float(latest.get("pct_chg"))
        if volume_ratio >= 1.15:
            volume_points = 0.7 if latest_pct >= 0 else -0.7
        elif volume_ratio <= 0.85:
            volume_points = -0.2 if latest_pct < 0 else 0.1
    composite = (
        trend_points * 40
        + momentum_points * 25
        + volume_points * 15
        + max(-1.0, min(1.0, breadth_score)) * 20
    )
    if composite >= 18:
        direction = "看涨"
    elif composite <= -18:
        direction = "看跌"
    else:
        direction = "震荡"
    probability = int(round(55 + min(20, abs(composite) * 0.45)))
    probability = max(55, min(75, probability))
    tech_summary = (
        f"{direction}{probability}%：MA5/10/20/60="
        f"{_format_score(ma5)}/{_format_score(ma10)}/{_format_score(ma20)}/{_format_score(ma60)}，"
        f"5日{_format_pct(pct5)}、20日{_format_pct(pct20)}，"
        f"量能比{volume_ratio:.2f}" if volume_ratio is not None else
        f"{direction}{probability}%：均线/动量已计算，量能数据不足"
    )
    return {
        "direction": direction,
        "probability": probability,
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "pct_5d": pct5,
        "pct_20d": pct20,
        "volume_ratio": volume_ratio,
        "technical_score": composite,
        "tech_summary": tech_summary,
    }


def fetch_market_performance(trade_date):
    """读取 stock_index_daily 指数表现，并生成技术方向/概率判断。"""
    target = _compact_trade_date(trade_date)
    codes = list(INDEX_CODES.keys())
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH latest_dates AS (
                        SELECT DISTINCT left(replace(trade_date::text, '-', ''), 8) AS d
                        FROM public.stock_index_daily
                        WHERE left(replace(trade_date::text, '-', ''), 8) <= %s
                          AND ts_code = ANY(%s)
                        ORDER BY d DESC
                        LIMIT 61
                    )
                    SELECT ts_code, left(replace(trade_date::text, '-', ''), 8) AS trade_date,
                           close, open, high, low, vol, amount
                    FROM public.stock_index_daily
                    WHERE ts_code = ANY(%s)
                      AND left(replace(trade_date::text, '-', ''), 8) IN (SELECT d FROM latest_dates)
                    ORDER BY ts_code, left(replace(trade_date::text, '-', ''), 8)
                    """,
                    (target, codes, codes),
                )
                rows = [dict(row) for row in cur.fetchall()]
    except Exception as exc:
        logger.warning("获取大盘表现失败: %s", exc)
        return {"indices": {}, "turnover": None}

    by_code: Dict[str, List[Dict[str, Any]]] = {code: [] for code in codes}
    for row in rows:
        by_code.setdefault(str(row.get("ts_code")), []).append(row)

    latest_pct_map: Dict[str, float] = {}
    current_amount = 0.0
    previous_amount = 0.0
    for code, code_rows in by_code.items():
        if not code_rows:
            continue
        latest = code_rows[-1]
        prev = code_rows[-2] if len(code_rows) >= 2 else None
        close = _safe_float(latest.get("close"))
        pct_chg = None
        if prev and _safe_float(prev.get("close")):
            pct_chg = (close / _safe_float(prev.get("close")) - 1.0) * 100
        latest["pct_chg"] = pct_chg
        latest_pct_map[code] = _safe_float(pct_chg)
        current_amount += _safe_float(latest.get("amount"))
        if prev:
            previous_amount += _safe_float(prev.get("amount"))

    up_count = sum(1 for value in latest_pct_map.values() if value > 0)
    down_count = sum(1 for value in latest_pct_map.values() if value < 0)
    breadth_score = (up_count - down_count) / max(1, len(latest_pct_map))

    indices: Dict[str, Dict[str, Any]] = {}
    direction_scores = []
    for code, code_rows in by_code.items():
        if not code_rows:
            continue
        latest = code_rows[-1]
        tech = _analyze_index_technical(code_rows[-60:], breadth_score=breadth_score)
        direction_scores.append(_safe_float(tech.get("technical_score")))
        indices[code] = {
            "name": INDEX_CODES.get(code, code),
            "close": latest.get("close"),
            "open": latest.get("open"),
            "high": latest.get("high"),
            "low": latest.get("low"),
            "vol": latest.get("vol"),
            "amount": latest.get("amount"),
            "pct_chg": latest.get("pct_chg"),
            **tech,
        }

    avg_score = sum(direction_scores) / len(direction_scores) if direction_scores else 0.0
    market_direction = "看涨" if avg_score >= 18 else "看跌" if avg_score <= -18 else "震荡"
    market_probability = int(max(55, min(75, round(55 + min(20, abs(avg_score) * 0.45)))))
    turnover_change_pct = None
    turnover_direction = ""
    if previous_amount:
        turnover_change_pct = round((current_amount / previous_amount - 1.0) * 100, 1)
        turnover_direction = "放量" if turnover_change_pct > 0 else "缩量" if turnover_change_pct < 0 else "持平"
    return {
        "indices": indices,
        "turnover": current_amount or None,
        "turnover_direction": turnover_direction,
        "turnover_change_pct": turnover_change_pct,
        "market_direction": market_direction,
        "market_probability": market_probability,
        "market_breadth_score": breadth_score,
    }

# Placeholder for fetch_market_breadth
def fetch_market_breadth(trade_date):
    return None

# Placeholder for fetch_chips_levels
def fetch_chips_levels(trade_date):
    return {}

# Placeholder for fetch_strong_sector_boards
def fetch_strong_sector_boards(trade_date):
    return []

# Placeholder for summarize_board_catalysts_with_llm
def summarize_board_catalysts_with_llm(boards, news):
    return {}

# Placeholder for fetch_sector_themes
def fetch_sector_themes(trade_date):
    return {}

# Placeholder for fetch_sector_tech_data
def fetch_sector_tech_data(trade_date):
    return []

def fetch_index_data(trade_date):
    return fetch_market_performance(trade_date).get("indices", {})

# Placeholder for fetch_ma_data
def fetch_ma_data(trade_date):
    return {}

def build_index_tech_detail(name, code, trade_date):
    data = fetch_index_data(trade_date).get(code) or {}
    if not data:
        return f"### {name} ({code})\n技术分析数据暂缺"
    return (
        f"### {name} ({code})\n"
        f"- 收盘：{_safe_float(data.get('close')):.2f}，涨跌幅：{_format_pct(data.get('pct_chg'))}\n"
        f"- 技术方向：{data.get('direction', '震荡')}，概率：{int(data.get('probability') or 55)}%\n"
        f"- {data.get('tech_summary', '技术分析数据暂缺')}"
    )

# Placeholder for _query_one
def _query_one(sql, params):
    return None

try:
    from skills.SupremeFormless.scripts.scoring import three_dimension_report as fdr
except ImportError as exc:
    logger.debug("三维报告模块导入失败，部分报告功能不可用: %s", exc)

    class _ThreeDimensionReportFallback:
        DRY_RUN = False

        @staticmethod
        def _sentiment_state(score: Any) -> str:
            score_f = _safe_float(score, 50)
            if score_f >= 65:
                return "偏热"
            if score_f <= 40:
                return "偏冷"
            return "中性"

        @staticmethod
        def _trend_label(score: Any) -> str:
            score_f = _safe_float(score, 50)
            if score_f >= 70:
                return "强势"
            if score_f <= 45:
                return "偏弱"
            return "中性"

        @staticmethod
        def _sanitize_table_text(text: Any) -> str:
            return str(text or "").replace("\n", " ").replace("|", "｜").strip()

        @staticmethod
        def _format_dt(value: Any) -> str:
            return str(value or "暂无")

        @staticmethod
        def _pool_is_latest(_value: Any) -> bool:
            return False

        @staticmethod
        def _missing(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("three_dimension_report 模块不可用")

        _action_for_scores = _missing
        _format_score = _missing
        _format_pnl_factor_display = _missing
        _format_quantity = _missing
        _get_pool_status = _missing
        _fetch_pool_scores = _missing
        _fetch_recommend_pool_latest_date = _missing
        _fetch_trends_for_rows = _missing
        _fetch_pool_reasons = _missing
        _fetch_pool_changes = _missing
        _fetch_market_sentiment = _missing
        _fetch_position_holdings = _missing
        _fetch_holding_score_map = _missing

    fdr = _ThreeDimensionReportFallback()

# Ensure DRY_RUN is off — we always use real data in the fused report
# (--dry-run of the fused script only skips push/archive, not data fetching)
fdr.DRY_RUN = False

# Import pool constants
try:
    from skills.SupremeFormless.scoring.data_health import check_key_index_health, format_data_health_warning
except ImportError as exc:
    logger.debug("数据健康模块导入失败，数据健康提示不可用: %s", exc)

    def check_key_index_health(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
        return {}

    def format_data_health_warning(_data_health: Dict[str, Any]) -> str:
        return "数据健康模块不可用"

from skills.SupremeFormless.scoring.pool.constants import POOL_RECOMMENDED, to_db
try:
    from skills.SupremeFormless.scoring.report_scores import ScoreDataError
except ImportError as exc:
    logger.debug("评分模块导入失败，评分异常类型降级: %s", exc)

    class ScoreDataError(RuntimeError):
        pass

try:
    from skills.SupremeFormless.analysis.agent_forum import format_agent_forum_report, run_agent_forum
except Exception as exc:
    logger.warning("投研论坛模块导入失败，晚报将使用旧模板逻辑: %s", exc)
    format_agent_forum_report = None
    run_agent_forum = None

def _fetch_pattern_stocks(trade_date: date) -> List[Dict[str, Any]]:
    """获取当日形态股票池数据，包含行业/概念标签。"""
    if psycopg is None:
        logger.warning("缺少 psycopg，无法获取形态股票池")
        return []
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row) as conn:
            cur = conn.execute(
                """
                SELECT ts_code, name, symbol, reason, pattern_flags
                FROM pattern_stock_pool_current
                WHERE active = TRUE AND trade_date = %s::date
                ORDER BY rank
                """,
                (trade_date.isoformat(),),
            )
            rows = cur.fetchall()
        stocks: List[Dict[str, Any]] = []
        for r in rows:
            flags = _pattern_flags_dict(r.get("pattern_flags"))
            stocks.append({
                "ts_code": r["ts_code"],
                "name": r["name"] or r["ts_code"],
                "symbol": r["symbol"] or r["ts_code"][:6],
                "reason": r["reason"] or "",
                "industry": flags.get("industry") or "",
                "concepts": _normalize_pattern_concepts(flags.get("concepts")),
            })
        return stocks
    except Exception as exc:
        logger.warning("获取形态股票池失败: %s", exc)
        return []


def _fetch_sector_recommendation_daily(trade_date: date) -> dict:
    """从 sector_recommendation_daily 表读取板块推荐/规避结果。"""
    if psycopg is None:
        logger.warning("缺少 psycopg，无法获取板块题材推荐/规避数据")
        return {}
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=psycopg.rows.dict_row) as conn:
            cur = conn.execute(
                """
                SELECT category, rank, sector_code, sector_name, total_score,
                       technical_score, moneyflow_score, topic_score, flags, detail
                FROM public.sector_recommendation_daily
                WHERE trade_date = %s
                  AND category IN ('recommend', 'avoid')
                ORDER BY category, rank
                """,
                (trade_date,),
            )
            rows = cur.fetchall()
    except Exception as exc:
        logger.warning("获取板块题材推荐/规避数据失败: %s", exc)
        return {}

    result: Dict[str, List[Dict[str, Any]]] = {"recommend": [], "avoid": []}
    for row in rows:
        category = str(row.get("category") or "")
        if category not in result:
            continue
        flags = row.get("flags") or []
        if isinstance(flags, str):
            flags = [flags]
        detail = row.get("detail") or {}
        if isinstance(detail, str):
            try:
                detail = json.loads(detail)
            except json.JSONDecodeError:
                detail = {}
        result[category].append({
            "rank": int(row.get("rank") or 0),
            "sector_code": row.get("sector_code") or "",
            "sector_name": row.get("sector_name") or "",
            "total_score": _safe_float(row.get("total_score")),
            "technical_score": _safe_float(row.get("technical_score")),
            "moneyflow_score": _safe_float(row.get("moneyflow_score")),
            "topic_score": _safe_float(row.get("topic_score")),
            "flags": list(flags),
            "detail": detail if isinstance(detail, dict) else {},
        })

    return {key: value for key, value in result.items() if value}


def _pattern_flags_dict(raw: Any) -> Dict[str, Any]:
    """Return pattern_flags JSONB as a plain dict."""
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            loaded = json.loads(raw)
            return loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _normalize_pattern_concepts(raw: Any) -> List[str]:
    """Normalize concept tags from JSONB/list/string into a clean list."""
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                loaded = json.loads(text)
                return _normalize_pattern_concepts(loaded)
            except json.JSONDecodeError:
                pass
        for sep in ("，", "、", ";", "；", "/", "|"):
            text = text.replace(sep, ",")
        return [item.strip() for item in text.split(",") if item.strip()]
    if isinstance(raw, (list, tuple, set)):
        concepts: List[str] = []
        for item in raw:
            text = str(item or "").strip()
            if text:
                concepts.append(text)
        return concepts
    return []


# ─── Re-export commonly-used helpers ─────────────────────────────
_safe_float = _safe_float
_format_pct = _format_pct
_format_turnover_wanyi = _format_turnover_wanyi
_format_stock_list = _format_stock_list
_sentiment_state = fdr._sentiment_state
_trend_label = fdr._trend_label
_action_for_scores = fdr._action_for_scores
_format_score = fdr._format_score
_format_pnl_factor_display = fdr._format_pnl_factor_display
_sanitize_table_text = fdr._sanitize_table_text
_format_quantity = fdr._format_quantity
_get_pool_status = fdr._get_pool_status
_format_dt = fdr._format_dt

# ─── Constants ───────────────────────────────────────────────────
REPORT_DIR = SF_ROOT / "public" / "evening_report"
OPENCLAW_SUMMARY_MAX_CHARS = 28000  # Keep cron summaries compact enough for channel delivery.


def _is_bj_stock(ts_code: Any) -> bool:
    """Return True for Beijing Stock Exchange symbols."""
    return str(ts_code or "").upper().endswith(".BJ")


def _fallback_bj_trend_from_pool_row(row: tuple) -> Optional[float]:
    """Build a low-confidence trend fallback from persisted 3D scores.

    BSE stocks can be absent from public.stock_pattern_score_daily when the
    upstream pattern selector has no coverage for that symbol. Use available
    technical/fundamental scores, then shrink toward neutral to avoid treating
    the fallback as a full pattern score.
    """
    tech_score = _safe_float(row[2], None) if len(row) > 2 else None
    fund_score = _safe_float(row[3], None) if len(row) > 3 else None
    total_score = _safe_float(row[6], None) if len(row) > 6 else None

    if tech_score is not None and fund_score is not None:
        base_score = tech_score * 0.7 + fund_score * 0.3
    elif tech_score is not None:
        base_score = tech_score
    elif fund_score is not None:
        base_score = fund_score
    elif total_score is not None:
        base_score = total_score
    else:
        return None
    return max(0.0, min(100.0, 50.0 + (base_score - 50.0) * 0.7))


def _fetch_trends_for_rows(
    rows: List[tuple],
    trade_date: Any = None,
) -> Dict[str, float]:
    """Fetch trend scores for pool rows with BSE fallback support."""
    if not rows:
        return {}

    try:
        trends = dict(fdr._fetch_trends_for_rows(rows, trade_date=trade_date))
    except Exception as exc:
        logger.warning("获取趋势评分失败，将按股票逐项降级处理: %s", exc)
        trends = {}

    row_by_code = {str(row[0]): row for row in rows if row and row[0]}
    missing_codes = [code for code in row_by_code if code not in trends]
    for ts_code in missing_codes:
        row = row_by_code[ts_code]
        if not _is_bj_stock(ts_code):
            logger.warning("趋势评分缺失，推荐池展示将跳过: %s", ts_code)
            continue

        fallback = _fallback_bj_trend_from_pool_row(row)
        if fallback is None:
            logger.warning("北交所趋势评分缺失且无可用三维评分 fallback，推荐池展示将跳过: %s", ts_code)
            continue

        trends[ts_code] = fallback
        logger.warning(
            "北交所趋势评分缺失，使用技术/基本面低权重 fallback: %s trend=%.1f",
            ts_code,
            fallback,
        )
    return trends


def _has_fresh_sentiment_batch(source: str) -> bool:
    """Return True when today's source data is fresh or a batch is still running."""
    source = source.strip().lower()
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT batch_id, status, expected_count, success_count,
                           CASE
                               WHEN expected_count > 0
                               THEN success_count::numeric / expected_count
                               ELSE 0
                           END AS coverage
                    FROM sf.sentiment_crawl_batch
                    WHERE source = %s
                      AND started_at >= CURRENT_DATE
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                    (source,),
                )
                row = cur.fetchone()
                if row is None:
                    return False
                batch_id, status, expected_count, success_count, coverage = row
                if status == "running":
                    logger.info("当日 %s 情绪 batch 仍在运行，跳过 fallback: batch_id=%s", source, batch_id)
                    return True
                is_complete = status in {"completed", "partial"} and float(coverage or 0) >= 0.8
                if not is_complete:
                    logger.warning(
                        "当日 %s 情绪 batch 不完整: batch_id=%s status=%s coverage=%.1f%% success=%s expected=%s",
                        source,
                        batch_id,
                        status,
                        float(coverage or 0) * 100,
                        success_count,
                        expected_count,
                    )
                return is_complete
    except Exception as exc:
        logger.warning("检查 %s 情绪新鲜度失败，将启用 fallback 预爬取: %s", source, exc)
        return False


def _xueqiu_daily_stock_coverage() -> float:
    """Return today's overall xueqiu coverage across all target portfolio stocks.

    Instead of looking at the latest batch's own expected_count (which shrinks
    on each fallback run), count how many distinct portfolio stocks already
    have at least one row in sf.stock_social_sentiment for today.
    """
    try:
        from skills.SupremeFormless.core.settings import get_db_url
        from skills.SupremeFormless.sentiment.portfolio_stocks import load_portfolio_stocks

        target = load_portfolio_stocks()
        if not target:
            return 0.0
        total = len(target)
        ts_codes = [s.ts_code for s in target]

        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(DISTINCT ts_code)
                    FROM sf.stock_social_sentiment
                    WHERE source = 'xueqiu'
                      AND trade_date >= CURRENT_DATE
                      AND ts_code = ANY(%s)
                    """,
                    (ts_codes,),
                )
                row = cur.fetchone()
                if row and row[0]:
                    cov = row[0] / total
                    logger.info("雪球当日整体覆盖率: %d/%d = %.0f%%", row[0], total, cov * 100)
                    return cov
    except Exception as exc:
        logger.warning("查询雪球当日整体覆盖率失败: %s", exc)
    return 0.0


def _has_fresh_xueqiu_sentiment() -> bool:
    """Return True when today's xueqiu data is fresh.

    Priority: overall daily coverage across portfolio >= 80%  →  fresh.
    Fallback: latest batch still running  →  treat as fresh (don't duplicate).
    """
    try:
        from skills.SupremeFormless.core.settings import get_db_url

        # 1) Check overall daily coverage first
        daily_cov = _xueqiu_daily_stock_coverage()
        if daily_cov >= 0.8:
            logger.info("雪球当日整体覆盖率 %.0f%% >= 80%%，判定为新鲜", daily_cov * 100)
            return True

        # 2) Fall back to latest-batch running check (avoid duplicate fallback)
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT batch_id, status
                    FROM sf.sentiment_crawl_batch
                    WHERE source = 'xueqiu'
                      AND started_at >= CURRENT_DATE
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                )
                row = cur.fetchone()
                if row and row[1] == "running":
                    logger.info("雪球当日 batch 仍在运行，跳过 fallback: batch_id=%s", row[0])
                    return True

        logger.warning(
            "雪球当日整体覆盖率 %.0f%% < 80%%，最新 batch 未运行，将触发 fallback",
            daily_cov * 100,
        )
        return False
    except Exception as exc:
        logger.warning("检查雪球情绪新鲜度失败，将启用 fallback 预爬取: %s", exc)
        return False


def _has_fresh_jiuyan_sentiment() -> bool:
    """Return True when today's jiuyan data is fresh or a batch is still running."""
    return _has_fresh_sentiment_batch("jiuyan")


def _run_xueqiu_sentiment_fallback(_venv_py: str) -> bool:
    """Run xueqiu crawler fallback via the on-demand Chrome/CDP wrapper."""
    script_path = str(SF_ROOT / "scripts" / "crawling" / "run_xueqiu.sh")
    env = os.environ.copy()
    env.setdefault("XUEQIU_RANDOM_SLEEP_MAX_SECONDS", "0")
    env.setdefault("XUEQIU_PRE_RUN_COOLDOWN_SECONDS", "0")
    try:
        timeout_seconds = float(env.get("XUEQIU_FALLBACK_TIMEOUT", "360"))
    except ValueError:
        logger.warning("XUEQIU_FALLBACK_TIMEOUT 无效，使用默认 360 秒")
        timeout_seconds = 360.0
    try:
        result = subprocess.run(
            ["bash", script_path],
            check=False,
            timeout=timeout_seconds,
            capture_output=True,
            text=True,
            env=env,
        )
        if result.returncode != 0:
            logger.warning("雪球情绪 fallback 预爬取失败: rc=%s stderr=%s", result.returncode, result.stderr.strip()[:500])
            return False
        logger.info("雪球情绪 fallback 预爬取完成")
        # Re-check overall coverage after fallback
        cov = _xueqiu_daily_stock_coverage()
        if cov < 0.8:
            logger.warning("雪球 fallback 后整体覆盖率仍偏低: %.0f%%", cov * 100)
        return True
    except subprocess.TimeoutExpired:
        logger.warning("雪球情绪 fallback 预爬取超时: timeout=%.1fs", timeout_seconds)
        return False



# ═══════════════════════════════════════════════════════════════════
# Section Builders
# ═══════════════════════════════════════════════════════════════════

def _normalize_news_summary(summary: Any, news_items: Optional[List[Dict[str, Any]]] = None) -> str:
    """Return a compact semicolon-separated paragraph for important news."""
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    items: List[str] = []
    if isinstance(summary, list):
        items = [str(x).strip(" -•0123456789.、") for x in summary if str(x).strip()]
    if not items and news_items:
        items = [str(n.get("title") or "").strip() for n in news_items[:15] if n.get("title")]
    cleaned = []
    for item in items:
        item = _sanitize_table_text(item).strip()
        if item:
            cleaned.append(item[:45])
    return "；".join(cleaned[:15]) or NO_IMPORTANT_NEWS_TEXT


def _market_line(market_performance: Dict[str, Any], market_breadth: Optional[Dict[str, Any]] = None) -> str:
    indices = market_performance.get("indices") or {}

    def _idx_pct(code: str) -> str:
        item = indices.get(code) or {}
        return _format_pct(item.get("pct_chg")) if item else "暂无数据"

    line = (
        f"截止收盘，沪指{_idx_pct('000001.SH')}，深证成指{_idx_pct('399001.SZ')}，"
        f"创业板指{_idx_pct('399006.SZ')}，科创50{_idx_pct('000688.SH')}。"
    )
    turnover = market_performance.get("turnover")
    if turnover not in (None, ""):
        direction = market_performance.get("turnover_direction") or ""
        change_pct = market_performance.get("turnover_change_pct")
        change_text = f"，较昨日{direction}{change_pct}%" if change_pct is not None else (f"，较昨日{direction}" if direction else "")
        line += f"沪深京三市成交额约{_format_turnover_wanyi(turnover)}{change_text}。"
    else:
        line += "沪深京三市成交额暂无数据。"
    direction = market_performance.get("market_direction")
    probability = market_performance.get("market_probability")
    if direction and probability:
        line += f"技术综合判断：{direction}，概率约{int(probability)}%。"
    if market_breadth:
        up = int(market_breadth.get("up", 0) or 0)
        down = int(market_breadth.get("down", 0) or 0)
        flat = int(market_breadth.get("flat", 0) or 0)
        total = int(market_breadth.get("total", 0) or 0)
        if total > 0:
            bias = "整体偏多" if up > down * 1.2 else ("整体偏空" if down > up * 1.2 else "多空均衡")
            line += f"涨跌家数：上涨{up}/下跌{down}/平盘{flat}，{bias}。"
    return line


def _board_metric_text(board: Dict[str, Any]) -> str:
    stocks = board.get("stocks") or []
    limit_up = sum(1 for s in stocks if s.get("is_limit_up"))
    avg_pct = sum(_safe_float(s.get("pct_chg")) for s in stocks) / len(stocks) if stocks else 0.0
    amount_sum = sum(_safe_float(s.get("amount")) for s in stocks)
    metrics = [f"板块样本均涨幅{avg_pct:+.2f}%", f"涨停{limit_up}家"]
    if amount_sum > 0:
        metrics.append(f"样本成交额{_format_turnover_wanyi(amount_sum)}")
    return "、".join(metrics)


def _numbered_catalyst_text(catalyst: str, board: Dict[str, Any]) -> str:
    catalyst = str(catalyst or "").strip() or "以涨停/高涨幅聚集驱动，暂无明确新闻催化"
    metric = _board_metric_text(board)
    parts = [p.strip() for p in catalyst.replace("；", ";").split(";") if p.strip()]
    if not parts:
        parts = [catalyst]
    if not any(any(ch.isdigit() for ch in p) for p in parts):
        parts.insert(0, metric)
    nums = "①②③④⑤"
    return "；".join(f"{nums[i]}{part}" for i, part in enumerate(parts[:3]))


def _build_pattern_sector_section(pattern_stocks: List[Dict[str, Any]]) -> str:
    """根据形态选股结果构建板块/题材分布子节。"""
    if not pattern_stocks:
        return ""

    industry_groups: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "stocks": []})
    concept_counts: Counter = Counter()

    for stock in pattern_stocks:
        industry = str(stock.get("industry") or "").strip()
        if industry:
            industry_groups[industry]["count"] += 1
            name = str(stock.get("name") or stock.get("ts_code") or "").strip()
            if name:
                industry_groups[industry]["stocks"].append(_sanitize_table_text(name))

        concepts = _normalize_pattern_concepts(stock.get("concepts"))
        for concept in dict.fromkeys(concepts):
            concept_counts[concept] += 1

    if not industry_groups:
        return ""

    lines = ["### 形态选股板块/题材分布", ""]
    lines.append("行业分布：")
    lines.append("| 行业 | 入选数 | 代表股票 |")
    lines.append("|------|--------|----------|")
    for industry, item in sorted(industry_groups.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        representatives = item["stocks"][:3]
        if len(item["stocks"]) > 3:
            representatives.append("...")
        lines.append(
            f"| {_sanitize_table_text(industry)} | {item['count']} | {'、'.join(representatives)} |"
        )

    if concept_counts:
        lines.append("")
        lines.append("热门题材：")
        for concept, count in sorted(concept_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]:
            lines.append(f"- {_sanitize_table_text(concept)}: {count}只")

    return "\n".join(lines).rstrip()


def _build_part1_market_overview(
    news_items: List[Dict[str, Any]],
    market: Dict[str, Any],
    important_news_summary: Any = None,
    market_breadth: Optional[Dict[str, Any]] = None,
    pattern_stocks: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """第一部分：市场全景（重磅财经+大盘表现）"""
    lines = ["## 第一部分：市场全景", ""]
    lines.append("### 一、重磅财经信息")
    lines.append(_normalize_news_summary(important_news_summary, news_items))
    if news_items and len(news_items) > 8:
        lines.append("")
        lines.append("**详细条目：**")
        for i, item in enumerate(news_items[8:15], 9):
            title = str(item.get("title") or "").strip()
            content = str(item.get("content") or item.get("brief") or "").strip()[:80]
            if title:
                lines.append(f"{i}. **{title}**" + (f" — {content}" if content else ""))
    lines.append("")

    lines.append("### 二、大盘表现")
    lines.append(_market_line(market, market_breadth))
    lines.append("")

    # 形态股票池（每日盈亏评分 TOP 10）
    lines.append("### 形态股票池")
    if pattern_stocks:
        avg_count = len(pattern_stocks)
        lines.append(f"> 📊 当日形态选股 {avg_count} 只（盈亏评分 TOP 10），全市场扫描后精选。")
        lines.append("")
        lines.append("| 股票 | 形态特征 |")
        lines.append("|------|----------|")
        for s_item in pattern_stocks:
            name_display = f"{_sanitize_table_text(str(s_item['name']))}({s_item.get('symbol', s_item['ts_code'][:6])})"
            reason = _sanitize_table_text(str(s_item.get('reason', '')))
            lines.append(f"| {name_display} | {reason} |")
        lines.append("")
        sector_section = _build_pattern_sector_section(pattern_stocks)
        if sector_section:
            lines.append(sector_section)
            lines.append("")
    else:
        lines.append("- 当日暂无形态选股数据。")
        lines.append("")
    return "\n".join(lines).rstrip()


def _append_recommend_pool_table(
    lines: List[str],
    pool_rows: List[tuple],
    pool_trends: Dict[str, float],
    pool_reasons: Dict[str, str],
    pool_changes: Dict[str, Any],
    pool_updated_at: Any,
) -> None:
    if pool_updated_at is None:
        lines.append("> ⚠️ 推荐池数据时间：暂无，无法确认是否为最新调池结果。")
    elif fdr._pool_is_latest(pool_updated_at):
        lines.append(f"> ✅ 推荐池数据时间：{_format_dt(pool_updated_at)}（20:30 调池结果）")
    else:
        lines.append(f"> ⚠️ 当前推荐池为 {_format_dt(pool_updated_at)} 数据，非最新。")
    if not pool_rows:
        lines.append("\n_暂无推荐数据_\n")
        return

    changes = pool_changes.get("changes", {}) if isinstance(pool_changes, dict) else {}
    displayable_top = [row for row in pool_rows if row[0] in pool_trends][:3]
    top_names = "、".join(f"**{row[1] or row[0]}**({row[0]})" for row in displayable_top)
    if top_names:
        lines.append(f"> 🎯 本期推荐 {len(pool_rows)} 只，重点标的：{top_names}")
    else:
        lines.append(f"> 🎯 本期推荐 {len(pool_rows)} 只，暂无可展示趋势分的重点标的")
    lines.append("")
    lines.append("| 股票 | 三维总分 | 趋势分 | 盈亏分 |")
    lines.append("|------|----------|--------|--------|")
    for row in pool_rows[:20]:
        ts_code = row[0]
        name = row[1] or row[0]
        total = _safe_float(row[6])
        if ts_code not in pool_trends:
            logger.warning("推荐池股票缺少趋势评分，跳过展示: %s %s", ts_code, name)
            continue
        trend_score = pool_trends[ts_code]
        pnl_score = _safe_float(row[8]) if len(row) > 8 and row[8] is not None else None
        if pnl_score is None:
            raise ScoreDataError(f"缺少PnL评分，停止生成融合报告: {ts_code}")
        pnl_display = f"{pnl_score:.1f}"
        lines.append(
            f"| {_sanitize_table_text(str(name))}({ts_code}) | {total:.1f} | "
            f"{_trend_label(trend_score)} {trend_score:.1f} | {pnl_display} |"
        )
    if len(pool_rows) > 20:
        lines.append(f"\n_其余 {len(pool_rows) - 20} 只推荐池标的详见数据库/完整评分表。_")
    lines.append("")


def _holding_operation_advice(
    total: Any,
    trend: Any,
    pnl: Any,
    in_pool: bool,
    shares: Any,
    max_shares: int = 2000,
) -> str:
    """持仓操作建议：持有/关注/减仓/加仓。"""
    total_f = _safe_float(total, 0.0)
    trend_f = _safe_float(trend, 50.0)
    shares_f = _safe_float(shares, 0.0)
    if (not in_pool) and total_f < 50:
        return "🔴 减仓"
    if in_pool and total_f >= 70 and trend_f >= 65 and shares_f < max_shares:
        return "🟢 加仓"
    if total_f < 55:
        return "🟡 关注"
    return "⚪ 持有"


def _build_part2_pools(
    pool_rows: List[tuple],
    holdings: List[Dict[str, Any]],
    holding_scores: Dict[str, Dict[str, Any]],
    pool_trends: Optional[Dict[str, float]] = None,
    pool_reasons: Optional[Dict[str, str]] = None,
    pool_changes: Optional[Dict[str, Any]] = None,
    pool_updated_at: Any = None,
) -> str:
    """第二部分：推荐池+持仓池+形态股票池（含操作建议）"""
    pool_trends = pool_trends or {}
    pool_reasons = pool_reasons or {}
    pool_changes = pool_changes or {}
    recommend_map = {row[0]: row for row in pool_rows}
    covered = sum(1 for h in holdings if str(h.get("ts_code") or "") in recommend_map)

    lines = [f"## 第二部分：推荐股票池 + 持仓股票池（持仓覆盖推荐池 {covered}/{len(holdings)} 只）", ""]
    lines.append("### 推荐股票池")
    _append_recommend_pool_table(lines, pool_rows, pool_trends, pool_reasons, pool_changes, pool_updated_at)

    lines.append("### 持仓股票池")
    if not holdings:
        lines.append("- 持仓数据：暂无")
        return "\n".join(lines).rstrip()

    lines.append("| 股票 | 三维总分 | 趋势分 | 盈亏分 | 操作建议 |")
    lines.append("|------|----------|--------|--------|----------|")
    for holding in holdings:
        ts_code = str(holding.get("ts_code") or "")
        if not ts_code:
            continue
        row = recommend_map.get(ts_code)
        score = holding_scores.get(ts_code, {})
        name = holding.get("name") or (row[1] if row else None) or ts_code
        if row:
            total = _safe_float(row[6])
            if ts_code not in pool_trends:
                if score.get("trend_score") is None:
                    logger.warning("持仓推荐池股票缺少趋势评分，跳过展示: %s %s", ts_code, name)
                    continue
                logger.warning("持仓推荐池股票缺少推荐池趋势评分，使用持仓评分: %s %s", ts_code, name)
                trend_score = score["trend_score"]
            else:
                trend_score = pool_trends[ts_code]
            pnl_score = _safe_float(row[8]) if len(row) > 8 and row[8] is not None else score.get("pnl_score")
            if pnl_score is None:
                raise ScoreDataError(f"缺少PnL评分，停止生成融合报告: {ts_code}")
            in_pool = True
        else:
            if ts_code not in holding_scores:
                raise ScoreDataError(f"缺少持仓评分，停止生成融合报告: {ts_code}")
            total = score["total_score"]
            trend_score = score["trend_score"]
            pnl_score = score["pnl_score"]
            in_pool = False
        advice = _holding_operation_advice(total, trend_score, pnl_score, in_pool, holding.get("shares"))
        lines.append(
            f"| {_sanitize_table_text(str(name))}({ts_code}) | {_format_score(total)} | "
            f"{_format_score(trend_score)} | {_format_score(pnl_score)} | {advice} |"
        )
    return "\n".join(lines).rstrip()


def _build_xueqiu_sentiment_section(holdings: List[Dict[str, Any]]) -> str:
    """持仓个股融合情绪（雪球 × 韭研，独立章节）。

    从 sf.stock_social_sentiment 读取当日 xueqiu/jiuyan 数据，
    按持仓个股展示融合情绪分、多空比、关键词和采样观点。
    """
    if not get_fused_portfolio_sentiments:
        return ""

    fused_sentiments = get_fused_portfolio_sentiments()
    if not fused_sentiments:
        return ""

    lines = ["## 雪球×韭研持仓个股情绪", ""]
    lines.append("| 股票 | 融合分 | 评级 | 来源 | 多/空/中 | 关键词 |")
    lines.append("|------|--------|------|------|----------|--------|")

    label_map = {
        "strongly_bullish": "🟢 强烈看多", "bullish": "🟢 偏多",
        "neutral": "🟡 中性", "bearish": "🔴 偏空", "strongly_bearish": "🔴 强烈看空",
    }

    for ts_code, item in fused_sentiments.items():
        name = item.get("name", ts_code)
        score = _safe_float(item.get("sentiment_score"))
        label = label_map.get(item.get("sentiment_label"), "⚪ —")
        topics = (item.get("topics") or [])[:4]
        sources = "+".join(item.get("sources") or []) or "—"
        lines.append(
            f"| {name}({ts_code}) | {score:+.0f} | {label} | {sources} | "
            f"{item.get('bullish',0)}/{item.get('bearish',0)}/{item.get('neutral',0)} | "
            f"{' '.join(topics) if topics else '—'} |"
        )

    # 采样观点
    for ts_code, item in fused_sentiments.items():
        comments = item.get("sample_comments") or []
        if comments:
            name = item.get("name", ts_code)
            lines.append(f"\n**{name}** 代表性观点：")
            for c in comments[:4]:
                lines.append(f"- {c[:200]}")

    return "\n".join(lines).rstrip()


def _extract_json_object(raw: str) -> Dict[str, Any]:
    """Extract first complete json object from raw model output."""
    candidates = []
    content = str(raw or "").strip()
    if not content:
        return {}
    candidates.append(content)
    fenced = re.findall(r"```(?:json)?\\s*(.*?)```", content, flags=re.I | re.S)
    candidates.extend(part.strip() for part in fenced if part.strip())
    match = re.search(r"\{.*\}", content, flags=re.S)
    if match:
        candidates.append(match.group(0).strip())

    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except Exception:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _format_part3_agent_forum(agent_forum: Dict[str, Any]) -> str:
    """Render forum output as a brief investment-advice check, not raw diagnostics."""
    lines = ["**轻量投研论坛校验**：", "", "**核心观点**"]

    risks = [item for item in (agent_forum.get("risks") or []) if isinstance(item, dict)]
    data_risk = next(
        (
            str(item.get("risk") or "").strip()
            for item in risks
            if "关键指数行情缺失" in str(item.get("risk") or "")
        ),
        "",
    )
    if data_risk:
        data_risk = data_risk.replace("数据质量风险：", "").replace("降权数据风险：", "")
        lines.append(f"- 数据校验：{data_risk}；上方建议已按观察/等待触发处理。")
    else:
        claims = [item for item in (agent_forum.get("claims") or []) if isinstance(item, dict)]
        claim = str((claims[0] if claims else {}).get("claim") or "").strip()
        lines.append(f"- {claim or '论坛结论仅作为上方仓位、持仓和候选池建议的交叉校验。'}")

    actions = [item for item in (agent_forum.get("final_actions") or []) if isinstance(item, dict)]
    if actions:
        priority_map = {"high": "高优先级", "medium": "中优先级", "low": "低优先级"}
        lines.extend(["", "**行动草案**"])
        for item in actions[:2]:
            priority = priority_map.get(str(item.get("priority") or "medium").lower(), "中优先级")
            action = str(item.get("action") or "").strip()
            condition = str(item.get("condition") or "").strip()
            if not action:
                continue
            condition_text = f"；触发条件：{condition}" if condition else ""
            lines.append(f"- {priority} {action}{condition_text}")

    return "\n".join(lines).rstrip()


def _build_part3_investment_advice(
    pool_rows: List[tuple],
    holdings: List[Dict[str, Any]],
    holding_scores: Dict[str, Dict[str, Any]],
    sentiment: Optional[Dict[str, Any]],
    market: Dict[str, Any],
    agent_forum: Optional[Dict[str, Any]] = None,
    sector_recommendation: Optional[Dict[str, Any]] = None,
    strong_boards: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """投资建议（新增）：基于评分、情绪、持仓给出可操作的买卖建议。"""
    def _part3_fallback() -> str:
        lines = ["## 第三部分：投资建议", ""]

        if sentiment:
            score = _safe_float(sentiment.get("score"), 50)
            if score >= 65:
                adv = "市场情绪偏乐观，建议维持正常仓位，注意追高风险"
            elif score >= 45:
                adv = "市场情绪中性，建议控制仓位在 6-7 成，保留灵活度"
            else:
                adv = "市场情绪偏弱，建议降低仓位至 4-5 成，防御为主"
            lines.append(f"**仓位建议**：{adv}（情绪评分 {score:.0f}/100）")
            lines.append("")

        if holdings and holding_scores:
            lines.append("**持仓操作参考**：")
            scored_holdings = []
            recommend_map = {row[0]: row for row in pool_rows}
            for holding in holdings:
                ts_code = str(holding.get("ts_code") or "")
                if ts_code not in holding_scores:
                    raise ScoreDataError(f"缺少持仓评分，停止生成融合报告: {ts_code}")
                score_data = holding_scores[ts_code]
                total = _safe_float(score_data["total_score"])
                trend = _safe_float(score_data["trend_score"])
                pnl = _safe_float(score_data["pnl_score"])
                row = recommend_map.get(ts_code)
                in_pool = bool(row)
                name = str(holding.get("name") or (row[1] if row else None) or ts_code)
                advice = _holding_operation_advice(total, trend, pnl, in_pool, holding.get("shares"))
                scored_holdings.append((ts_code, name, total, trend, pnl, advice))
            scored_holdings.sort(key=lambda x: x[2])

            weak = [holding for holding in scored_holdings if holding[2] <= 40]
            if weak:
                names = "、".join(f"{holding[1]}({holding[2]:.0f}分)" for holding in weak[:5])
                lines.append(f"  ⚠️ **关注风险**：{names} — 评分较低，建议关注止损位")

            strong = [holding for holding in scored_holdings if holding[2] >= 70]
            if strong:
                names = "、".join(f"{holding[1]}({holding[2]:.0f}分)" for holding in strong[:5])
                lines.append(f"  ✅ **表现良好**：{names} — 评分较好，可继续持有")

            for ts_code, name, total, trend, pnl, advice in scored_holdings:
                lines.append(f"  - {name}({ts_code})：{advice}（综合{total:.0f}、趋势{trend:.0f}、PnL{pnl:.0f}）")

            if not weak and not strong:
                lines.append("  持仓评分均在 40-70 区间，建议维持现有持仓关注趋势变化")
            lines.append("")

        if pool_rows:
            lines.append("**推荐池操作方向**：")
            top5 = sorted(pool_rows, key=lambda r: _safe_float(r[6]) if len(r) > 6 else 0.0, reverse=True)[:5]
            top_names = "、".join(f"{r[1]}({_safe_float(r[6]):.0f}分)" for r in top5 if len(r) > 6)
            if top_names:
                lines.append(f"  📈 高分推荐（TOP5）：{top_names}")
            lines.append("")

        indices = market.get("indices") or {}
        index_pcts = [_safe_float(item.get("pct_chg")) for item in indices.values()]
        if index_pcts:
            avg_pct = sum(index_pcts) / len(index_pcts)
            if avg_pct < -0.5:
                lines.append(f"**大盘配合度**：主要指数平均涨跌幅 {avg_pct:+.2f}%，买入以低吸/分批为主。")
            elif avg_pct > 0.5:
                lines.append(f"**大盘配合度**：主要指数平均涨跌幅 {avg_pct:+.2f}%，可关注强势方向但避免追高。")

        if agent_forum:
            lines.append("")
            lines.append(_format_part3_agent_forum(agent_forum))

        if len(lines) <= 2:
            lines.append("暂无足够评分/情绪数据生成投资建议，建议等待数据补全后再决策。")
        return "\n".join(lines).rstrip()

    def _collect_sector_moneyflow_rows() -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        if sector_recommendation:
            for item in (sector_recommendation.get("recommend") or [])[:4]:
                name = str(item.get("sector_name") or item.get("sector_code") or "").strip()
                if not name:
                    continue
                rows.append({
                    "name": name,
                    "direction": "关注",
                    "moneyflow_score": _safe_float(item.get("moneyflow_score"), 0.0),
                    "technical_score": _safe_float(item.get("technical_score"), 0.0),
                    "topic_score": _safe_float(item.get("topic_score"), 0.0),
                })
            for item in (sector_recommendation.get("avoid") or [])[:4]:
                name = str(item.get("sector_name") or item.get("sector_code") or "").strip()
                if not name:
                    continue
                rows.append({
                    "name": name,
                    "direction": "规避",
                    "moneyflow_score": _safe_float(item.get("moneyflow_score"), 0.0),
                    "technical_score": _safe_float(item.get("technical_score"), 0.0),
                    "topic_score": _safe_float(item.get("topic_score"), 0.0),
                })

        if rows:
            return rows

        # fallback: use strong_boards moneyflow fields
        for board in (strong_boards or [])[:6]:
            name = str(board.get("board_name") or board.get("name") or "").strip()
            if not name:
                continue
            money = _safe_float(board.get("moneyflow_score"), _safe_float(board.get("amount"), 0.0))
            pct = _safe_float(board.get("pct_change"))
            rows.append({
                "name": name,
                "direction": "关注" if money >= 0 else "规避",
                "moneyflow_score": money,
                "pct_change": pct,
                "samples": len(board.get("stocks") or []),
            })
        return rows[:6]

    def _build_fact_pack() -> Dict[str, Any]:
        indices = market.get("indices") or {}
        market_pack = []
        for code, name in (
            ("000001.SH", "上证指数"),
            ("399001.SZ", "深证成指"),
            ("399006.SZ", "创业板指"),
            ("000688.SH", "科创50"),
        ):
            info = indices.get(code) or {}
            market_pack.append({
                "index_name": name,
                "code": code,
                "pct_chg": _safe_float(info.get("pct_chg")),
                "technical_summary": info.get("tech_summary", ""),
                "direction": info.get("direction", ""),
                "market_breadth_score": _safe_float(market.get("market_breadth_score"), 0.0),
                "turnover": market.get("turnover"),
                "turnover_direction": market.get("turnover_direction"),
            })

        recommend_map = {row[0]: row for row in pool_rows}
        candidate_pack = []
        for row in sorted(pool_rows, key=lambda r: _safe_float(r[6]) if len(r) > 6 else 0.0, reverse=True)[:8]:
            ts_code = str(row[0] if len(row) > 0 else "").strip()
            name = str(row[1] if len(row) > 1 else ts_code).strip()
            if not ts_code:
                continue
            candidate_pack.append({
                "ts_code": ts_code,
                "name": name,
                "total_score": _safe_float(row[6]) if len(row) > 6 else 0.0,
                "trend_score": _safe_float(row[8]) if len(row) > 8 else None,
            })
        holding_pack = []
        for holding in holdings:
            ts_code = str(holding.get("ts_code") or "")
            if not ts_code:
                continue
            score_data = holding_scores.get(ts_code)
            if not score_data:
                continue
            total = _safe_float(score_data.get("total_score"), 0.0)
            trend = _safe_float(score_data.get("trend_score"), 0.0)
            pnl = _safe_float(score_data.get("pnl_score"), 0.0)
            row = recommend_map.get(ts_code)
            in_pool = row is not None
            name = str(holding.get("name") or (row[1] if row else ts_code))
            holding_pack.append({
                "ts_code": ts_code,
                "name": name,
                "total_score": total,
                "trend_score": trend,
                "pnl_score": pnl,
                "in_pool": in_pool,
                "operation": _holding_operation_advice(total, trend, pnl, in_pool, holding.get("shares")),
            })

        sent_pack = sentiment or {}
        score = _safe_float(sent_pack.get("score"), 50.0)
        sent_pack = dict(sent_pack)
        sent_pack.update({
            "score": score,
            "bullish_bearish_ratio": f"{int(sent_pack.get('bullish', 0) or 0)}:{int(sent_pack.get('bearish', 0) or 0)}",
        })
        return {
            "market": {
                "indices": market_pack,
                "market_direction": market.get("market_direction"),
                "market_probability": market.get("market_probability"),
                "market_direction_summary": market.get("tech_summary", ""),
            },
            "holdings": holding_pack,
            "recommended_pool": candidate_pack,
            "sentiment": sent_pack,
            "sector_moneyflow": _collect_sector_moneyflow_rows(),
        }

    def _build_from_llm() -> str:
        fact_pack = _build_fact_pack()
        if not (
            fact_pack.get("holdings")
            or fact_pack.get("recommended_pool")
            or (fact_pack.get("sentiment") or {}).get("score")
            or any((item.get("pct_chg") is not None) for item in (fact_pack.get("market") or {}).get("indices", []))
        ):
            raise RuntimeError("投资建议 fact pack 为空")
        text: str = ""
        try:
            from skills.SupremeFormless.core.llm.caller import call_llm
            prompt = (
                "你是A股投研顾问，需要基于输入 fact pack 输出可执行但不构成交易指令的结构化建议（中文）。\\n"
                "必须严格 JSON，schema：\\n"
                "{"
                "\"position_advice\":\"给出总仓位区间、是否留现金、今日/次日节奏\", "
                "\"holding_actions\":[{\"ts_code\":\"\",\"name\":\"\",\"operation\":\"加仓/减仓/持有/止盈/止损/观察\","
                "\"action_level\":\"立即/等待触发/观察\", \"reason\":\"一句话原因（不超36字）\","
                "\"trigger\":\"价格/评分/趋势触发条件，无法量化则写待盘中确认\"}], "
                "\"candidate_actions\":[{\"ts_code\":\"\",\"name\":\"\",\"operation\":\"关注/试仓/等待/回避\","
                "\"reason\":\"一句话原因（不超36字）\", \"trigger\":\"入场或放弃条件\"}], "
                "\"risk_tips\":[\"...\",\"...\"]"
                "}\\n"
                "要求：1) holding_actions 覆盖输入持仓中每只；2) candidate_actions 最多5只，优先推荐池高分且市场配合度较好标的；"
                "3) 不承诺收益，不写确定性买卖命令；4) 输出仅 JSON。\\n\\n"
                f"Fact Pack:\\n{json.dumps(fact_pack, ensure_ascii=False, indent=2, default=str)}"
            )
            response = call_llm(
                prompt,
                system_prompt="你是严谨A股投研顾问，必须返回严格JSON。",
                max_tokens=2200,
                temperature=0.2,
                model=PART3_DEEPSEEK_MODEL,
                response_format={"type": "json_object"},
            )
            if not response.get("ok"):
                raise RuntimeError(response.get("error") or "DeepSeek调用失败")
            text = str(response.get("content") or "")
            data = _extract_json_object(text)
            if not data:
                raise ValueError("LLM未返回可解析JSON")

            position_advice = str(data.get("position_advice") or "").strip()
            if not position_advice:
                raise ValueError("position_advice为空")

            holding_actions = data.get("holding_actions") or data.get("holdings") or []
            candidate_actions = data.get("candidate_actions") or data.get("candidates") or []
            risk_tips = data.get("risk_tips") or []

            lines = ["## 第三部分：投资建议", ""]
            lines.append(f"> DeepSeek 直连模型：`{response.get('model') or PART3_DEEPSEEK_MODEL}`。以下为辅助决策草案，不构成自动交易指令。")
            lines.append("")
            lines.append(f"**仓位建议**：{position_advice}")

            if isinstance(holding_actions, list):
                lines.append("")
                lines.append("**逐只持仓操作意见**：")
                lines.append("| 股票 | 操作建议 | 风险提示 |")
                lines.append("|------|----------|----------|")
                for item in holding_actions:
                    if not isinstance(item, dict):
                        continue
                    label = str(item.get("name") or item.get("ts_code") or "").strip() or "未知标的"
                    code = str(item.get("ts_code") or "").strip()
                    if code:
                        label = f"{label}({code})"
                    lines.append(
                        f"| {_sanitize_table_text(label)} | {_sanitize_table_text(str(item.get('operation') or '持有'))} | "
                        f"{_sanitize_table_text(str(item.get('reason') or '').strip() or '待补充')} |"
                    )
            else:
                lines.append("**逐只持仓操作意见**：当前持仓数据不足，待补充后给出。")

            if isinstance(candidate_actions, list) and candidate_actions:
                lines.append("")
                lines.append("**推荐池跟踪策略**：")
                lines.append("| 股票 | 操作方向 | 触发条件 | 理由 |")
                lines.append("|------|----------|----------|------|")
                for item in candidate_actions[:5]:
                    if not isinstance(item, dict):
                        continue
                    label = str(item.get("name") or item.get("ts_code") or "").strip() or "未知标的"
                    code = str(item.get("ts_code") or "").strip()
                    if code:
                        label = f"{label}({code})"
                    lines.append(
                        f"| {_sanitize_table_text(label)} | {_sanitize_table_text(str(item.get('operation') or '关注'))} | "
                        f"{_sanitize_table_text(str(item.get('trigger') or '等待盘中确认'))} | "
                        f"{_sanitize_table_text(str(item.get('reason') or '').strip() or '待补充')} |"
                    )

            if isinstance(risk_tips, list):
                lines.append("")
                lines.append("**风险提示**：")
                for idx, tip in enumerate(risk_tips[:10], 1):
                    tip_text = str(tip).strip()
                    if tip_text:
                        lines.append(f"{idx}. {tip_text}")
            if agent_forum:
                lines.append("")
                lines.append(_format_part3_agent_forum(agent_forum))
            return "\n".join(lines).rstrip()
        except Exception as exc:
            raise RuntimeError(str(exc))

    try:
        return _build_from_llm()
    except Exception as exc:
        logger.warning("投资建议 LLM 生成失败，回退旧规则: %s", exc)
        if "text" in locals() and text:
            logger.debug("LLM输出: %s", text[:1000] if text else "")
        return _part3_fallback()


def _sector_reason_with_llm(focus: List[Dict[str, Any]], avoid: List[Dict[str, Any]]) -> Dict[str, str]:
    """Generate sector reasons once; fallback to empty mapping on timeout/error."""
    items = []
    for label, rows in (("推荐关注", focus[:5]), ("规避", avoid[:5])):
        for item in rows:
            news_titles = "；".join(item.get("news_titles", [])[:2]) or "暂无明确新闻"
            items.append(
                f"- {label}｜{item['name']}：涨跌幅{item['pct_change']:+.2f}%，"
                f"技术面{item.get('tech_summary', '')}；消息面{news_titles}"
            )
    if not items:
        return {}
    try:
        from skills.SupremeFormless.core.llm.caller import call_llm_str
        prompt = """你是A股板块轮动分析师。请基于以下板块的技术面和消息面，输出严格JSON对象。
键为板块名称，值为一句不超过40字的关注/规避理由；不要Markdown，不要额外解释。
{items}
""".format(items="\n".join(items))
        text = call_llm_str(prompt, system_prompt="你是资深A股板块轮动分析师，输出严格JSON。", max_tokens=700)
        if not text:
            return {}
        data = _extract_json_object(text)
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("板块关注/规避理由LLM生成失败：%s", exc)
        return {}


def _build_part4_sector_analysis(
    strong_boards: List[Dict[str, Any]],
    sentiment: Optional[Dict[str, Any]],
    news_items: List[Dict[str, Any]],
    market: Dict[str, Any],
    sector_tech_data: Optional[List[Dict[str, Any]]] = None,
    sector_data: Optional[Dict[str, Dict[str, Any]]] = None,
    sector_recommendation: Optional[dict] = None,
) -> str:
    """第四部分：推荐关注和规避板块。"""
    lines = ["## 第四部分：综合分析 — 推荐关注和规避的A股题材板块", ""]

    if sector_recommendation and (
        sector_recommendation.get("recommend") or sector_recommendation.get("avoid")
    ):
        lines.append("### 推荐关注板块")
        recommend_rows = sector_recommendation.get("recommend") or []
        if recommend_rows:
            for idx, item in enumerate(recommend_rows[:3], 1):
                name = _sanitize_table_text(str(item.get("sector_name") or "未知板块"))
                code = _sanitize_table_text(str(item.get("sector_code") or ""))
                flags = "、".join(str(flag) for flag in (item.get("flags") or []) if str(flag).strip()) or "无"
                sector_display = f"{name}({code})" if code else name
                lines.append(
                    f"{idx}. **{sector_display}**：总分 {_safe_float(item.get('total_score')):.1f}"
                    f"（技术 {_safe_float(item.get('technical_score')):.1f}，"
                    f"资金 {_safe_float(item.get('moneyflow_score')):.1f}，"
                    f"题材 {_safe_float(item.get('topic_score')):.1f}）— {flags}"
                )
        else:
            lines.append("- 当日暂无满足条件的推荐关注板块。")
        lines.append("*如需查看详细板块评分逻辑，参考 SectorReporter 完整输出。*")
        lines.append("")

        lines.append("### 建议规避板块")
        avoid_rows = sector_recommendation.get("avoid") or []
        if avoid_rows:
            for idx, item in enumerate(avoid_rows[:3], 1):
                name = _sanitize_table_text(str(item.get("sector_name") or "未知板块"))
                code = _sanitize_table_text(str(item.get("sector_code") or ""))
                flags = "、".join(str(flag) for flag in (item.get("flags") or []) if str(flag).strip()) or "无"
                sector_display = f"{name}({code})" if code else name
                lines.append(
                    f"{idx}. **{sector_display}**：总分 {_safe_float(item.get('total_score')):.1f}"
                    f"（技术 {_safe_float(item.get('technical_score')):.1f}，"
                    f"资金 {_safe_float(item.get('moneyflow_score')):.1f}，"
                    f"题材 {_safe_float(item.get('topic_score')):.1f}）— {flags}"
                )
        else:
            lines.append("- 当日暂无满足条件的建议规避板块。")
        return "\n".join(lines).rstrip()

    sector_tech_data = sector_tech_data or []
    sector_data = sector_data or {}

    enriched: List[Dict[str, Any]] = []
    for info in sector_tech_data:
        matched = _match_sector_news(str(info.get("name", "")), sector_data) if _match_sector_news else None
        _, news_info = matched if matched else (None, {})
        news_titles = news_info.get("titles", []) if news_info else []
        avg_sentiment = _safe_float(news_info.get("avg_sentiment"), 0.0) if news_info else 0.0
        tech_summary = _sector_tech_sentence(info) if _sector_tech_sentence else "技术面待评估"
        enriched.append({**info, "tech_summary": tech_summary, "news_titles": news_titles, "news_sentiment": avg_sentiment})

    focus: List[Dict[str, Any]] = []
    for board in strong_boards:
        stocks = board.get("stocks") or []
        limit_count = sum(1 for s in stocks if s.get("is_limit_up"))
        if limit_count >= 3:
            avg_pct = sum(_safe_float(s.get("pct_chg")) for s in stocks) / len(stocks) if stocks else 0.0
            focus.append({
                "name": str(board.get("board_name") or "未分类"),
                "pct_change": avg_pct,
                "tech_summary": f"涨停{limit_count}家，强势股{len(stocks)}只",
                "news_titles": [],
                "news_sentiment": 0.0,
            })
    for item in enriched:
        if item.get("pct_change", 0) >= 0.8 or item.get("news_sentiment", 0) >= 0.2:
            if not any(x["name"] == item.get("name") for x in focus):
                focus.append(item)
    focus.sort(key=lambda x: (_safe_float(x.get("pct_change")), _safe_float(x.get("news_sentiment"))), reverse=True)

    avoid = [x for x in enriched if _safe_float(x.get("pct_change")) <= -0.5 or _safe_float(x.get("news_sentiment")) <= -0.2]
    avoid.sort(key=lambda x: (_safe_float(x.get("pct_change")), _safe_float(x.get("news_sentiment"))))

    llm_reasons = _sector_reason_with_llm(focus, avoid)

    lines.append("### 推荐关注板块")
    if focus:
        for idx, item in enumerate(focus[:5], 1):
            name = str(item.get("name") or "未分类")
            reason = llm_reasons.get(name) or f"{item.get('tech_summary', '盘面走强')}，涨跌幅{_safe_float(item.get('pct_change')):+.2f}%"
            lines.append(f"{idx}. **{name}**：{reason}")
    else:
        lines.append("- 当日暂无涨停≥3家或技术/消息共振的明确关注板块。")
    lines.append("")

    if sentiment:
        score = _safe_float(sentiment.get("score"), 50)
        lines.append(f"*市场整体情绪评分 {score:.0f}/100（{sentiment.get('label') or _sentiment_state(score)}），关注方向需结合情绪强弱控制仓位。*")
        lines.append("")

    lines.append("### 建议规避板块")
    if avoid:
        for idx, item in enumerate(avoid[:3], 1):
            name = str(item.get("name") or "未分类")
            reason = llm_reasons.get(name) or f"{item.get('tech_summary', '走势偏弱')}，涨跌幅{_safe_float(item.get('pct_change')):+.2f}%"
            lines.append(f"{idx}. **{name}**：{reason}")
    else:
        lines.append("- 当日暂无明确跌幅居前或消息偏空共振板块，保持跟踪。")
    return "\n".join(lines).rstrip()


def _holding_score_tuple(
    holding: Dict[str, Any],
    recommend_map: Dict[str, tuple],
    holding_scores: Dict[str, Dict[str, Any]],
    pool_trends: Optional[Dict[str, float]] = None,
) -> Tuple[str, str, float, float, float, bool]:
    pool_trends = pool_trends or {}
    ts_code = str(holding.get("ts_code") or "")
    row = recommend_map.get(ts_code)
    score = holding_scores.get(ts_code, {})
    name = str(holding.get("name") or (row[1] if row else None) or ts_code)
    if row:
        total = _safe_float(row[6])
        if ts_code not in pool_trends:
            if score.get("trend_score") is not None:
                logger.warning("个股风险推荐池股票缺少推荐池趋势评分，使用持仓评分: %s %s", ts_code, name)
                trend = _safe_float(score["trend_score"])
            else:
                logger.warning("个股风险推荐池股票缺少趋势评分，使用中性分兜底: %s %s", ts_code, name)
                trend = 50.0
        else:
            trend = _safe_float(pool_trends[ts_code])
        pnl = _safe_float(row[8]) if len(row) > 8 and row[8] is not None else None
        if pnl is None:
            raise ScoreDataError(f"缺少PnL评分，停止生成融合报告: {ts_code}")
        return ts_code, name, total, trend, pnl, True
    if ts_code not in holding_scores:
        raise ScoreDataError(f"缺少持仓评分，停止生成融合报告: {ts_code}")
    return ts_code, name, _safe_float(score["total_score"]), _safe_float(score["trend_score"]), _safe_float(score["pnl_score"]), False


def _risk_level_text(level: str) -> str:
    """Format risk level for report tables."""
    return {"high": "🔴 高", "medium": "🟡 中", "low": "🟢 低", "info": "⚪ 观察"}.get(level, "⚪ 观察")


def _index_trigger_text(market: Dict[str, Any], market_breadth: Optional[Dict[str, Any]] = None) -> str:
    """Build concrete index/breadth trigger conditions from available market data."""
    indices = market.get("indices") or {}
    sh = indices.get("000001.SH") or {}
    cyb = indices.get("399006.SZ") or {}
    triggers: List[str] = []
    sh_close = _safe_float(sh.get("close"), 0.0)
    cyb_close = _safe_float(cyb.get("close"), 0.0)
    if sh_close > 0:
        triggers.append(f"上证指数跌破 {sh_close * 0.98:.0f} 点（约收盘价下方2%）")
    if cyb_close > 0:
        triggers.append(f"创业板指跌破 {cyb_close * 0.98:.0f} 点（约收盘价下方2%）")
    if market_breadth:
        total = int(market_breadth.get("total", 0) or 0)
        if total > 0:
            triggers.append(f"下跌家数超过 {int(total * 0.65)} 家（占比65%）")
    return "；".join(triggers) or "主要指数单日跌幅扩大至2%以上，或下跌家数显著多于上涨家数"


def _holding_trigger_text(total: float, trend: float, pnl: float, shares: Any) -> str:
    """Build explicit stop-loss/take-profit trigger conditions from scores and position size."""
    shares_f = _safe_float(shares, 0.0)
    stop_loss_score = max(30, min(50, total - 8)) if total > 0 else 40
    take_profit_score = min(85, max(65, total + 12)) if total > 0 else 70
    trigger = (
        f"综合分跌破 {stop_loss_score:.0f} 或趋势分跌破 45 时止损/减仓；"
        f"综合分升至 {take_profit_score:.0f} 且放量冲高时分批止盈"
    )
    if pnl < 45:
        trigger += "；PnL因子低于45时优先保护本金"
    if shares_f > 0:
        trigger += f"；当前持股 {shares_f:.0f} 股，单票继续放大需重新评估"
    return trigger


def _build_part5_risks_enhanced(
    market: Dict[str, Any],
    holdings: List[Dict[str, Any]],
    holding_scores: Dict[str, Dict[str, Any]],
    pool_rows: List[tuple],
    news: List[Dict[str, Any]],
    sentiment: Optional[Dict[str, Any]],
    market_breadth: Optional[Dict[str, Any]] = None,
    pool_trends: Optional[Dict[str, float]] = None,
    strong_boards: Optional[List[Dict[str, Any]]] = None,
    data_health: Optional[Dict[str, Any]] = None,
) -> str:
    """第五部分：三维风险提示。"""
    lines = ["## 第五部分：详细且明确的风险提示", ""]
    risk_count = 0
    recommend_map = {row[0]: row for row in pool_rows}

    lines.append("### 一、系统性风险（大盘 + 政策 + 外部）")
    lines.append("| 分级 | 风险项 | 当前信号 | 触发条件 | 应对建议 |")
    lines.append("|------|--------|----------|----------|----------|")
    if data_health and data_health.get("data_health_risk"):
        risk_count += 1
        lines.append(
            f"| {_risk_level_text('medium')} | 数据源健康风险 | {format_data_health_warning(data_health)} | "
            "关键指数行情补齐前，大盘判断与调池结论置信度下降 | 不阻断评分，但降低新增决策权重，等待数据补齐后复核 |"
        )
    indices = market.get("indices") or {}
    all_pcts = [_safe_float(d.get("pct_chg")) for d in indices.values()]
    if all_pcts:
        min_pct = min(all_pcts)
        avg_pct = sum(all_pcts) / len(all_pcts)
        trigger = _index_trigger_text(market, market_breadth)
        if min_pct < -1.5:
            risk_count += 1
            lines.append(
                f"| {_risk_level_text('high')} | 指数下跌风险 | 主要指数最低跌幅{min_pct:+.2f}% | "
                f"{trigger}，可能引发量化止损与情绪踩踏 | 暂停追高，仓位降至4-5成，等待止跌信号 |"
            )
        elif avg_pct < -0.5:
            risk_count += 1
            lines.append(
                f"| {_risk_level_text('medium')} | 指数偏弱风险 | 主要指数平均跌幅{avg_pct:+.2f}% | "
                f"{trigger}，短线抛压可能扩散 | 控制加仓节奏，新增仓位分批低吸 |"
            )
        else:
            lines.append(
                f"| {_risk_level_text('low')} | 系统性下跌 | 主要指数未明显转弱 | "
                f"{trigger} | 维持观察，不因短线波动盲目加杠杆 |"
            )
    else:
        lines.append("| ⚪ 观察 | 指数数据缺失 | 暂无指数涨跌数据 | 指数/成交额数据恢复前无法确认风险级别 | 等待数据补齐后再提高仓位 |")

    if sentiment:
        score = _safe_float(sentiment.get("score"), 50)
        if score < 40:
            risk_count += 1
            lines.append(
                f"| {_risk_level_text('medium')} | 情绪风险 | 市场情绪{score:.0f}/100（{sentiment.get('label') or '偏冷'}） | "
                "情绪评分继续低于40或连续两日下滑，题材持续性可能下降 | 题材股只做低吸，不做追涨 |"
            )
        elif score < 55:
            lines.append(
                f"| {_risk_level_text('low')} | 情绪观察 | 市场情绪{score:.0f}/100 | "
                "情绪评分跌破45时降低进攻性 | 控制仓位，优先选择高评分标的 |"
            )
    negative_news = [
        n for n in news
        if str(n.get("sentiment") or "").lower() in ("消极", "强消极", "利空", "强利空", "negative", "strong_negative", "bearish")
    ]
    if negative_news:
        risk_count += 1
        level = "high" if len(negative_news) >= 5 else "medium"
        lines.append(
            f"| {_risk_level_text(level)} | 政策/消息风险 | 近24小时检测到{len(negative_news)}条负面/利空新闻 | "
            "同一方向利空连续发酵或被主流媒体二次确认 | 避开直接受影响板块，等待澄清/落地 |"
        )
    lines.append("")

    lines.append("### 二、个股风险（持仓逐一汇总）")
    if holdings:
        lines.append("| 分级 | 股票 | 当前信号 | 明确触发条件 | 操作建议 |")
        lines.append("|------|------|----------|--------------|----------|")
        for holding in holdings:
            ts_code, name, total, trend, pnl, in_pool = _holding_score_tuple(holding, recommend_map, holding_scores, pool_trends)
            if not ts_code:
                continue
            flags: List[str] = []
            if not in_pool:
                flags.append("不在推荐池")
            if total and total < 55:
                flags.append(f"综合分偏低{total:.0f}")
            if trend < 50:
                flags.append(f"趋势偏弱{trend:.0f}")
            if pnl < 45:
                flags.append(f"PnL因子偏弱{pnl:.0f}")
            advice = _holding_operation_advice(total, trend, pnl, in_pool, holding.get("shares"))
            level = "high" if total and total <= 40 else ("medium" if flags else "low")
            if flags:
                risk_count += 1
                signal = "、".join(flags)
            else:
                signal = "评分/趋势未触发明显个股风险"
            lines.append(
                f"| {_risk_level_text(level)} | {_sanitize_table_text(name)}({ts_code}) | {signal} | "
                f"{_holding_trigger_text(total, trend, pnl, holding.get('shares'))} | {advice} |"
            )
    else:
        lines.append("- 当前无持仓数据。")
    lines.append("")

    lines.append("### 三、仓位风险（集中度 + 行业分布）")
    if holdings:
        total_shares = sum(_safe_float(h.get("shares")) for h in holdings)
        sorted_holdings = sorted(holdings, key=lambda h: _safe_float(h.get("shares")), reverse=True)
        top = sorted_holdings[0]
        top_ratio = _safe_float(top.get("shares")) / total_shares * 100 if total_shares > 0 else 0
        lines.append("| 分级 | 风险项 | 当前信号 | 触发条件 | 仓位建议 |")
        lines.append("|------|--------|----------|----------|----------|")
        if top_ratio >= 50:
            risk_count += 1
            lines.append(
                f"| {_risk_level_text('high')} | 集中度风险 | {top.get('name') or top.get('ts_code')}按股数占比约{top_ratio:.1f}% | "
                "单票股数占比超过50%，若该股跌破个股止损条件会显著拖累组合 | 降低单票暴露，单票降至30%-35%以内 |"
            )
        elif top_ratio >= 35:
            risk_count += 1
            lines.append(
                f"| {_risk_level_text('medium')} | 集中度关注 | {top.get('name') or top.get('ts_code')}按股数占比约{top_ratio:.1f}% | "
                "单票股数占比超过35%且趋势分低于50 | 暂不继续加仓，优先用高分标的分散 |"
            )
        else:
            lines.append(
                f"| {_risk_level_text('low')} | 集中度风险 | 第一大持仓股数占比约{top_ratio:.1f}% | "
                "单票占比升至35%以上时重新评估 | 维持分散，新增仓位不集中到单一标的 |"
            )
        if sentiment:
            score = _safe_float(sentiment.get("score"), 50)
            if score < 45:
                position_adv = "情绪偏弱，组合建议降至4-5成，优先保留现金"
            elif score < 65:
                position_adv = "情绪中性，组合建议控制在6-7成，保留补跌应对空间"
            else:
                position_adv = "情绪偏强，可维持正常仓位，但不建议满仓追高"
            lines.append(
                f"| {_risk_level_text('medium' if score < 45 else 'low')} | 总仓位风险 | 情绪评分{score:.0f}/100 | "
                "情绪跌破45时减仓，情绪高于65但指数冲高回落时避免满仓 | "
                f"{position_adv} |"
            )
        lines.append("")
        lines.append("_注：`_fetch_position_holdings()` 当前仅含股数，本段以股数近似仓位；精确市值风险待接入实时/收盘价。_")
    else:
        lines.append("- 无持仓，仓位集中度风险不适用。若新开仓，建议首笔不超过计划仓位的1/3。")
    lines.append("")

    lines.append("### 四、行业风险（监管 + 周期）")
    lines.append("| 分级 | 风险项 | 当前信号 | 触发条件 | 应对建议 |")
    lines.append("|------|--------|----------|----------|----------|")
    hot_names = [str(b.get("board_name") or "") for b in (strong_boards or [])[:5] if b.get("board_name")]
    cyclical_keywords = ("地产", "有色", "煤炭", "钢铁", "化工", "券商", "金融", "医药", "教育", "游戏")
    flagged = [name for name in hot_names if any(k in name for k in cyclical_keywords)]
    if flagged:
        risk_count += 1
        lines.append(
            f"| {_risk_level_text('medium')} | 热点行业风险 | {'、'.join(flagged[:5])}涉及强周期/监管敏感方向 | "
            "板块放量滞涨、龙头炸板或政策口径转弱 | 追高仓位减半，优先等分歧后确认承接 |"
        )
    else:
        lines.append(
            f"| {_risk_level_text('low')} | 行业集中风险 | 当前强势板块未集中暴露于典型强周期/监管敏感方向 | "
            "热点连续两日缩量上攻或负面政策出现 | 继续跟踪政策、业绩兑现和板块量能 |"
        )
    lines.append("")

    lines.append("### 风险汇总")
    if risk_count == 0:
        lines.append("- 当前未检测到显著风险信号，但报告建议仅供参考，不构成交易指令。")
    elif risk_count <= 3:
        lines.append(f"- 共检测到{risk_count}项风险/关注点，建议控制追高、分批观察。")
    else:
        lines.append(f"- 共检测到{risk_count}项风险/关注点，建议降低进攻性仓位并等待风险释放。")
    return "\n".join(lines).rstrip()



# ═══════════════════════════════════════════════════════════════════
# Report Assembly
# ═══════════════════════════════════════════════════════════════════

def _build_technical_appendix(
    trade_date: date,
    index_data: Dict[str, Dict[str, Any]],
    market_performance: Dict[str, Any],
    sent: Optional[Dict[str, Any]],
    prev_sentiment: Optional[float],
    news: List[Dict[str, Any]],
    important_news_summary: Any,
) -> str:
    """构建邮件附录：深度技术分析（MACD/RSI/KDJ/BOLL/ATR）+ 详细情绪分析。"""
    lines = ["# 附录：深度技术分析", ""]

    # ── 指数技术分析（复用 daily_review_job 的深度分析） ──
    lines.append("## 指数深度技术分析")
    lines.append("")

    ma_data = fetch_ma_data(trade_date)
    index_data_full = fetch_index_data(trade_date)

    # 使用 daily_review_job 的 build_index_tech_detail 为每个指数生成深度分析
    preferred_order = ["沪深300", "上证指数", "深证成指", "创业板指", "科创50"]
    INDEX_CODES_ALIAS = {
        "沪深300": "000300.SH",
        "上证指数": "000001.SH",
        "深证成指": "399001.SZ",
        "创业板指": "399006.SZ",
        "科创50": "000688.SH",
    }

    for name in preferred_order:
        code = INDEX_CODES_ALIAS.get(name)
        if not code:
            continue
        try:
            detail = build_index_tech_detail(name, code, trade_date)
            lines.append(detail)
            lines.append("")
        except Exception as exc:
            logger.warning(f"构建指数技术分析失败 {name}：{exc}")
            lines.append(f"### {name} ({code})")
            lines.append("技术分析数据暂缺")
            lines.append("")

    # ── 情绪详细分析 ──
    lines.append("---")
    lines.append("")
    lines.append("## 情绪详细分析")
    lines.append("")
    if sent:
        score = _safe_float(sent.get("score"), 50)
        label = sent.get("label") or _sentiment_state(score)
        weekly = sent.get("weekly_score")
        bullish = int(sent.get("bullish", 0) or 0)
        bearish = int(sent.get("bearish", 0) or 0)
        total_samples = max(1, (int(sent.get("total", 0) or 0)))
        neutral = max(0, total_samples - bullish - bearish)
        change_str = f"，较前一日 {score - prev_sentiment:+.1f}" if prev_sentiment is not None else ""

        lines.append(f"- 情绪评分：**{score:.0f}** / 100（{label}）{change_str}")
        if weekly is not None:
            diff = score - _safe_float(weekly)
            trend_text = "短线升温" if diff > 2 else "短线降温" if diff < -2 else "基本持平"
            lines.append(f"- 周线对比：当前 {score:.0f} / 近5日均值 {_safe_float(weekly):.0f}（{trend_text} {diff:+.1f}）")
        lines.append(f"- 多空分布：看多 {bullish} / 看空 {bearish} / 中性 {neutral}")
        lines.append(f"- 多空比：{bullish / max(1, bearish):.1f}:1" if bearish > 0 else "- 多空比：无看空样本")

        topics = sent.get("topics", [])
        if isinstance(topics, str):
            try:
                topics = json.loads(topics)
            except Exception:
                topics = []
        if topics:
            lines.append(f"- 热点主题：{'、'.join(str(t) for t in topics[:10])}")
    else:
        lines.append("- 当日情绪数据暂缺。")
    lines.append("")

    # ── 重磅信息原文 ──
    lines.append("---")
    lines.append("")
    lines.append("## 重磅财经信息原文")
    lines.append("")
    if isinstance(important_news_summary, str) and important_news_summary.strip():
        raw_lines = [p.strip() for p in important_news_summary.splitlines() if p.strip()]
        if len(raw_lines) <= 1:
            raw_lines = [p.strip() for p in important_news_summary.split("；") if p.strip()]
        for idx, item in enumerate(raw_lines, 1):
            lines.append(f"{idx}. {item.lstrip('0123456789.、． ')}")
    elif important_news_summary:
        for idx, item in enumerate(important_news_summary, 1):
            lines.append(f"{idx}. {item}")
    else:
        lines.append(NO_IMPORTANT_NEWS_TEXT)
    lines.append("")

    return "\n".join(lines)


def fetch_all_data(trade_date: date) -> Dict[str, Any]:
    """一次性拉取融合报告所需全部数据。"""
    data: Dict[str, Any] = {"trade_date": trade_date}

    # ── 重磅财经：daily_news_important JSON → news_data → wiki 过滤兜底 ──
    logger.info("读取重磅财经（JSON → DB → wiki fallback）…")
    data["important_news_summary"] = load_daily_news_important_summary(trade_date)
    data["important_news"] = load_daily_important_news_deduped(trade_date)
    if not data["important_news"]:
        wiki_md = _read_daily_info_wiki(trade_date)
        wiki_result = _parse_daily_info_wiki(wiki_md) if wiki_md else None
        wiki_items = wiki_result.get("items", []) if wiki_result else []
        if wiki_items:
            data["important_news"] = [
                {"title": line.lstrip(" ·-"), "source": "wiki", "score": 3.0}
                for line in wiki_items
                if str(line).strip()
            ]

    logger.info("获取大盘表现…")
    data["market_performance"] = fetch_market_performance(trade_date)
    data["market_breadth"] = fetch_market_breadth(trade_date)
    data["chips_levels"] = fetch_chips_levels(trade_date)

    logger.info("获取强势板块…")
    strong_boards = fetch_strong_sector_boards(trade_date)
    data["strong_boards"] = strong_boards
    data["board_catalysts"] = summarize_board_catalysts_with_llm(strong_boards, data["important_news"])

    logger.info("获取板块题材技术数据…")
    data["sector_data"] = fetch_sector_themes(trade_date)
    data["sector_tech_data"] = fetch_sector_tech_data(trade_date)

    data["index_data"] = fetch_index_data(trade_date)
    data["data_health"] = check_key_index_health(trade_date=trade_date)

    # ── 从 three_dimension_report 获取 ──
    logger.info("获取推荐池…")
    data["pool_rows"] = fdr._fetch_pool_scores(
        to_db(POOL_RECOMMENDED),
        limit=500,
        min_score=0,
        trade_date=trade_date,
    )
    data["pool_updated_at"] = fdr._fetch_recommend_pool_latest_date()
    data["pool_trends"] = _fetch_trends_for_rows(data["pool_rows"], trade_date=trade_date)
    data["pool_reasons"] = fdr._fetch_pool_reasons()
    data["pool_changes"] = fdr._fetch_pool_changes(data["pool_rows"], trade_date=trade_date)

    logger.info("获取市场情绪…")
    data["market_sentiment"] = fdr._fetch_market_sentiment()

    logger.info("获取持仓数据…")
    data["holdings"] = fdr._fetch_position_holdings()
    holding_codes = [str(h.get("ts_code") or "") for h in data["holdings"]]
    data["holding_scores"] = fdr._fetch_holding_score_map(holding_codes, trade_date=trade_date)


    logger.info("获取形态股票池…")
    data["pattern_stocks"] = _fetch_pattern_stocks(trade_date)
    logger.info("获取板块题材推荐/规避数据…")
    data["sector_recommendation"] = _fetch_sector_recommendation_daily(trade_date)
    logger.info("数据获取完成")
    return data


def build_fused_report(data: Dict[str, Any]) -> Tuple[str, str, str]:
    """构建融合报告，返回 (主报告, 完整报告, 主题标签)。

    Returns:
        main_report: OpenClaw cron 用主报告（五段式）
        full_report: 邮件/归档用完整报告 (含技术附录)
        subject_tag: 日期+主题标签
    """
    trade_date = data["trade_date"]

    # 生成主题标签
    title_boards = [
        str(b.get("board_name") or "").strip()
        for b in data["strong_boards"][:8]
        if str(b.get("board_name") or "").strip()
    ]
    subject_tag = f"{trade_date.isoformat()}复盘笔记：{'/'.join(title_boards[:5]) if title_boards else '市场全景'}"

    agent_forum = data.get("agent_forum")
    if agent_forum is None and run_agent_forum is not None:
        try:
            agent_forum = run_agent_forum(data)
            data["agent_forum"] = agent_forum
        except Exception as exc:
            logger.warning("轻量投研论坛生成失败，回退旧投资建议模板: %s", exc)
            agent_forum = None

    # ═══ 主报告（5段式） ═══
    sections = [
        _build_part1_market_overview(
            data["important_news"],
            data["market_performance"],
            data.get("important_news_summary"),
            data.get("market_breadth"),
            data.get("pattern_stocks"),
        ),
        _build_part2_pools(
            data["pool_rows"],
            data["holdings"],
            data["holding_scores"],
            data.get("pool_trends"),
            data.get("pool_reasons"),
            data.get("pool_changes"),
            data.get("pool_updated_at"),
        ),
        _build_xueqiu_sentiment_section(data["holdings"]),
        _build_part3_investment_advice(
            data["pool_rows"],
            data["holdings"],
            data["holding_scores"],
            data.get("market_sentiment"),
            data["market_performance"],
            agent_forum,
            sector_recommendation=data.get("sector_recommendation"),
            strong_boards=data.get("strong_boards"),
        ),
        _build_part4_sector_analysis(
            data["strong_boards"],
            data.get("market_sentiment"),
            data["important_news"],
            data["market_performance"],
            data.get("sector_tech_data"),
            data.get("sector_data"),
            sector_recommendation=data.get("sector_recommendation"),
        ),
        _build_part5_risks_enhanced(
            data["market_performance"],
            data["holdings"],
            data["holding_scores"],
            data["pool_rows"],
            data["important_news"],
            data.get("market_sentiment"),
            data.get("market_breadth"),
            data.get("pool_trends"),
            data.get("strong_boards"),
            data.get("data_health"),
        ),
    ]

    main_report = "\n---\n\n".join(sections)

    # ═══ 完整报告（主报告 + 技术附录） ═══
    # 获取前一日情绪分用于对比
    prev_sentiment = None
    try:
        sent = data.get("market_sentiment")
        if sent:
            for offset in range(1, 8):
                prev_date = trade_date - timedelta(days=offset)
                row = _query_one(
                    "SELECT sentiment_score FROM sf.market_sentiment_daily "
                    "WHERE trade_date = %s LIMIT 1",
                    (prev_date,),
                )
                if row:
                    prev_sentiment = float(row[0]) if row[0] else None
                    break
    except Exception:
        pass

    appendix = _build_technical_appendix(
        trade_date,
        data.get("index_data", {}),
        data.get("market_performance", {}),
        data.get("market_sentiment"),
        prev_sentiment,
        [],  # news not needed for appendix
        data.get("important_news_summary", []),
    )

    full_report = f"{subject_tag}\n\n{main_report}\n\n---\n\n{appendix}\n"

    return main_report, full_report, subject_tag


# ═══════════════════════════════════════════════════════════════════
# Push / Archive
# ═══════════════════════════════════════════════════════════════════

def save_report(report: str, trade_date: date) -> Path:
    """保存报告到文件归档。"""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / f"{trade_date.strftime('%Y-%m-%d')}.md"
    report_path.write_text(report, encoding="utf-8")
    logger.info(f"报告已归档：{report_path}")
    return report_path


def print_openclaw_summary(content: str, subject: str, status: str = "success") -> bool:
    """Print the report summary for OpenClaw cron delivery."""
    # 截断到 28KB
    if len(content) > OPENCLAW_SUMMARY_MAX_CHARS:
        content = content[:OPENCLAW_SUMMARY_MAX_CHARS - 100] + "\n\n... (报告过长，已截断，完整版见邮件/归档)"

    print("\n==== OpenClaw Cron Summary ====")
    print("任务: SupremeFormless 融合晚间报告")
    print(f"状态: {status}")
    print(f"主题: {subject}")
    print("关键数据:")
    print(f"📊 {subject}\n\n{content}")
    return True


def send_to_email(report_path: Path, subject: str) -> bool:
    """通过 send_report.py 发送邮件。"""
    send_script = SF_ROOT / "scripts" / "report" / "send_report.py"
    if not send_script.exists():
        logger.info("send_report.py 不存在，跳过邮件发送")
        return False

    try:
        result = subprocess.run(
            [
                sys.executable, str(send_script),
                "--channel", "email",
                "--file", str(report_path),
                "--subject", subject,
            ],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0:
            logger.info("邮件发送成功")
            return True
        detail = (result.stderr.strip() or result.stdout.strip() or f"exit={result.returncode}")
        logger.warning("邮件发送失败: %s", (detail[:2000] if len(detail) > 2000 else detail))
        return False
    except Exception as exc:
        logger.error(f"邮件发送异常: {exc}")
        return False


# ═══════════════════════════════════════════════════════════════════
# Main Entry
# ═══════════════════════════════════════════════════════════════════

def _tomorrow_is_trading_day() -> bool:
    tomorrow = date.today() + timedelta(days=1)
    if tomorrow.weekday() >= 5:
        return False
    try:
        from skills.SupremeFormless.data.tushare_mcp_client import call_tushare
        rows = call_tushare(
            "trade_cal", exchange="SSE",
            start_date=tomorrow.strftime("%Y%m%d"),
            end_date=tomorrow.strftime("%Y%m%d"),
        )
        if rows:
            is_open = str(rows[0].get("is_open", 1)).strip().lower() not in {"0", "false", "no", "n", ""}
            if not is_open:
                return False
    except Exception:
        pass
    return True


def main() -> int:
    if not _tomorrow_is_trading_day():
        print_openclaw_summary(
            "明天非交易日，跳过融合晚间报告。",
            "融合晚间报告 — 非交易日跳过",
            status="skipped",
        )
        logger.info("明天非交易日，跳过融合晚间报告")
        return 0

    parser = argparse.ArgumentParser(description="🐘 融合版晚间报告（21:00）")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只生成并打印报告，不发送邮件、不落盘归档",
    )
    parser.add_argument(
        "--email", action="store_true",
        help="生成后额外发送邮件",
    )
    args = parser.parse_args()

    try:
        # 获取交易日
        trade_date = get_today_or_last_trade_date()
        logger.info(f"交易日：{trade_date}")

        # 预爬取持仓个股情绪：韭研保持原逻辑；雪球仅在当日无数据时 fallback。
        try:
            venv_py = str(SF_ROOT / "venv" / "bin" / "python")

            if _has_fresh_xueqiu_sentiment():
                logger.info("当日雪球情绪数据已存在，跳过报告内预爬取")
            else:
                logger.info("当日雪球情绪数据缺失，启动 fallback 预爬取")
                _run_xueqiu_sentiment_fallback(venv_py)

            if _has_fresh_jiuyan_sentiment():
                logger.info("当日韭研情绪数据已存在，跳过报告内预爬取")
            else:
                jiuyan_script = str(SF_ROOT / "sentiment" / "jiuyan_sentiment.py")
                subprocess.run([venv_py, jiuyan_script], check=False, timeout=180, capture_output=True)
                logger.info("融合个股情绪预爬取完成")
        except Exception as e:
            logger.warning("融合个股情绪预爬取失败（继续生成报告）: %s", e)

        # 获取全部数据
        data = fetch_all_data(trade_date)

        # 构建报告
        main_report, full_report, subject_tag = build_fused_report(data)

        if args.dry_run:
            print(full_report)
            logger.info("dry-run 模式：跳过归档和邮件发送")
            return 0

        # 归档
        report_path = save_report(full_report, trade_date)
        subject = f"融合晚间报告 — {subject_tag}"

        # 输出主报告摘要，由 OpenClaw cron delivery 投递。
        print_openclaw_summary(main_report, subject)

        # 推送邮件（完整报告）
        if args.email:
            send_to_email(report_path, subject)
        else:
            logger.info("未指定 --email，跳过邮件发送")

        logger.info(f"✅ 融合晚间报告完成：{report_path}")
        return 0

    except Exception as exc:
        logger.exception(f"❌ 融合晚间报告生成失败: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
