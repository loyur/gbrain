#!/usr/bin/env python3
"""Batch preprocess: 串行消费 news_data 中未预处理的条目。

用法:
    python3 preprocess_batch.py [--max-items 200] [--source zsxq] [--dry-run]
    SF_CRAWLER_PREPROCESS_BATCH_MODEL=bge-m3 python3 preprocess_batch.py   # 轻量模型优先
    SF_CRAWLER_PREPROCESS_BATCH_BACKEND=llama python3 preprocess_batch.py   # 覆盖后端

设计:
    - 从 PostgreSQL 查询 extended_fields->>'llm_preprocess' IS NULL 的条目
    - 串行调用 _preprocess_news_item() 逐条处理（无锁竞争）
    - SQLite 本地队列记录处理状态，支持断点续传
    - 轻量模型优先，失败自动 fallback 到 27B
    - 失败不阻断，记录后继续下一条
    - 输出 JSON 统计
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

# ── 路径 & 导入 ───────────────────────────────────────────────────────
WORKSPACE_ROOT = Path(__file__).resolve().parents[4]  # ~/workspace or ~
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

# Suppress noisy loggers before importing skill modules
for _lib in ("httpx", "httpcore", "urllib3", "asyncio", "playwright"):
    logging.getLogger(_lib).setLevel(logging.WARNING)

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] %(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("preprocess_batch")

from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import _preprocess_news_item
import psycopg
from psycopg.rows import dict_row

# ── 配置 ───────────────────────────────────────────────────────────────
HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
STATE_DIR = HERMES_HOME / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
QUEUE_DB_PATH = STATE_DIR / "preprocess_queue.db"

DEFAULT_MAX_ITEMS = 200
DEFAULT_LOOKBACK_HOURS = 2


# ── SQLite 队列管理 ────────────────────────────────────────────────────

def _init_queue_db() -> sqlite3.Connection:
    """确保队列 DB 和表存在。"""
    conn = sqlite3.connect(str(QUEUE_DB_PATH))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS preprocess_queue (
            msg_id TEXT PRIMARY KEY,
            source TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            started_at TEXT,
            finished_at TEXT,
            error TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_queue_status ON preprocess_queue(status)
    """)
    conn.commit()
    return conn


def _mark_pending(conn: sqlite3.Connection, msg_id: str, source: str = "") -> None:
    """标记为 pending（如不存在）。"""
    try:
        conn.execute(
            "INSERT OR IGNORE INTO preprocess_queue (msg_id, source, status) VALUES (?, ?, 'pending')",
            (msg_id, source),
        )
        conn.commit()
    except Exception:
        pass


def _mark_running(conn: sqlite3.Connection, msg_id: str) -> None:
    conn.execute(
        "UPDATE preprocess_queue SET status='running', started_at=datetime('now') WHERE msg_id=?",
        (msg_id,),
    )
    conn.commit()


def _mark_success(conn: sqlite3.Connection, msg_id: str) -> None:
    conn.execute(
        "UPDATE preprocess_queue SET status='success', finished_at=datetime('now'), error=NULL WHERE msg_id=?",
        (msg_id,),
    )
    conn.commit()


def _mark_failed(conn: sqlite3.Connection, msg_id: str, error: str) -> None:
    conn.execute(
        "UPDATE preprocess_queue SET status='failed', finished_at=datetime('now'), error=? WHERE msg_id=?",
        (error[:500], msg_id),
    )
    conn.commit()


def _is_processed(conn: sqlite3.Connection, msg_id: str) -> bool:
    row = conn.execute(
        "SELECT status FROM preprocess_queue WHERE msg_id=?", (msg_id,)
    ).fetchone()
    return row is not None and row[0] in ("success",)


# ── DB 查询 ────────────────────────────────────────────────────────────

def fetch_pending_items(
    max_items: int = DEFAULT_MAX_ITEMS,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    source_filter: str = "",
    min_len: int = 0,
    max_len: int = 0,
    queue_conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """从 PostgreSQL 查询待预处理条目。

    min_len/max_len（>0 生效）按 length(content) 过滤，用于把超长内容隔离到单独批次。
    """
    db_url = get_db_url()
    lookback = f"NOW() - INTERVAL '{lookback_hours} hours'"

    # Build source filter
    source_clause = ""
    params: list[Any] = []
    if source_filter:
        sources = [s.strip() for s in source_filter.split(",") if s.strip()]
        if len(sources) == 1:
            source_clause = "AND source = %s"
            params.append(sources[0])
        else:
            placeholders = ",".join(["%s"] * len(sources))
            source_clause = f"AND source IN ({placeholders})"
            params.extend(sources)

    # 长度过滤（用于隔离超长内容到单独批次）
    len_clause = ""
    if min_len > 0:
        len_clause += " AND length(content) >= %s"
        params.append(min_len)
    if max_len > 0:
        len_clause += " AND length(content) <= %s"
        params.append(max_len)

    query = f"""
        SELECT msg_id, title, content, pub_date, source, category, author,
               url, stock_codes, title_hash, extended_fields, created_at
        FROM news_data
        WHERE extended_fields->>'llm_preprocess' IS NULL
          AND created_at > {lookback}
          {source_clause}
          {len_clause}
        ORDER BY created_at ASC
        LIMIT %s
    """
    params.append(max_items)

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    # Filter out already-processed items via local queue
    result = []
    for row in rows:
        msg_id = row["msg_id"]
        if queue_conn and _is_processed(queue_conn, msg_id):
            continue
        result.append(row)
    return result


# ── 反序列化 NewsItem ─────────────────────────────────────────────────

def row_to_news_item(row: dict[str, Any]) -> NewsItem:
    """将 DB row 反序列化为 NewsItem。"""
    stock_codes = row.get("stock_codes") or []
    if isinstance(stock_codes, str):
        try:
            stock_codes = json.loads(stock_codes)
        except (json.JSONDecodeError, TypeError):
            stock_codes = []

    extra = row.get("extended_fields") or {}
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (json.JSONDecodeError, TypeError):
            extra = {}

    return NewsItem(
        msg_id=row["msg_id"],
        title=row.get("title") or "",
        content=row.get("content") or "",
        pub_date=row.get("pub_date"),
        source=row.get("source") or "",
        category=row.get("category") or "",
        author=row.get("author") or "",
        url=row.get("url") or "",
        stock_codes=stock_codes,
        title_hash=row.get("title_hash") or "",
        extra=extra,
    )


# ── 写回预处理结果到 DB ──────────────────────────────────────────────

def write_preprocess_result(item: NewsItem) -> bool:
    """将预处理结果写回 news_data.extended_fields。"""
    llm_result = item.extra.get("llm_preprocess")
    if not llm_result:
        return False

    db_url = get_db_url()
    # Build the merged extended_fields
    current_extra = item.extra.copy()
    # Remove input profile before storing (not needed in DB)
    current_extra.pop("llm_preprocess_input_profile", None)

    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE news_data
                SET extended_fields = coalesce(extended_fields, '{}'::jsonb) || %s::jsonb
                WHERE msg_id = %s
                  AND extended_fields->>'llm_preprocess' IS NULL
                """,
                (json.dumps(current_extra, ensure_ascii=False), item.msg_id),
            )
            conn.commit()
            return cur.rowcount > 0


# ── 轻量模型 fallback 逻辑 ────────────────────────────────────────────

def _setup_batch_environment() -> dict[str, str]:
    """设置 batch 环境变量（轻量模型优先 + fallback）。

    Returns:
        dict with original env values to restore later.
    """
    original = {}

    # 优先使用统一环境变量 SF_CRAWLER_PREPROCESS_BACKEND，
    # SF_CRAWLER_PREPROCESS_BATCH_BACKEND 保留做 fallback 兼容。
    batch_backend = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "").strip()
    if not batch_backend:
        batch_backend = os.environ.get("SF_CRAWLER_PREPROCESS_BATCH_BACKEND", "").strip()
    batch_model = os.environ.get("SF_CRAWLER_PREPROCESS_BATCH_MODEL", "").strip()

    if batch_backend:
        original["SF_CRAWLER_PREPROCESS_BACKEND"] = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "")
        os.environ["SF_CRAWLER_PREPROCESS_BACKEND"] = batch_backend
        logger.info("batch backend override: %s", batch_backend)

    if batch_model:
        original["SF_CRAWLER_PREPROCESS_MODEL_NAME"] = os.environ.get("SF_CRAWLER_PREPROCESS_MODEL_NAME", "")
        os.environ["SF_CRAWLER_PREPROCESS_MODEL_NAME"] = batch_model
        logger.info("batch model override: %s", batch_model)

    return original


def _try_with_env(
    item: NewsItem,
    source_name: str,
    env_overrides: dict[str, str],
) -> tuple[bool, str]:
    """尝试用当前环境预处理，成功返回 (True, "")，失败返回 (False, error_msg)。"""
    try:
        processed, success, retries = _preprocess_news_item(item, source_name=source_name)
        if success is True:
            return True, ""
        return False, "preprocess returned failure"
    except Exception as exc:
        return False, str(exc)


def _restore_env(original: dict[str, str]) -> None:
    """恢复原始环境变量。"""
    for key, val in original.items():
        if val:
            os.environ[key] = val
        else:
            os.environ.pop(key, None)


def preprocess_item_with_fallback(
    item: NewsItem,
    source_name: str,
) -> tuple[bool, str]:
    """尝试讯飞后端优先，失败则 fallback 到 27B。

    Returns (success, error_message).
    """
    # 优先使用统一环境变量 SF_CRAWLER_PREPROCESS_BACKEND，
    # SF_CRAWLER_PREPROCESS_BATCH_BACKEND 保留做 fallback 兼容。
    batch_backend = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "").strip()
    if not batch_backend:
        batch_backend = os.environ.get("SF_CRAWLER_PREPROCESS_BATCH_BACKEND", "").strip()
    batch_model = os.environ.get("SF_CRAWLER_PREPROCESS_BATCH_MODEL", "").strip()
    default_backend = os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", "remote")

    # If no lightweight model configured, just use default
    if not batch_model and not batch_backend:
        return _try_with_env(item, source_name, {})

    # Try lightweight model first
    orig_env = _setup_batch_environment()
    success, error = _try_with_env(item, source_name, orig_env)

    if success:
        _restore_env(orig_env)
        return True, ""

    logger.warning("lightweight model failed for %s: %s, falling back to default", item.msg_id, error)
    _restore_env(orig_env)

    # Fallback to default backend
    return _try_with_env(item, source_name, {})


# ── 主循环 ─────────────────────────────────────────────────────────────

def run_batch(
    max_items: int = DEFAULT_MAX_ITEMS,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    source_filter: str = "",
    min_len: int = 0,
    max_len: int = 0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """执行批量预处理。"""
    stats = {"success": 0, "failed": 0, "skipped": 0, "total": 0, "errors": []}
    start_time = time.monotonic()

    queue_conn = _init_queue_db()

    # Ensure preprocess is enabled for this batch run (we call _preprocess_news_item directly)
    # Don't set BATCH_MODE — we want actual processing
    os.environ["SF_CRAWLER_PREPROCESS_ENABLED"] = "1"
    if "SF_CRAWLER_PREPROCESS_BATCH_MODE" in os.environ:
        del os.environ["SF_CRAWLER_PREPROCESS_BATCH_MODE"]

    logger.info(
        "fetching pending items (max=%d, lookback=%dh, source=%s, min_len=%d, max_len=%d)",
        max_items, lookback_hours, source_filter or "*", min_len, max_len,
    )
    rows = fetch_pending_items(
        max_items=max_items,
        lookback_hours=lookback_hours,
        source_filter=source_filter,
        min_len=min_len,
        max_len=max_len,
        queue_conn=queue_conn,
    )
    stats["total"] = len(rows)
    logger.info("found %d pending items", len(rows))

    if dry_run:
        logger.info("DRY RUN: would process %d items", len(rows))
        for row in rows:
            logger.info("  - [%s] %s", row.get("source", "?"), row.get("msg_id", "?"))
        return {**stats, "dry_run": True}

    for i, row in enumerate(rows):
        msg_id = row["msg_id"]
        source = row.get("source", "")
        logger.info("[%d/%d] processing %s (source=%s)", i + 1, len(rows), msg_id, source)

        # Mark in local queue
        _mark_pending(queue_conn, msg_id, source)
        _mark_running(queue_conn, msg_id)

        # content 为空的脏数据：无语义可提取，skip 不调 LLM。
        # 必须写一个占位 llm_preprocess 到 PG，否则 PG 的 llm_preprocess IS NULL 会
        # 永远命中这些条目，count_pending 统计永远 >0，导致 daemon 误判有 pending
        # 却拉不到（被 _is_processed 跳过），触发死循环保护。
        content_text = (row.get("content") or "").strip()
        if not content_text:
            try:
                item = row_to_news_item(row)
                item.extra["llm_preprocess"] = {
                    "category": "empty",
                    "summary": "",
                    "keywords": [],
                    "relevance": 0,
                    "sentiment": "neutral",
                    "skipped_reason": "empty content",
                }
                write_preprocess_result(item)
            except Exception as exc:
                logger.warning("  - empty content write failed for %s: %s", msg_id, exc)
            _mark_success(queue_conn, msg_id)
            stats["skipped"] += 1
            logger.info("  - skipped %s (empty content)", msg_id)
            continue

        try:
            item = row_to_news_item(row)
            success, error = preprocess_item_with_fallback(item, source)

            if success:
                written = write_preprocess_result(item)
                if written:
                    _mark_success(queue_conn, msg_id)
                    stats["success"] += 1
                    logger.info("  ✓ processed %s", msg_id)
                else:
                    # write_preprocess_result 返回 False 有两种情况：
                    #   1. llm_result 为空（_preprocess_news_item 返回 success=True 但
                    #      没产出 llm_preprocess 结果）→ 真失败，标 failed，否则 queue 永久
                    #      误标 success 会让这条再也被拉不到（PG 仍 IS NULL 但 queue 说 success）
                    #   2. 真 race（另一进程刚写完，rowcount=0）→ 标 success 合理。
                    #      但 llm_result 非空说明本进程算出了结果，只是被别人抢先，仍算处理完。
                    llm_result = item.extra.get("llm_preprocess")
                    if llm_result:
                        # 本进程有结果但 UPDATE 0 行（被别人抢先），当 success
                        _mark_success(queue_conn, msg_id)
                        stats["success"] += 1
                        logger.info("  ✓ processed %s (race, already written)", msg_id)
                    else:
                        # success=True 但 llm_preprocess 为空 → 假成功，标 failed 让其可重试
                        _mark_failed(queue_conn, msg_id, "preprocess success but empty llm_preprocess")
                        stats["failed"] += 1
                        stats["errors"].append({"msg_id": msg_id, "error": "empty llm_preprocess despite success"})
                        logger.warning("  ✗ false-success %s: empty llm_preprocess", msg_id)
            else:
                _mark_failed(queue_conn, msg_id, error)
                stats["failed"] += 1
                stats["errors"].append({"msg_id": msg_id, "error": error})
                logger.warning("  ✗ failed %s: %s", msg_id, error)
        except Exception as exc:
            _mark_failed(queue_conn, msg_id, str(exc))
            stats["failed"] += 1
            stats["errors"].append({"msg_id": msg_id, "error": str(exc)})
            logger.exception("  ✗ exception for %s", msg_id)

    elapsed = time.monotonic() - start_time
    stats["elapsed_seconds"] = round(elapsed, 2)
    stats["dry_run"] = dry_run
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch preprocess for news_data")
    parser.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS, help="Max items to process (default: 200)")
    parser.add_argument("--source", type=str, default="", help="Filter by source (comma-separated)")
    parser.add_argument("--lookback-hours", type=int, default=DEFAULT_LOOKBACK_HOURS, help="Lookback window in hours (default: 2)")
    parser.add_argument("--min-len", type=int, default=0, help="只处理 length(content) >= N 的条目（默认 0=不限）")
    parser.add_argument("--max-len", type=int, default=0, help="只处理 length(content) <= N 的条目（默认 0=不限）")
    parser.add_argument("--dry-run", action="store_true", help="Show items without processing")
    args = parser.parse_args()

    logger.info("=== preprocess_batch start ===")
    stats = run_batch(
        max_items=args.max_items,
        lookback_hours=args.lookback_hours,
        source_filter=args.source,
        min_len=args.min_len,
        max_len=args.max_len,
        dry_run=args.dry_run,
    )
    logger.info("=== preprocess_batch done ===")
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    # Exit with error if any failures
    if stats.get("failed", 0) > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
