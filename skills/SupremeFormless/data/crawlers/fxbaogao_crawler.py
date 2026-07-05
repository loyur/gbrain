#!/usr/bin/env python3
"""发现报告（fxbaogao.com）爬虫 — 基于 fxbaogao CLI 获取当日热门研报。

运行：python3 fxbaogao_crawler.py [--limit 180] [--dry-run]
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

# ── HYBRID 抓取策略 ──────────────────────────────────────────
# 三段式：空词全局 + 机构轮询 + 关键词补充。空词/机构搜索已验证可用（2026-06-28）。
EMPTY_SEARCH_ENABLED = True   # 是否跑空词全局搜索（stage 1）

# 机构轮询（stage 2）：当日活跃核心 + 头部机构补充，共 47 家
# ⚠️ 定期维护提示：此列表应每季度审查一次，增减机构以保持覆盖面。
#    可用 --list-orgs 查看当前列表。
ORG_POLL_NAMES = [
    # 当日活跃核心（22家，6/28实测>0）
    "国泰君安证券", "华泰期货", "东吴证券", "国金证券", "国盛证券",
    "东方证券", "五矿期货", "东证期货", "开源证券", "南华期货",
    "信达证券", "浙商证券", "中泰证券", "华创证券", "华鑫证券",
    "格林大华期货", "国信证券", "国联民生证券", "西部证券", "太平洋证券",
    "财信证券", "中银国际",
    # 头部机构补充（当日可能0，但整体有效）
    "中信证券", "华泰证券", "招商证券", "国泰海通证券", "广发证券",
    "申万宏源", "中金公司", "光大证券", "兴业证券", "方正证券",
    "长江证券", "财通证券", "天风证券", "民生证券", "东兴证券",
    "华西证券", "德邦证券", "东北证券", "山西证券", "华安证券",
    "万联证券", "华福证券", "东莞证券", "西南证券", "中银证券",
]

# 关键词补充（stage 3）：全赛道兜底，18 个
# ⚠️ 定期维护提示：此列表应每季度审查一次，跟随市场热点调整。
#    可用 --list-keywords 查看当前列表。
SUPPLEMENT_KEYWORDS = [
    "AI", "半导体", "新能源", "消费", "医药", "金融", "周期", "军工", "机器人",
    "汽车", "传媒", "房地产", "基建", "农业", "有色", "电子", "化工", "机械",
]

# detail paragraph 关键词 fallback（空词/机构命中报告无真实关键词时使用）
DETAIL_FALLBACK_KEYWORDS = ["最新", "行业", "投资", "摘要"]

FXBAOGAO_CLI = os.environ.get("FXBAOGAO_CLI", str(Path.home() / ".local" / "bin" / "fxbaogao"))
CLI_TIMEOUT = 30  # seconds per subprocess call
_EM_RE = re.compile(r"</?em>")


def _try_pdf_extract(pdf_url: str) -> str:
    """尝试下载 PDF 并提取文本。当前环境无 PDF 解析依赖，仅记录日志。"""
    # venv 中未安装 pymupdf/pdfplumber/fitz，无法实际提取 PDF
    logger.warning("pdf_fallback_unavailable: 缺少 pymupdf/pdfplumber 依赖，无法提取 PDF 文本")
    return ""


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


def _cst_window_ts(window_days: int = 1) -> tuple[int, int]:
    """Return (start_ts, end_ts) for a CST-aligned date window.

    start = (now(CST) - window_days) 00:00:00 CST
    end   = now(CST) 23:59:59 CST
    Both as Unix timestamps (seconds).
    """
    now_cst = datetime.now(CST)
    base = (now_cst - timedelta(days=window_days)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = now_cst.replace(hour=23, minute=59, second=59, microsecond=0)
    return int(base.timestamp()), int(end.timestamp())


def _in_cst_window(pub_ts: int | float | None, start_ts: int, end_ts: int) -> bool:
    """Return True when pub_ts falls within [start_ts, end_ts]."""
    if pub_ts is None:
        return False
    return start_ts <= pub_ts <= end_ts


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
    window_days: int = 1,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """HYBRID 三段式搜索 + CST 日期窗口过滤（不截断 limit，全量返回）。

    每篇报告携带：
      - matched_sources : 来源标记列表（如 ["empty", "org:东吴证券", "kw:AI"])
      - matched_keywords : 命中该报告的*真实非空*关键词（供 paragraph 使用）
      - matched_orgs : 命中该报告的机构名列表

    CLI 用 --time last{N}days 做 API 侧粗过滤；CST 日期窗口用于代码侧精确过滤。
    window_days: 回补天数（默认1=今天0点~23:59:59，设3可补抓3天内报告）。

    stats 字段：empty_raw/org_raw/keyword_raw（各阶段原始命中数）、
    empty_unique/org_unique/keyword_unique（各阶段*首次发现*的新报告数）、
    hybrid_unique（合并去重后总数）、active_orgs/zero_orgs（机构活跃度）、deduped（截断后）。
    """
    seen: dict[int, dict[str, Any]] = {}  # reportId -> report
    window_start_ts, window_end_ts = _cst_window_ts(window_days)
    time_arg = f"last{window_days}days"
    logger.info("CST 窗口: %s ~ %s (window_days=%d)", 
                datetime.fromtimestamp(window_start_ts, CST).strftime("%Y-%m-%d %H:%M"),
                datetime.fromtimestamp(window_end_ts, CST).strftime("%Y-%m-%d %H:%M"),
                window_days)
    stats = {
        "empty_raw": 0, "org_raw": 0, "keyword_raw": 0,
        "empty_unique": 0, "org_unique": 0, "keyword_unique": 0,
        "hybrid_unique": 0, "active_orgs": 0, "zero_orgs": 0,
        "deduped": 0,
    }

    def _ingest(
        items: list[dict[str, Any]],
        source_tag: str,
        kw: str | None = None,
        org: str | None = None,
    ) -> int:
        """把一批搜索结果并入 seen；返回本次*首次发现*的新报告数。"""
        newly = 0
        for item in items:
            pub_ts = _normalize_pub_ts(item.get("pubTime"))
            if not _in_cst_window(pub_ts, window_start_ts, window_end_ts):
                continue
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
                merged["matched_sources"] = []
                merged["matched_keywords"] = []
                merged["matched_orgs"] = []
                seen[rid] = merged
                newly += 1

            report = seen[rid]
            if source_tag not in report["matched_sources"]:
                report["matched_sources"].append(source_tag)
            if kw and kw not in report["matched_keywords"]:
                report["matched_keywords"].append(kw)
            if org and org not in report["matched_orgs"]:
                report["matched_orgs"].append(org)
        return newly

    # ── Stage 1: 空词全局搜索（1 次）──
    if EMPTY_SEARCH_ENABLED:
        resp = _run_cli(["search", "", "--time", time_arg, "--json"])
        if resp.get("code") == 0:
            items = resp.get("data") or []
            stats["empty_raw"] = len(items)
            stats["empty_unique"] = _ingest(items, "empty")
        else:
            logger.warning("空词全局搜索失败: %s", resp.get("msg", ""))

    # ── Stage 2: 机构轮询（47 次）──
    org_newly = 0
    for org in ORG_POLL_NAMES:
        resp = _run_cli(["search", "", "--org", org, "--time", time_arg, "--json"])
        if resp.get("code") != 0:
            logger.warning("机构搜索 '%s' 失败: %s", org, resp.get("msg", ""))
            stats["zero_orgs"] += 1
            continue
        items = resp.get("data") or []
        stats["org_raw"] += len(items)
        org_newly += _ingest(items, f"org:{org}", org=org)
        if len(items) > 0:
            stats["active_orgs"] += 1
        else:
            stats["zero_orgs"] += 1
    stats["org_unique"] = org_newly

    # ── Stage 3: 关键词补充（18 次）──
    kw_newly = 0
    for kw in SUPPLEMENT_KEYWORDS:
        resp = _run_cli(["search", kw, "--time", time_arg, "--json"])
        if resp.get("code") != 0:
            logger.warning("关键词搜索 '%s' 失败: %s", kw, resp.get("msg", ""))
            continue
        items = resp.get("data") or []
        stats["keyword_raw"] += len(items)
        kw_newly += _ingest(items, f"kw:{kw}", kw=kw)
    stats["keyword_unique"] = kw_newly

    stats["hybrid_unique"] = len(seen)
    # 不在此处截断 limit，留给调用方在 DB 去重后应用
    reports = sorted(seen.values(), key=lambda r: r.get("pubTime", 0), reverse=True)
    stats["deduped"] = -1  # placeholder, 由调用方填充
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


def _select_detail_keywords(report: dict[str, Any]) -> list[str]:
    """为 paragraph API 选择非空 keyword，带 fallback 链（改动4）。

    顺序：matched_keywords（真实词）→ industryName 拆分 → 标题中文词 → DETAIL_FALLBACK_KEYWORDS。
    保证返回非空列表（最多 2 个），避免 paragraph 空关键词触发 auth 错误。
    """
    # 1. 已命中的真实关键词
    kws = [k for k in (report.get("matched_keywords") or []) if k]
    if kws:
        return kws[:2]
    # 2. industryName 拆分（如 "电子设备/基础化工" → ["电子设备", "基础化工"]）
    industry = remove_nul_bytes(report.get("industryName") or "")
    if industry:
        parts = [p.strip() for p in re.split(r"[、,，/\s]+", industry) if p.strip()]
        if parts:
            return parts[:2]
    # 3. 标题中提取中文词（2~6 字，去重保序）
    title = remove_nul_bytes(report.get("title") or "")
    title_words = re.findall(r"[\u4e00-\u9fa5]{2,6}", title)
    if title_words:
        seen_w: set[str] = set()
        uniq = [w for w in title_words if not (w in seen_w or seen_w.add(w))]
        return uniq[:2]
    # 4. 兜底（DETAIL_FALLBACK_KEYWORDS 永远非空）
    return DETAIL_FALLBACK_KEYWORDS[:2]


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


def run(limit: int = 180, dry_run: bool = False, window_days: int = 1) -> dict[str, Any]:
    """主入口：HYBRID 三段式搜索 + paragraph 详情 + 入库。"""
    logger.info("发现报告爬虫启动（HYBRID）limit=%s dry_run=%s window_days=%s", limit, dry_run, window_days)

    # 1. HYBRID 三段式搜索（空词全局 + 机构轮询 + 关键词补充）
    reports, list_stats = _fetch_report_list_cli(window_days=window_days)
    logger.info(
        "HYBRID 抓取: empty(raw=%d,unique=%d) org(raw=%d,unique=%d,active=%d,zero=%d) "
        "kw(raw=%d,unique=%d) → hybrid_unique=%d",
        list_stats["empty_raw"], list_stats["empty_unique"],
        list_stats["org_raw"], list_stats["org_unique"],
        list_stats["active_orgs"], list_stats["zero_orgs"],
        list_stats["keyword_raw"], list_stats["keyword_unique"],
        list_stats["hybrid_unique"],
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

    # DB 去重后再截断 limit，保证 limit 配额全给新报告
    if len(reports) > limit:
        reports = reports[:limit]
        logger.info("DB 去重后截断至 limit=%d（去重前 %d 篇）", limit, total_reports - len(existing_msg_ids))
    list_stats["deduped"] = len(reports)

    # 3. 逐篇抓取详情（通过 paragraph API）
    details: dict[int, dict[str, Any] | None] = {}
    paragraph_keyword_calls = 0
    for idx, report in enumerate(reports):
        doc_id = report["docId"]
        if idx % 10 == 0:
            logger.info("进度: %d/%d", idx + 1, len(reports))
        search_paras = report.get("paragraphs")  # from search results
        detail_keywords = _select_detail_keywords(report)  # fallback 链保证非空（改动4）
        paragraph_keyword_calls += len(detail_keywords)
        detail = _fetch_detail_cli(doc_id, detail_keywords, search_paragraphs=search_paras)

        # Phase 3 改动1: detail 空结果 retry（间隔 1.5s 重试 1 次）
        if not detail:
            logger.info("detail 为空 doc_id=%s，1.5s 后 retry...", doc_id)
            time.sleep(1.5)
            detail = _fetch_detail_cli(doc_id, detail_keywords, search_paragraphs=search_paras)
            if not detail:
                logger.warning("detail_empty_after_retry doc_id=%s", doc_id)
            else:
                logger.info("detail retry 成功 doc_id=%s", doc_id)

        # Phase 3 改动2: PDF fallback（当 detail 仍为空且有 PDF 链接时尝试提取）
        if not detail and report.get("pdfUrl"):
            pdf_url = report["pdfUrl"]
            logger.info("尝试 PDF fallback doc_id=%s url=%s", doc_id, pdf_url)
            pdf_text = _try_pdf_extract(pdf_url)
            if pdf_text:
                detail = {"content": pdf_text, "summary_html": ""}
                logger.info("PDF fallback 成功 doc_id=%s (%d 字)", doc_id, len(pdf_text))
            else:
                logger.warning("PDF fallback 失败 doc_id=%s pdf_fallback_unavailable", doc_id)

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
            sources = ",".join(report.get("matched_sources") or [])
            logger.info(
                "  [%s] %s | %s | %s字 | src=%s",
                status,
                (report.get("orgName") or "")[:15],
                (report.get("title") or "")[:50],
                content_len if content_len > 200 else (len(detail.get("summary_html", "")) if detail else 0),
                sources,
            )
        saved = sum(
            1
            for r in reports
            if (d := details.get(r["docId"]))
            and (d.get("content") or d.get("summary_html"))
        )

    if total_reports > 0 and saved == 0:
        logger.warning(
            "⚠️ HYBRID 抓取到 %d 篇报告但 0 篇入库，请检查 detail/paragraph API 是否异常或 content 全空",
            total_reports,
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
    parser.add_argument("--limit", type=int, default=300, help="最大篇数")
    parser.add_argument("--dry-run", action="store_true", help="预览不写库")
    parser.add_argument("--date", help="指定日期 YYYY-MM-DD（默认今天）")
    parser.add_argument("--window-days", type=int, default=1, help="回补天数（默认1=最近24h，设3可补抓3天内报告）")
    parser.add_argument("--list-orgs", action="store_true", help="打印当前机构列表并退出")
    parser.add_argument("--list-keywords", action="store_true", help="打印当前关键词列表并退出")
    args = parser.parse_args()

    if args.list_orgs:
        for org in ORG_POLL_NAMES:
            print(org)
        return
    if args.list_keywords:
        for kw in SUPPLEMENT_KEYWORDS:
            print(kw)
        return

    result = run(limit=args.limit, dry_run=args.dry_run, window_days=args.window_days)
    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()
