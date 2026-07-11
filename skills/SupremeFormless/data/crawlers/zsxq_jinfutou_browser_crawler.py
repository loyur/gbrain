#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""金斧头/短评&信息知识星球爬虫（HTTP API + 浏览器回退）。

优先使用 HTTP API 模式（读取 ~/.config/zsxq_cookies.json 中的
zsxq_access_token），直接调用知识星球 API 分页获取全量帖子。
HTTP API 失败时回退到 Playwright 浏览器模式（CDP/persistent context）。

数据源依赖：
  - HTTP API 模式：~/.config/zsxq_cookies.json 中的 access_token
  - 浏览器模式：Chrome 中保持知识星球的登录态（Cookie）

用法：
  # 干跑测试
  python3 zsxq_jinfutou_browser_crawler.py --limit 10 --dry-run
  # 小批量抓取
  python3 zsxq_jinfutou_browser_crawler.py --limit 50
  # 强制浏览器模式
  python3 zsxq_jinfutou_browser_crawler.py --limit 50 --browser-only
  # 全量回补（大量页面）
  python3 zsxq_jinfutou_browser_crawler.py --max-scrolls 500 --verbose
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from playwright.sync_api import sync_playwright
import urllib.parse
import urllib.request
import urllib.error


from skills.SupremeFormless.data.crawlers.zsxq_api_crawler import ZsxqImporter
from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import ZsxqAttachmentExtractor

logger = logging.getLogger(__name__)

# ── 配置 ──
# ── source 配置 ──
ZSXQ_SOURCES = [
    {"id": "28851184124151", "name": "金斧头"},
    {"id": "48418411254128", "name": "短评&信息"},
]

# 默认使用第一个 source（兼容单 group 调用）
DEFAULT_SOURCE = ZSXQ_SOURCES[0]
GROUP_ID = DEFAULT_SOURCE["id"]
GROUP_NAME = DEFAULT_SOURCE["name"]
GROUP_URL = f"https://wx.zsxq.com/group/{GROUP_ID}"
API_BASE = "https://api.zsxq.com/v2"
API_TOPICS_URL = f"{API_BASE}/groups/{GROUP_ID}/topics"
COOKIE_PATH = Path.home() / ".config" / "zsxq_cookies.json"
CHROME_USER_DATA_DIR = Path.home() / "Library/Application Support/Google/Chrome/Default"

DEFAULT_LIMIT = int(os.environ.get("JINFUTOU_ZSXQ_LIMIT", "120"))
SCROLL_PAUSE = 2.0
CONSECUTIVE_STOP = 10
API_PAGE_SIZE = 20
API_REQUEST_DELAY = 2.0  # seconds between API pages (increased to avoid 1059 internal errors)
SKIP_PREPROCESS = os.environ.get(
    "JINFUTOU_SKIP_PREPROCESS", "1"
).strip().lower() in {"1", "true", "yes"}
AUTO_BACKFILL_PREPROCESS = os.environ.get(
    "JINFUTOU_AUTO_BACKFILL_PREPROCESS", "1"
).strip().lower() in {"1", "true", "yes"}
AUTO_BACKFILL_LIMIT = int(os.environ.get("JINFUTOU_AUTO_BACKFILL_LIMIT", "500"))
AUTO_BACKFILL_BLOCK_ON_FAIL = os.environ.get(
    "JINFUTOU_AUTO_BACKFILL_BLOCK_ON_FAIL", "0"
).strip().lower() in {"1", "true", "yes"}

SKIP_TEXT_MARKERS = ("实时资讯", "调研日程")
SKIP_TAG_KEYWORDS = (
    "实时资讯", "卖方私信", "段子总结", "录音", "录音摘要",
    "金斧头涨幅榜", "调研日程", "日程汇总",
)
TAG_FIELD_KEYS = ("tags", "topic_tags", "tag_list", "tag_names", "hashtags", "hash_tags")
HASHTAG_ENTITY_RE = re.compile(
    r"<e\b[^>]*type=[\"']hashtag[\"'][^>]*title=[\"']([^\"']+)[\"'][^>]*/?>"
)
HASH_TAG_RE = re.compile(r"#([^#\s]{1,40})#")
SKIP_ATTACHMENT_EXTENSIONS = {".mp3", ".pdf", ".docx", ".doc", ".txt"}


# ── 日程帖子过滤 ──

def _topic_body(topic: Dict[str, Any]) -> Dict[str, Any]:
    topic_type = topic.get("type") or topic.get("topic_type")
    if topic_type == "talk":
        return topic.get("talk") or topic.get("body") or topic
    if topic_type == "q&a":
        return topic.get("answer") or topic.get("question") or topic.get("body") or topic
    if topic_type == "solution":
        return topic.get("solution") or topic.get("body") or topic
    if topic_type == "task":
        return topic.get("task") or topic.get("body") or topic
    for key in ("talk", "answer", "question", "solution", "task"):
        value = topic.get(key)
        if isinstance(value, dict):
            return value
    return topic.get(topic_type) if topic_type and isinstance(topic.get(topic_type), dict) else topic.get("body") or topic


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for nested in value.values():
            yield from _iter_strings(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _iter_strings(nested)


def _topic_filter_text(topic: Dict[str, Any]) -> str:
    body = _topic_body(topic)
    fields = []
    for key in ("text", "description", "answer", "question", "topic_title", "title", "content"):
        value = body.get(key) if isinstance(body, dict) else None
        if isinstance(value, str) and value.strip():
            fields.append(value)
    if fields:
        return "\n".join(fields)
    return "\n".join(_iter_strings(body))


def _has_skip_text_marker(topic: Dict[str, Any]) -> bool:
    text = _topic_filter_text(topic)
    return any(marker in text for marker in SKIP_TEXT_MARKERS)


def _attachment_ext(file_meta: Dict[str, Any]) -> str:
    ext = str(file_meta.get("ext") or "").strip().lower()
    if ext:
        return ext if ext.startswith(".") else f".{ext}"
    name = str(file_meta.get("name") or "")
    return Path(name).suffix.lower()


def _has_skip_attachment(topic: Dict[str, Any]) -> bool:
    body = _topic_body(topic)
    extractor = ZsxqAttachmentExtractor()
    files = extractor.extract_attachment_meta(body) or extractor.extract_attachment_meta(topic)
    return any(_attachment_ext(file_meta) in SKIP_ATTACHMENT_EXTENSIONS for file_meta in files)


def _normalize_tag_text(value: Any) -> str:
    return urllib.parse.unquote(str(value or "")).strip().strip("#").strip()


def _tag_title(tag: Any) -> str:
    if isinstance(tag, str):
        return _normalize_tag_text(tag)
    if not isinstance(tag, dict):
        return ""
    for key in ("title", "name", "text", "tag_name", "label"):
        value = tag.get(key)
        if value:
            return _normalize_tag_text(value)
    return ""


def _tag_list_matches(tags: Any) -> bool:
    if isinstance(tags, (str, dict)):
        title = _tag_title(tags)
        return any(kw in title for kw in SKIP_TAG_KEYWORDS)
    if not isinstance(tags, (list, tuple)):
        return False
    return any(
        kw in _tag_title(t)
        for t in tags
        for kw in SKIP_TAG_KEYWORDS
    )


def _iter_topic_tag_values(topic: Dict[str, Any]):
    candidates = [topic]
    body = _topic_body(topic)
    if isinstance(body, dict) and body is not topic:
        candidates.append(body)
    for container in candidates:
        if not isinstance(container, dict):
            continue
        for key in TAG_FIELD_KEYS:
            if key in container:
                yield container.get(key)


def _iter_inline_hashtags(topic: Dict[str, Any]):
    for text in _iter_strings(topic):
        decoded = urllib.parse.unquote(text)
        for match in HASHTAG_ENTITY_RE.finditer(decoded):
            yield _normalize_tag_text(match.group(1))
        for match in HASH_TAG_RE.finditer(decoded):
            yield _normalize_tag_text(match.group(1))


def _has_skip_tag(topic: Dict[str, Any]) -> bool:
    if not SKIP_TAG_KEYWORDS:
        return False
    for tags in _iter_topic_tag_values(topic):
        if _tag_list_matches(tags):
            return True
    for tag_title in _iter_inline_hashtags(topic):
        if any(kw in tag_title for kw in SKIP_TAG_KEYWORDS):
            return True
    return False


def _is_schedule_topic(topic: Dict[str, Any]) -> bool:
    """判断帖子是否为日程类型，日程帖子不入库。"""
    topic_type = (topic.get("type") or topic.get("topic_type") or "").lower()
    if topic_type == "schedule":
        return True
    # 检查 topic body 中是否有日程特征
    body = _topic_body(topic)
    if isinstance(body, dict):
        # 知识星球日程帖通常有 schedule 字段
        if body.get("schedule") or body.get("calendar") or body.get("event"):
            return True
        text = (body.get("text") or "").lower()
        # 日程帖特征：短文本 + 包含时间/地点关键词且以日程模板开头
        if text.startswith("📅") or text.startswith("📅"):
            return True
    return False


def _filter_unwanted_topics(topics: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], Dict[str, int]]:
    """过滤掉金斧头不需要入库的帖子。"""
    filtered = []
    counts = {"schedule_filtered": 0, "text_marker_filtered": 0, "attachment_filtered": 0, "tag_filtered": 0}
    for t in topics:
        if _is_schedule_topic(t):
            counts["schedule_filtered"] += 1
            tid = t.get("topic_id") or t.get("id") or ""
            logger.debug("过滤日程帖子: topic_id=%s", tid)
            continue
        if _has_skip_text_marker(t):
            counts["text_marker_filtered"] += 1
            tid = t.get("topic_id") or t.get("id") or ""
            logger.debug("过滤实时资讯/调研日程帖子: topic_id=%s", tid)
            continue
        if _has_skip_tag(t):
            counts["tag_filtered"] += 1
            tid = t.get("topic_id") or t.get("id") or ""
            logger.debug("过滤标签帖子(卖方私信等): topic_id=%s", tid)
            continue
        if _has_skip_attachment(t):
            counts["attachment_filtered"] += 1
            tid = t.get("topic_id") or t.get("id") or ""
            logger.debug("过滤附件帖子: topic_id=%s", tid)
            continue
        filtered.append(t)
    return filtered, counts


def _merge_filter_counts(
    base: Dict[str, int], extra: Dict[str, int]
) -> Dict[str, int]:
    counts = dict(base)
    for key in ("schedule_filtered", "text_marker_filtered", "attachment_filtered", "tag_filtered"):
        counts[key] = int(counts.get(key, 0)) + int(extra.get(key, 0))
    return counts


# ── 附件处理已剥离 ──
# 图片下载/OCR、PDF下载/提取/OCR、内容增强等逻辑已全部迁移到独立附件处理流水线：
# 爬虫本体只负责文本抓取与入库；文档/音频附件帖在入库前过滤。

# ── 存储 ──

def _dedupe_topics(topics: List[Dict[str, Any]], *, limit: int) -> tuple[List[Dict[str, Any]], int]:
    """按 topic_id 去重，并限制提交给入库器的数量。"""
    if limit <= 0:
        return [], 0

    selected: List[Dict[str, Any]] = []
    duplicates = 0
    seen_ids: set[str] = set()

    for raw in topics:
        tid = str(raw.get("topic_id") or raw.get("id") or "")
        if not tid:
            continue
        if tid in seen_ids:
            duplicates += 1
            continue
        seen_ids.add(tid)
        selected.append(raw)
        if len(selected) >= limit:
            break

    return selected, duplicates


def _select_import_topics(
    topics: List[Dict[str, Any]], *, limit: int
) -> tuple[List[Dict[str, Any]], int, Dict[str, int], int]:
    """先过滤不需要的帖子，再按 topic_id 去重并应用 import limit。"""
    filtered, filter_counts = _filter_unwanted_topics(topics)
    selected, duplicates = _dedupe_topics(filtered, limit=limit)
    return selected, duplicates, filter_counts, len(filtered)


def _dry_run_import_stats(topics: List[Dict[str, Any]], *, group_id: str = GROUP_ID, group_name: str = GROUP_NAME) -> Dict[str, Any]:
    importer = ZsxqImporter(group_id=group_id, group_name=group_name, early_exit_threshold=CONSECUTIVE_STOP, process_attachments=False)
    stats = {"fetched": len(topics), "saved": 0, "updated": 0, "skipped": 0, "failed": 0, "early_stopped": False}

    for raw in topics:
        try:
            post = importer.normalize_topic(raw, group_name=group_name)
            if not post or (importer.should_skip_post(post) and not post.files):
                stats["skipped"] += 1
            else:
                stats["saved"] += 1
        except Exception:
            stats["failed"] += 1
    return stats


def _import_topics_to_news_data(topics: List[Dict[str, Any]], *, dry_run: bool = False, skip_preprocess: bool = False, group_id: str = GROUP_ID, group_name: str = GROUP_NAME) -> Dict[str, Any]:
    """复用 zsxq-cli 的 ZsxqImporter，将内容写入同一张 news_data 表。

    附件处理已剥离到独立 cron，爬虫只入库文本元数据。
    """
    # Step 1: 过滤不需要入库的金斧头帖子
    topics, filter_counts = _filter_unwanted_topics(topics)
    if any(filter_counts.values()):
        logger.info("过滤帖子: %s", filter_counts)

    # Step 2: 入库（附件处理/OCR 已剥离到独立 cron，不在此处做）
    if dry_run:
        stats = _dry_run_import_stats(topics, group_id=group_id, group_name=group_name)
        stats.update(filter_counts)
        return stats

    importer = ZsxqImporter(group_id=group_id, group_name=group_name, early_exit_threshold=CONSECUTIVE_STOP, skip_preprocess=skip_preprocess, process_attachments=False)
    stats = importer.import_topics(topics, skip_existing=True, group_name=group_name)
    stats.update(filter_counts)
    return stats


def _apply_import_stats(result: Dict[str, Any], stats: Dict[str, Any], duplicates: int = 0) -> None:
    result["items_saved"] = int(stats.get("saved", 0)) + int(stats.get("updated", 0))
    result["items_skipped"] = int(stats.get("skipped", 0)) + duplicates
    result["items_failed"] += int(stats.get("failed", 0))
    result["schedule_filtered"] = int(stats.get("schedule_filtered", 0))
    result["text_marker_filtered"] = int(stats.get("text_marker_filtered", 0))
    result["attachment_filtered"] = int(stats.get("attachment_filtered", 0))
    result["tag_filtered"] = int(stats.get("tag_filtered", 0))


# ── 异步补预处理 ──

def _resolve_backfill_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if dsn:
        return dsn
    try:
        from skills.SupremeFormless.core.settings import get_db_url, load_project_env

        load_project_env()
        dsn = os.environ.get("DATABASE_URL", "").strip()
        return dsn or get_db_url()
    except Exception:
        return ""


def _backfill_preprocess(*, limit: int = 500, group_name: str = GROUP_NAME, dry_run: bool = False) -> int:
    """对已入库但未预处理的知识星球记录，异步补跑 8B LLM 预处理。

    通过环境变量 JINFUTOU_SKIP_PREPROCESS=1 入库的记录，extended_fields 中
    缺少 llm_preprocess 键。本函数批量找出这些记录并补预处理。

    Args:
        limit: 最多补跑记录数。
        group_name: 限定补跑的 group_name。
        dry_run: True 时仅输出将要补跑哪些记录，不调用 LLM，不写库。

    Returns:
        0 = 全部成功或无需补跑；1 = 有失败记录。
    """
    import psycopg
    from skills.SupremeFormless.core.framework.models import NewsItem
    from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item

    dsn = _resolve_backfill_dsn()
    if not dsn:
        print("ERROR: database DSN not configured, cannot backfill")
        return 1

    CHECKPOINT_EVERY = 10
    conn = psycopg.connect(dsn)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, msg_id, title, content, source, category, stock_codes, stock_names,
                   url, source_url, images, extended_fields AS extra
              FROM news_data
             WHERE source = '知识星球'
               AND group_name = %s
               AND (extended_fields IS NULL
                    OR NOT (extended_fields ? 'llm_preprocess'))
             ORDER BY pub_date DESC
             LIMIT %s
            """,
            (group_name, limit),
        )
        rows = cur.fetchall()
        if not rows:
            print("✅ 无需补预处理，所有记录已处理")
            return 0

        total = len(rows)
        if dry_run:
            print(f"🔎 [DRY-RUN] 找到 {total} 条待补预处理记录，仅打印不调用 LLM、不写库")
            for idx, row in enumerate(rows, start=1):
                row_id, msg_id, *_ = row
                print(f"  · [{idx}/{total}] id={row_id} msg_id={msg_id or ''}")
            return 0

        print(f"📦 找到 {total} 条待补预处理记录")
        success = 0
        failed = 0
        last_error_type: Optional[str] = None
        batch_start = time.monotonic()
        total_checkpoints: dict[str, float] = {"preprocess_ms": 0.0, "db_write_ms": 0.0}
        for idx, row in enumerate(rows, start=1):
            row_id, msg_id, title, content, source, category, stock_codes, stock_names, url, source_url, images, extra = row
            item_started = time.monotonic()
            error_type: Optional[str] = None
            try:
                item_extra = dict(extra) if isinstance(extra, dict) else {}
                if stock_names:
                    item_extra.setdefault("stock_names", list(stock_names))
                if source_url:
                    item_extra.setdefault("source_url", source_url)
                if images:
                    item_extra.setdefault("images", images)
                item = NewsItem(
                    msg_id=msg_id or "",
                    source=source or "",
                    title=title or "",
                    content=content or "",
                    stock_codes=stock_codes or [],
                    url=url or "",
                    extra=item_extra,
                )
                preprocess_started = time.monotonic()
                preprocess_news_item(item, source_name="zsxq")
                preprocess_elapsed_ms = (time.monotonic() - preprocess_started) * 1000.0
                total_checkpoints["preprocess_ms"] += preprocess_elapsed_ms

                # 写回 extended_fields
                write_started = time.monotonic()
                cur.execute(
                    "UPDATE news_data SET extended_fields = %s WHERE id = %s",
                    (psycopg.types.json.Jsonb(item.extra), row_id),
                )
                conn.commit()
                total_checkpoints["db_write_ms"] += (time.monotonic() - write_started) * 1000.0
                success += 1
                item_elapsed_ms = (time.monotonic() - item_started) * 1000.0
                logger.info(
                    "backfill progress [%d/%d] success id=%s msg_id=%s preprocess_ms=%.1f total_ms=%.1f",
                    idx, total, row_id, msg_id or "", preprocess_elapsed_ms, item_elapsed_ms,
                )
                print(
                    f"  ✓ [{idx}/{total}] id={row_id} msg_id={msg_id or ''} "
                    f"preprocess={preprocess_elapsed_ms:.0f}ms total={item_elapsed_ms:.0f}ms"
                )
            except Exception as e:
                item_elapsed_ms = (time.monotonic() - item_started) * 1000.0
                error_type = type(e).__name__
                last_error_type = error_type
                logger.warning(
                    "backfill failed [%d/%d] id=%s msg_id=%s error_type=%s "
                    "failed_count=%d total_ms=%.1f err=%s",
                    idx, total, row_id, msg_id or "", error_type, failed + 1, item_elapsed_ms, e,
                )
                print(
                    f"  ✗ [{idx}/{total}] id={row_id} msg_id={msg_id or ''} "
                    f"error_type={error_type} failed_count={failed + 1} total={item_elapsed_ms:.0f}ms err={e}"
                )
                try:
                    conn.rollback()
                except Exception:
                    pass

            # 检查点输出：每 N 条或最后一条
            if idx % CHECKPOINT_EVERY == 0 or idx == total:
                elapsed_s = time.monotonic() - batch_start
                avg_s = elapsed_s / idx if idx else 0.0
                remaining = max(0, total - idx)
                eta_s = avg_s * remaining
                logger.info(
                    "backfill checkpoint [%d/%d] success=%d failed=%d last_error_type=%s "
                    "preprocess_total_ms=%.1f db_write_total_ms=%.1f elapsed_s=%.1f eta_s=%.1f",
                    idx, total, success, failed, last_error_type or "-",
                    total_checkpoints["preprocess_ms"],
                    total_checkpoints["db_write_ms"],
                    elapsed_s, eta_s,
                )
                print(
                    f"  📍 checkpoint [{idx}/{total}] success={success} failed={failed} "
                    f"last_error={last_error_type or '-'} "
                    f"preprocess_total={total_checkpoints['preprocess_ms']:.0f}ms "
                    f"db_write_total={total_checkpoints['db_write_ms']:.0f}ms "
                    f"elapsed={elapsed_s:.1f}s eta={eta_s:.1f}s"
                )

        total_elapsed = time.monotonic() - batch_start
        print(
            f"✅ 补预处理完成: 成功 {success}, 失败 {failed}, "
            f"总耗时 {total_elapsed:.1f}s "
            f"(preprocess_total={total_checkpoints['preprocess_ms']:.0f}ms, "
            f"db_write_total={total_checkpoints['db_write_ms']:.0f}ms, "
            f"avg={total_elapsed / total:.2f}s/条)"
        )
        logger.info(
            "backfill finished total=%d success=%d failed=%d elapsed_s=%.1f last_error_type=%s",
            total, success, failed, total_elapsed, last_error_type or "-",
        )
        return 0 if failed == 0 else 1
    finally:
        conn.close()


# ── HTTP API 模式 ──

def _load_access_token() -> Optional[str]:
    """从 ~/.config/zsxq_cookies.json 读取 access_token。"""
    if not COOKIE_PATH.exists():
        logger.debug("Cookie 文件不存在: %s", COOKIE_PATH)
        return None
    try:
        data = json.loads(COOKIE_PATH.read_text())
        token = data.get("zsxq_access_token", "")
        if token:
            logger.info("从 %s 读取到 access_token", COOKIE_PATH)
            return token
    except Exception as e:
        logger.warning("读取 cookie 文件失败: %s", e)
    return None


def _fetch_api_page(access_token: str, *, end_time: Optional[str] = None, retries: int = 2, group_id: str = GROUP_ID) -> Optional[Dict[str, Any]]:
    """调用知识星球 API 获取一页帖子，带重试。"""
    params = [("scope", "all"), ("count", str(API_PAGE_SIZE))]
    if end_time:
        params.append(("end_time", end_time))

    topics_url = f"{API_BASE}/groups/{group_id}/topics"
    query = "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in params)
    url = f"{topics_url}?{query}"

    for attempt in range(retries + 1):
        x_t = str(int(time.time() * 1000))
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Cookie": f"zsxq_access_token={access_token}",
            "x-t": x_t,
            "Referer": f"https://wx.zsxq.com/group/{group_id}",
            "Origin": "https://wx.zsxq.com",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })

        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read())
                if body.get("succeeded"):
                    return body.get("resp_data") or {}
                else:
                    error_code = body.get("code")
                    error_msg = body.get("error", "unknown")
                    if attempt < retries and error_code in (1059, 1001):
                        logger.debug("API 暂时错误 (code=%s), 重试 (%d/%d): %s",
                                     error_code, attempt + 1, retries, error_msg)
                        time.sleep(3 * (attempt + 1))
                        continue
                    logger.warning("API 返回失败: code=%s error=%s",
                                   error_code, error_msg)
                    return None
        except urllib.error.HTTPError as e:
            if attempt < retries:
                logger.debug("API HTTP 错误 %d, 重试 (%d/%d)", e.code, attempt + 1, retries)
                time.sleep(3 * (attempt + 1))
                continue
            logger.warning("API HTTP 错误: %d %s", e.code, e.reason)
            return None
        except Exception as e:
            if attempt < retries:
                logger.debug("API 请求异常, 重试 (%d/%d): %s", attempt + 1, retries, e)
                time.sleep(3 * (attempt + 1))
                continue
            logger.warning("API 请求异常: %s", e)
            return None
    return None


def _crawl_via_api(*, limit: int = DEFAULT_LIMIT, dry_run: bool = False, skip_preprocess: bool = False, group_id: str = GROUP_ID, group_name: str = GROUP_NAME) -> Dict[str, Any]:
    """HTTP API 模式爬取。使用 create_time 分页遍历，直到达到 limit 或无更多数据。

    知识星球 API 分页机制：resp_data 中不返回 has_more / next_end_time。
    需要用每页最后一帖的 create_time 作为下一页的 end_time 参数来翻页。
    当返回空 topics 或重复 topic_id 时停止。
    """
    result: Dict[str, Any] = {
        "status": "pending",
        "mode": "http_api",
        "group_id": group_id,
        "group_name": group_name,
        "items_found": 0,
        "items_saved": 0,
        "items_skipped": 0,
        "items_failed": 0,
        "pages_fetched": 0,
        "schedule_filtered": 0,
        "text_marker_filtered": 0,
        "attachment_filtered": 0,
        "tag_filtered": 0,
        "note": "",
    }

    access_token = _load_access_token()
    if not access_token:
        result.update({"status": "error", "note": "无 access_token，需回退浏览器模式"})
        return result

    all_raw: List[Dict[str, Any]] = []
    end_time: Optional[str] = None
    pages = 0
    seen_topic_ids: set = set()
    consecutive_empty = 0
    selected_topics: List[Dict[str, Any]] = []
    duplicates = 0
    filter_counts = {"schedule_filtered": 0, "text_marker_filtered": 0, "attachment_filtered": 0, "tag_filtered": 0}
    eligible_found = 0
    # page-level 退避重试：_fetch_api_page 内部已有 2 次 3s/6s 退避，
    # 但知识星球 code=1059 等服务端瞬时抖动可能持续更久（实测第 1 页成功、第 2 页失败）。
    # 页内重试全失败后，再等 10s 重试一次整个翻页请求，覆盖更长的恢复窗口。
    page_failures = 0
    PAGE_RETRY_MAX = int(os.environ.get("SF_ZSXQ_API_PAGE_RETRY", "1"))
    PAGE_RETRY_DELAY = float(os.environ.get("SF_ZSXQ_API_PAGE_RETRY_DELAY", "10"))

    while len(selected_topics) < limit:
        page_data = _fetch_api_page(access_token, end_time=end_time, group_id=group_id)
        if page_data is None:
            page_failures += 1
            if page_failures <= PAGE_RETRY_MAX:
                logger.warning("[API] 第 %d 页请求失败，%ds 后 page-level 重试 (%d/%d)",
                               pages + 1, PAGE_RETRY_DELAY, page_failures, PAGE_RETRY_MAX)
                time.sleep(PAGE_RETRY_DELAY)
                continue
            logger.warning("[API] 第 %d 页请求失败（已重试 %d 次），停止", pages + 1, page_failures - 1)
            break
        page_failures = 0

        topics = page_data.get("topics", [])
        pages += 1

        if not topics:
            consecutive_empty += 1
            logger.info("[API] 第 %d 页无帖子 (consecutive_empty=%d)", pages, consecutive_empty)
            if consecutive_empty >= 2:
                logger.info("[API] 连续空页，停止")
                break
            continue
        consecutive_empty = 0

        # 检查是否有新帖子
        new_topics = []
        for t in topics:
            tid = str(t.get("topic_id") or t.get("id") or "")
            if tid and tid not in seen_topic_ids:
                seen_topic_ids.add(tid)
                new_topics.append(t)

        all_raw.extend(new_topics)
        selected_topics, duplicates, filter_counts, eligible_found = _select_import_topics(all_raw, limit=limit)
        logger.debug("[API] 第 %d 页: +%d 新/%d 总 (累计=%d, end_time=%s)",
                     pages, len(new_topics), len(topics), len(all_raw),
                     end_time[:20] if end_time else "")

        # 使用最后一帖的 create_time 作为下一页游标
        last_topic = topics[-1]
        next_cursor = last_topic.get("create_time", "")
        if not next_cursor or next_cursor == end_time:
            logger.info("[API] 游标无变化或为空，停止")
            break
        if not new_topics:
            logger.info("[API] 本页无新帖子（全部已存在），停止")
            break
        end_time = next_cursor

        result["pages_fetched"] = pages
        logger.info("[API] 进度: page=%d eligible=%d/%d limit raw=%d", pages, len(selected_topics), limit, len(all_raw))
        time.sleep(API_REQUEST_DELAY)

    if not selected_topics and all_raw:
        selected_topics, duplicates, filter_counts, eligible_found = _select_import_topics(all_raw, limit=limit)

    result["items_found"] = eligible_found
    logger.info("[API] 共 %d 页，%d 条原始帖子，%d 条可入库帖子", pages, len(all_raw), eligible_found)

    stats = _import_topics_to_news_data(selected_topics, dry_run=dry_run, skip_preprocess=skip_preprocess, group_id=group_id, group_name=group_name)
    stats.update(_merge_filter_counts(filter_counts, stats))
    _apply_import_stats(result, stats, duplicates)
    result["status"] = "success"
    result["note"] = (
        f"API 模式: {pages} 页, 入库 {result['items_saved']} 条"
        if not dry_run else f"API 模式: {pages} 页, dry-run 可入库 {result['items_saved']} 条"
    )

    return result


# ── 页面操作 ──

def _intercept_api_topics(page, *, group_id: str = GROUP_ID) -> List[Dict[str, Any]]:
    """拦截 api.zsxq.com 返回的 topics。"""
    captured: List[Dict[str, Any]] = []

    def on_response(response):
        url = response.url
        # Match both old pub-api and new api.zsxq.com topics endpoints
        is_topics = (
            ("api.zsxq.com" in url and f"/groups/{group_id}/topics" in url and "sticky" not in url and "tasks" not in url)
            or ("pub-api.zsxq.com" in url and "/groups/" in url)
        )
        if is_topics and response.status == 200:
            try:
                if "json" not in (response.headers.get("content-type") or ""):
                    return
                data = response.json() or {}
                rd = data.get("resp_data")
                if not rd:
                    return
                topics = rd.get("topics", [])
                if topics:
                    captured.extend(topics)
                    logger.debug("API intercept: +%d topics (total=%d, has_more=%s)",
                                 len(topics), len(captured), rd.get("has_more"))
            except Exception:
                pass

    page.on("response", on_response)
    return captured


def _scroll_page(page, max_scrolls: int = 60):
    prev_heights: List[int] = []
    for i in range(max_scrolls):
        h = page.evaluate("document.body.scrollHeight")
        prev_heights.append(h)
        if len(prev_heights) >= 3 and len(set(prev_heights[-3:])) == 1:
            logger.debug("高度不变，停止滚动 (%d)", i)
            break
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(SCROLL_PAUSE)


# ── 主流程 ──

def crawl(*, limit: int = DEFAULT_LIMIT, dry_run: bool = False, max_scrolls: int = 60, skip_preprocess: bool = False, group_id: str = GROUP_ID, group_name: str = GROUP_NAME) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "status": "pending",
        "mode": "browser",
        "group_id": group_id,
        "group_name": group_name,
        "items_found": 0,
        "items_saved": 0,
        "items_skipped": 0,
        "items_failed": 0,
        "schedule_filtered": 0,
        "text_marker_filtered": 0,
        "attachment_filtered": 0,
        "tag_filtered": 0,
        "login_required": False,
        "note": "",
    }

    with sync_playwright() as pw:
        # 优先使用 CDP 连接；persistent context 仅在 Chrome 未运行时可用
        cdp_url = "http://localhost:9222"
        ctx = None
        browser = None
        try:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        except Exception:
            try:
                ctx = pw.chromium.launch_persistent_context(
                    user_data_dir=str(CHROME_USER_DATA_DIR),
                    headless=True,
                    channel="chrome",
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                browser = None
            except Exception as e:
                logger.error("CDP 和 persistent context 均失败: %s", e)
                result.update({"status": "error", "note": "Chrome 运行中但无法 CDP 连接；请关闭 Chrome 或开启 --remote-debugging-port=9222"})
                return result

        page = ctx.new_page()
        api_topics = _intercept_api_topics(page, group_id=group_id)

        group_url = f"https://wx.zsxq.com/group/{group_id}"
        page.goto(group_url, wait_until="domcontentloaded", timeout=30_000)
        time.sleep(5)  # Give more time for API calls to fire

        # 登录检测：进入登录页 = 未登录
        body_text = page.inner_text("body") or ""
        # 公开页面有 "加入星球" 字样，登录页只有 "登录知识星球"
        is_login = ("登录知识星球" in body_text) and ("加入星球" not in body_text)
        if is_login:
            logger.warning("Chrome Profile 未登录知识星球")
            result.update({"status": "login_required", "login_required": True,
                           "note": "请在 Chrome 中登录 wx.zsxq.com 后重试"})
            ctx.close()
            return result

        # 等待内容
        try:
            page.wait_for_selector('[class*="topic"], article, .content-area, .topic-item', timeout=8_000)
        except Exception:
            pass
        time.sleep(2)
        _scroll_page(page, max_scrolls=max_scrolls)

        all_raw = list(api_topics)
        logger.info("API 拦截到 %d 条原始帖子", len(all_raw))
        selected_topics, duplicates, filter_counts, eligible_found = _select_import_topics(all_raw, limit=limit)

        # 若不足，尝试 DOM 解析
        if eligible_found < limit:
            dom = page.evaluate("""() => {
                const rows = [];
                const links = document.querySelectorAll('a[href*="/topic/"]');
                const seen = new Set();
                links.forEach(link => {
                    const m = link.href.match(/topic\\/([\\w-]+)/);
                    if (!m || seen.has(m[1])) return;
                    seen.add(m[1]);
                    const parent = link.closest('[class*="topic"], article, li, div');
                    rows.push({topic_id: m[1], content: parent ? parent.innerText.trim().substring(0, 1000) : ''});
                });
                return rows;
            }""")
            api_ids = {str(t.get("topic_id") or t.get("id")) for t in all_raw}
            new_dom = [t for t in dom if str(t.get("topic_id", "")) not in api_ids]
            all_raw.extend(new_dom)
            logger.info("DOM 补充 %d 条 (总计 %d)", len(new_dom), len(all_raw))
            selected_topics, duplicates, filter_counts, eligible_found = _select_import_topics(all_raw, limit=limit)

        result["items_found"] = eligible_found

        stats = _import_topics_to_news_data(selected_topics, dry_run=dry_run, skip_preprocess=skip_preprocess, group_id=group_id, group_name=group_name)
        stats.update(_merge_filter_counts(filter_counts, stats))
        _apply_import_stats(result, stats, duplicates)
        result["status"] = "success"

        # 附注
        notes = []
        if result["items_saved"] == 0 and result["items_skipped"] > 0:
            notes.append("全部命中存量，无新帖")
        if len(all_raw) <= 6 and not is_login:
            notes.append("仅公开精选预览 (~6条)，非成员无法获取全量")
        if not notes:
            notes.append(
                f"入库 {result['items_saved']} 条"
                if not dry_run else f"dry-run 可入库 {result['items_saved']} 条"
            )
        result["note"] = "; ".join(notes)

        try:
            page.close()
        except Exception:
            pass
        if browser:
            browser.close()
        elif ctx:
            ctx.close()

    return result


# ── CLI ──

def _build_arg_parser():
    p = argparse.ArgumentParser(description="金斧头/短评&信息知识星球爬虫（HTTP API + 浏览器回退）")
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"最多保存条数，默认 {DEFAULT_LIMIT}")
    p.add_argument("--max-scrolls", type=int, default=60, help="最大滚动次数（浏览器模式），默认 60")
    p.add_argument("--browser-only", action="store_true", help="强制浏览器模式，跳过 HTTP API")
    p.add_argument("--group-id", type=str, default=None, help="只爬指定 group_id（默认爬金斧头）")
    p.add_argument("--skip-preprocess", action="store_true", help="跳过 8B LLM 预处理（加速入库）")
    p.add_argument("--backfill-preprocess", action="store_true", help="异步补预处理：对已入库但未预处理的记录跑 8B LLM")
    p.add_argument("--dry-run", action="store_true", help="仅解析不保存")
    p.add_argument("--verbose", "-v", action="store_true")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="[%(levelname)s] %(asctime)s %(message)s",
        datefmt="%H:%M:%S",
    )
    for lib in ("playwright", "urllib3", "httpx", "httpcore", "asyncio"):
        logging.getLogger(lib).setLevel(logging.WARNING)

    effective_skip_preprocess = args.skip_preprocess or SKIP_PREPROCESS
    print(f"金斧头/短评&信息爬虫: limit={args.limit}  browser_only={args.browser_only}  dry_run={args.dry_run}  skip_preprocess={effective_skip_preprocess}")
    print("入库目标: PostgreSQL news_data（复用 ZsxqImporter / zsxq-cli）")
    print("附件处理: 文档/音频附件帖已过滤，不抓取 MP3/PDF/DOC/DOCX/TXT")

    # ── 异步补预处理模式 ──
    if args.backfill_preprocess:
        backfill_group_name = GROUP_NAME
        if args.group_id:
            matched_source = next((s for s in ZSXQ_SOURCES if s["id"] == args.group_id), None)
            if matched_source is None:
                print(f"⚠️  指定的 group_id={args.group_id} 不在 ZSXQ_SOURCES 中")
                return 1
            backfill_group_name = matched_source["name"]
        return _backfill_preprocess(limit=args.limit, group_name=backfill_group_name, dry_run=args.dry_run)

    # ── 遍历 source group ──
    sources_to_crawl = ZSXQ_SOURCES
    if args.group_id:
        # 如果指定了单个 group_id，只爬该 group
        sources_to_crawl = [s for s in ZSXQ_SOURCES if s["id"] == args.group_id]
        if not sources_to_crawl:
            print(f"⚠️  指定的 group_id={args.group_id} 不在 ZSXQ_SOURCES 中")
            return 1

    overall_rc = 0
    for source in sources_to_crawl:
        src_gid = source["id"]
        src_gname = source["name"]
        print(f"\n{'='*60}\n📦 爬取 group: {src_gname} ({src_gid})\n{'='*60}")
        crawl_start = time.time()

        # 优先 HTTP API 模式
        result = None
        if not args.browser_only:
            print("\n🌐 尝试 HTTP API 模式...")
            result = _crawl_via_api(limit=args.limit, dry_run=args.dry_run, skip_preprocess=effective_skip_preprocess, group_id=src_gid, group_name=src_gname)
            if result.get("status") == "success" and result.get("items_found", 0) > 0:
                print("✅ HTTP API 模式成功")
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"⚠️  HTTP API 失败或无数据: {result.get('note', 'unknown')}")
                result = None

        # 回退到浏览器模式（API 无数据、失败、或被限流时）
        if result is None:
            print("\n🖥  回退浏览器模式...")
            result = crawl(limit=args.limit, dry_run=args.dry_run, max_scrolls=args.max_scrolls, skip_preprocess=effective_skip_preprocess, group_id=src_gid, group_name=src_gname)
            result["mode"] = "browser"

        crawl_elapsed = time.time() - crawl_start
        print(f"⏱  爬取+入库总耗时: {crawl_elapsed:.1f}s")

        print(json.dumps(result, ensure_ascii=False, indent=2))

        if args.dry_run:
            print(f"\n[DRY-RUN] 找到 {result['items_found']} 条, 未保存")
        elif result.get("login_required"):
            print("\n请在 Chrome 中登录知识星球后重试。")

        # ── 自动补预处理（入库成功后触发） ──
        backfill_rc = 0
        effective_auto_backfill = AUTO_BACKFILL_PREPROCESS and not args.dry_run and not args.backfill_preprocess
        if effective_auto_backfill and result.get("status") == "success" and result.get("items_saved", 0) > 0:
            backfill_start = time.time()
            backfill_limit = AUTO_BACKFILL_LIMIT
            print(f"\n🔄 自动补预处理 group={src_gname} (limit={backfill_limit})...")
            logger.info("自动补预处理开始: group=%s limit=%d", src_gname, backfill_limit)
            try:
                backfill_rc = _backfill_preprocess(limit=backfill_limit, group_name=src_gname)
            except Exception as e:
                logger.error("自动补预处理异常: %s", e)
                backfill_rc = 1
            backfill_elapsed = time.time() - backfill_start
            backfill_note = f"补预处理耗时={backfill_elapsed:.1f}s rc={backfill_rc}"
            print(f"⏱  {backfill_note}")
            logger.info("自动补预处理完成: %s", backfill_note)

            if backfill_rc != 0 and AUTO_BACKFILL_BLOCK_ON_FAIL:
                print("❌ 补预处理失败且 AUTO_BACKFILL_BLOCK_ON_FAIL=1，以失败退出")
                return 1
        elif effective_auto_backfill:
            skip_reason = "no_new_items" if result.get("status") == "success" else f"status={result.get('status')}"
            logger.info("自动补预处理跳过: %s", skip_reason)

        base_rc = 2 if result.get("login_required") else (0 if result["status"] == "success" else 1)
        if base_rc == 0 and backfill_rc != 0 and AUTO_BACKFILL_BLOCK_ON_FAIL:
            return 1
        if base_rc != 0:
            overall_rc = base_rc

    return overall_rc


if __name__ == "__main__":
    raise SystemExit(main())
