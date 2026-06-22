#!/usr/bin/env python3
"""发现报告（fxbaogao.com）爬虫 — 基于 fxbaogao CLI 获取当日热门研报。

运行：python3 fxbaogao_crawler.py [--limit 50] [--dry-run]
Cron：每日 20:00 由 run_all.sh 调用
后端：fxbaogao CLI（纯 HTTP 子进程，秒级返回，只需 FXBAOGAO_API_KEY）
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import psycopg

WORKSPACE_ROOT = Path(os.environ.get("HERMES_HOME", "/Users/loyuruan/.hermes"))
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import (
    ENABLED as _PREPROCESS_ENABLED,
    preprocess_news_item,
)
from skills.SupremeFormless.data.crawlers.postgres_text import (
    remove_nul_bytes,
    sanitize_postgres_text,
)

_sanitize_postgres_text = sanitize_postgres_text

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("fxbaogao")

CST = timezone(timedelta(hours=8))
CONTENT_TEXT_LIMIT = 20000
CONTENT_HASH_UNIQUE_MARKER = "uq_news_data_source_content_hash_active"

# Fixed keywords for search coverage across mainstream A-share sectors.
SEARCH_KEYWORDS = [
    "AI", "人工智能", "半导体", "芯片", "新能源", "光伏", "锂电", "储能", "消费", "白酒",
    "食品饮料", "医药", "生物医药", "金融", "银行", "券商", "保险", "周期", "煤炭", "钢铁",
    "军工", "国防", "机器人", "自动化", "汽车整车", "新能源车", "游戏", "传媒", "互联网",
    "房地产", "基建", "农业", "养殖", "每日精选",
]

FXBAOGAO_CLI = os.environ.get("FXBAOGAO_CLI", str(Path.home() / ".local" / "bin" / "fxbaogao"))
CLI_TIMEOUT = 30  # seconds per subprocess call
_EM_RE = re.compile(r"</?em>")


def _strip_em_tags(text: str) -> str:
    """Remove <em> highlight tags from CLI output."""
    return _EM_RE.sub("", text)


def _normalize_pub_ts(pub_time: Any) -> int | None:
    """Normalize second/millisecond pubTime to a Unix timestamp in seconds."""
    if pub_time is None:
        return None
    try:
        ts = float(pub_time)
    except (TypeError, ValueError):
        return None
    if ts > 1e12:
        ts = ts / 1000
    return int(ts)


def _is_recent_24h(pub_ts: int | float | None, now_ts: int | float) -> bool:
    """Return True only when pub_ts is within the past strict 24 hours."""
    if pub_ts is None:
        return False
    age = now_ts - pub_ts
    return 0 <= age <= 86400


def _run_cli(args: list[str], timeout: int = CLI_TIMEOUT) -> dict[str, Any]:
    """Run fxbaogao CLI with given args, return parsed JSON response."""
    cmd = [FXBAOGAO_CLI] + args
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        logger.error("CLI timeout after %ds: %s", timeout, cmd)
        return {"code": -1, "msg": f"timeout after {timeout}s"}
    except FileNotFoundError:
        logger.error("fxbaogao CLI not found: %s", FXBAOGAO_CLI)
        return {"code": -1, "msg": f"CLI not found: {FXBAOGAO_CLI}"}

    if result.returncode != 0:
        logger.error("CLI exit %d: %s", result.returncode, result.stderr[:200])
        return {"code": -1, "msg": result.stderr[:200]}

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as e:
        logger.error("CLI output not JSON: %s", result.stdout[:200])
        return {"code": -1, "msg": f"JSON parse error: {e}"}


# ── 保留不变的辅助函数 ──────────────────────────────────────────────────


def _build_msg_id(doc_id: int) -> str:
    return f"fxbaogao:{doc_id}"


def _existing_msg_ids(conn, doc_ids: list[int]) -> set[str]:
    """Return existing fxbaogao msg_ids for report docIds before detail fetch."""
    msg_ids = [_build_msg_id(doc_id) for doc_id in doc_ids]
    if not msg_ids:
        return set()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT msg_id FROM news_data WHERE msg_id = ANY(%s)",
            (msg_ids,),
        )
        return {row[0] for row in cur.fetchall()}


def _compute_title_hash(title: str) -> str:
    return hashlib.sha256((title or "").strip().encode("utf-8")).hexdigest()[:32]


def _strip_html(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\s+", " ", text).strip()


def _extract_stock_codes(text: str) -> list[str]:
    codes: set[str] = set()
    for m in re.finditer(r"\b(sh|sz|bj)?(\d{6})\b", text, re.IGNORECASE):
        prefix = m.group(1) or ""
        code = m.group(2)
        if code.isdigit():
            codes.add(f"{prefix.lower()}{code}")
    return list(codes)


_STOCK_NAME_RE = re.compile(
    r"(?:关注|推荐|受益标的|建议关注)[：:]\s*(.+?)(?:。|\n|$)"
)


def _extract_stock_names(text: str) -> list[str]:
    """从研报文本中提取被推荐的股票名称。"""
    names: set[str] = set()
    for m in _STOCK_NAME_RE.finditer(text):
        segment = m.group(1)
        for part in re.split(r"[、，,；;]", segment):
            name = part.strip().rstrip("等")
            if name and len(name) <= 10:
                names.add(name)
    return list(names)[:30]


# ── CLI 数据获取层 ──────────────────────────────────────────────────────


def _fetch_report_list_cli(
    keywords: list[str],
    limit: int,
    now_ts: int | float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Search reports, strict-filter to 24h, merge and deduplicate by reportId.

    Each returned report carries matched_keywords, the exact keywords that found it.
    The CLI still uses --time last1day as API-side coarse filtering; now_ts enables
    precise code-side 24h filtering before de-duplication.
    """
    seen: dict[int, dict[str, Any]] = {}  # reportId -> report
    raw_count = 0
    recent_count = 0

    for kw in keywords:
        resp = _run_cli(["search", kw, "--time", "last1day", "--json"])
        if resp.get("code") != 0:
            logger.warning("search '%s' failed: %s", kw, resp.get("msg", ""))
            continue
        items = resp.get("data") or []
        raw_count += len(items)
        for item in items:
            pub_ts = _normalize_pub_ts(item.get("pubTime"))
            if now_ts is not None and not _is_recent_24h(pub_ts, now_ts):
                continue
            recent_count += 1

            rid_raw = item.get("reportId")
            if not rid_raw:
                continue
            try:
                rid = int(float(rid_raw))
            except (TypeError, ValueError):
                continue

            if rid not in seen:
                merged = dict(item)
                merged["reportId"] = rid
                if pub_ts is not None:
                    merged["pubTime"] = pub_ts
                merged["matched_keywords"] = [kw]
                seen[rid] = merged
            elif kw not in seen[rid].setdefault("matched_keywords", []):
                seen[rid]["matched_keywords"].append(kw)

    reports = sorted(seen.values(), key=lambda r: r.get("pubTime", 0), reverse=True)[:limit]
    stats = {"raw": raw_count, "recent_24h": recent_count, "deduped": len(reports)}
    return reports, stats


def _fetch_detail_cli(
    report_id: int,
    keywords: list[str],
    search_paragraphs: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Fetch detail via paragraph API for multiple keywords, merge paragraphs.

    Merges paragraphs from two sources:
    1. search_paragraphs (from search results, already stripped of <em>)
    2. paragraph API results (per keyword, stripped of <em>)

    Returns dict with 'content' (joined paragraphs) and 'summary_html' (longest summary).
    """
    seen_content_hashes: dict[str, str] = {}  # content_hash -> clean content
    all_paragraphs: list[dict[str, Any]] = []
    best_summary: str = ""

    # 1. Incorporate search paragraphs (already have <em> stripped)
    if search_paragraphs:
        for p in search_paragraphs:
            raw = p.get("content", "")
            clean = _strip_em_tags(raw) if "<em>" in raw or "</em>" in raw else raw
            h = hashlib.md5(clean.strip().encode("utf-8")).hexdigest()
            if h not in seen_content_hashes:
                seen_content_hashes[h] = clean
                all_paragraphs.append({"content": clean, "pageNum": p.get("pageNum", 0)})

    # 2. Fetch from paragraph API for each keyword
    for kw in keywords:
        resp = _run_cli(["paragraph", str(report_id), "--keyword", kw, "--json"])
        if resp.get("code") != 0:
            continue
        data = resp.get("data") or {}

        for p in data.get("paragraphs") or []:
            raw = p.get("content", "")
            clean = _strip_em_tags(raw)
            h = hashlib.md5(clean.strip().encode("utf-8")).hexdigest()
            if h not in seen_content_hashes:
                seen_content_hashes[h] = clean
                all_paragraphs.append({"content": clean, "pageNum": p.get("pageNum", 0)})

        # Keep the longest summary
        summary = _strip_em_tags(data.get("summary") or "")
        if len(summary) > len(best_summary):
            best_summary = summary

    if not all_paragraphs and not best_summary:
        return None

    # Build content from paragraphs sorted by pageNum
    all_paragraphs.sort(key=lambda p: p.get("pageNum", 0))
    content = "\n".join(p["content"] for p in all_paragraphs if p["content"].strip())

    return {
        "content": content,
        "summary_html": best_summary,
    }


# ── 入库（保留不变）─────────────────────────────────────────────────────


def _save_report(conn, report: dict[str, Any], detail: dict[str, Any] | None) -> bool:
    """保存研报到 news_data 表，返回是否成功入库。"""
    title = remove_nul_bytes(report.get("title", ""))
    doc_id = report["docId"]
    msg_id = _build_msg_id(doc_id)

    content_raw = remove_nul_bytes(detail.get("content", "")) if detail else ""
    summary_html = remove_nul_bytes(detail.get("summary_html", "")) if detail else ""
    summary_text = _strip_html(summary_html)

    # 正文优先，否则用摘要
    body_text = content_raw or summary_text
    if not body_text:
        return False

    pub_time = datetime.fromtimestamp(report["pubTime"], CST).strftime("%Y-%m-%d %H:%M:%S")
    title_hash = _compute_title_hash(title)

    stocks = _extract_stock_codes(body_text + " " + title)
    names = _extract_stock_names(body_text)

    content = (content_raw or summary_text)[:CONTENT_TEXT_LIMIT]
    org_name = remove_nul_bytes(report.get("orgName", ""))
    industry = remove_nul_bytes(report.get("industryName", ""))
    source_label = f"发现报告({org_name})"
    article_url = f"https://www.fxbaogao.com/detail/{doc_id}"
    item = NewsItem(
        msg_id=msg_id,
        title=title,
        content=content,
        source=source_label,
        category="发现报告",
        url=article_url,
        stock_codes=stocks,
        title_hash=title_hash,
        extra={"stock_names": names, "org_name": org_name, "industry": industry},
    )
    if _PREPROCESS_ENABLED:
        preprocess_news_item(item, source_name="fxbaogao")
    title = remove_nul_bytes(item.title)
    content = remove_nul_bytes(item.content)
    source_label = remove_nul_bytes(item.source)
    stocks = sanitize_postgres_text(item.stock_codes or stocks)
    item.extra = sanitize_postgres_text(item.extra or {})
    names = sanitize_postgres_text(item.extra.get("stock_names") or names)

    with conn.cursor() as cur:
        content_hash = hashlib.md5(f"{title}|{content}".encode("utf-8")).hexdigest()
        cur.execute("SAVEPOINT fxbaogao_news_insert")
        try:
            cur.execute(
                """
                INSERT INTO news_data (
                    msg_id, source, title, content, pub_date, url, title_hash,
                    content_hash, stock_codes, stock_names, created_at, extended_fields
                )
                VALUES (%s, %s, %s::text, %s::text, %s, %s, %s, %s, %s::text[], %s::text[], %s, %s)
                ON CONFLICT (msg_id) DO NOTHING
                RETURNING msg_id
                """,
                (
                    msg_id, source_label, title, content,
                    pub_time, article_url, title_hash, content_hash,
                    stocks, names, datetime.now(CST), psycopg.types.json.Jsonb(item.extra),
                ),
            )
        except Exception as exc:
            cur.execute("ROLLBACK TO SAVEPOINT fxbaogao_news_insert")
            cur.execute("RELEASE SAVEPOINT fxbaogao_news_insert")
            if CONTENT_HASH_UNIQUE_MARKER in str(exc):
                logger.info("跳过重复发现报告 content_hash doc_id=%s", doc_id)
                return False
            raise
        else:
            inserted = cur.fetchone() is not None
            cur.execute("RELEASE SAVEPOINT fxbaogao_news_insert")
            return inserted


# ── 主入口 ──────────────────────────────────────────────────────────────


def run(limit: int = 50, dry_run: bool = False) -> dict[str, Any]:
    """主入口：通过 fxbaogao CLI 搜索 + 获取详情 + 入库。"""
    logger.info("发现报告爬虫启动 limit=%s dry_run=%s", limit, dry_run)

    # 1. 搜索报告列表（API 侧 last1day 粗过滤 + 代码侧严格 24h 精确过滤）
    now_ts = time.time()
    reports, list_stats = _fetch_report_list_cli(SEARCH_KEYWORDS, limit, now_ts=now_ts)
    logger.info(
        "关键词数 keyword_count=%d；原始 %d 篇 → 24h 内 %d 篇 → 去重后 %d 篇",
        len(SEARCH_KEYWORDS),
        list_stats["raw"],
        list_stats["recent_24h"],
        list_stats["deduped"],
    )
    if not reports:
        return {"status": "empty", "total": 0, "saved": 0}
    total_reports = len(reports)

    # 2. 检查已存在（跳过）
    # Map reportId -> docId for compatibility with _save_report / _build_msg_id
    for r in reports:
        r["docId"] = r["reportId"]
        # Strip <em> highlight tags from search result fields
        if r.get("title"):
            r["title"] = _strip_em_tags(r["title"])

    existing_msg_ids: set[str] = set()
    if not dry_run:
        with psycopg.connect(get_db_url()) as conn:
            existing_msg_ids = _existing_msg_ids(
                conn, [int(r["docId"]) for r in reports if r.get("docId")]
            )
        if existing_msg_ids:
            reports = [r for r in reports if _build_msg_id(int(r["docId"])) not in existing_msg_ids]
            logger.info("跳过已存在发现报告 %d 篇，待抓详情 %d 篇", len(existing_msg_ids), len(reports))
            if not reports:
                return {
                    "status": "success",
                    "total": total_reports,
                    "saved": 0,
                    "skipped_existing": len(existing_msg_ids),
                    "date": datetime.now(CST).strftime("%Y-%m-%d"),
                }

    # 3. 逐篇抓取详情（通过 paragraph API）
    details: dict[int, dict[str, Any] | None] = {}
    paragraph_keyword_calls = 0
    for idx, report in enumerate(reports):
        doc_id = report["docId"]
        if idx % 10 == 0:
            logger.info("进度: %d/%d", idx + 1, len(reports))
        search_paras = report.get("paragraphs")  # from search results
        matched_keywords = report.get("matched_keywords") or SEARCH_KEYWORDS
        detail_keywords = matched_keywords[:2]
        paragraph_keyword_calls += len(detail_keywords)
        detail = _fetch_detail_cli(doc_id, detail_keywords, search_paragraphs=search_paras)
        details[doc_id] = detail
    logger.info(
        "detail 调用 %d 篇，paragraph 关键词调用 %d 次",
        len(reports),
        paragraph_keyword_calls,
    )

    # 4. 写入数据库 / dry-run 打印
    saved = 0
    if not dry_run:
        with psycopg.connect(get_db_url()) as conn:
            for report in reports:
                doc_id = report["docId"]
                detail = details.get(doc_id)
                try:
                    if _save_report(conn, report, detail):
                        saved += 1
                except Exception as exc:
                    logger.warning("单篇报告保存失败（跳过）: %s", exc)
    else:
        for report in reports:
            doc_id = report["docId"]
            detail = details.get(doc_id)
            content_len = len(detail.get("content", "")) if detail else 0
            has_summary = bool(detail and detail.get("summary_html"))
            status = "正文" if content_len > 200 else ("摘要" if has_summary else "跳过")
            logger.info(
                "  [%s] %s | %s | %s字",
                status,
                (report.get("orgName") or "")[:15],
                (report.get("title") or "")[:50],
                content_len if content_len > 200 else (len(detail.get("summary_html", "")) if detail else 0),
            )
        saved = sum(
            1
            for r in reports
            if (d := details.get(r["docId"]))
            and (d.get("content") or d.get("summary_html"))
        )

    result = {
        "status": "success",
        "total": total_reports,
        "saved": saved,
        "skipped_existing": len(existing_msg_ids),
        "date": datetime.now(CST).strftime("%Y-%m-%d"),
    }
    logger.info("完成: %s", result)
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="发现报告爬虫")
    parser.add_argument("--limit", type=int, default=50, help="最大篇数")
    parser.add_argument("--dry-run", action="store_true", help="预览不写库")
    parser.add_argument("--date", help="指定日期 YYYY-MM-DD（默认今天）")
    args = parser.parse_args()

    result = run(limit=args.limit, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()
