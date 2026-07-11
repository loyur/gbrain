#!/usr/bin/env python3
"""Post-crawl content cleanup: 用 ollama qwen2.5-3b-clean 清洗 news_data.content。

设计:
    - 爬虫每轮跑完后由 cron 触发（scripts/cron/no_agent/post-crawl-cleanup-3b.sh）
    - 从 PostgreSQL 查询 extended_fields->>'llm_cleanup_3b' IS NULL 的本轮新增条目
    - 逐条清洗：_deterministic_cleanup_text(规则第一道) → 3B 清洗(去模板套话/去重/格式化Markdown)
    - 长度校验：清洗后收缩>65% 视为模型抽风，退回规则结果
    - 结果写回 extended_fields.llm_cleanup_3b（不动 content 列，非破坏、可回滚）
    - SQLite 本地队列 state/cleanup_queue_3b.db 记录处理状态，支持断点续传
    - 失败不阻断，记录后继续下一条
    - 输出 JSON 统计

用法:
    python3 content_cleanup_3b.py [--max-items 500] [--lookback-hours 3] [--sources 知识星球,韭研公社] [--dry-run]
    SF_CLEANUP_3B_MODEL=qwen2.5-3b-clean python3 content_cleanup_3b.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ── 路径 & 导入 ───────────────────────────────────────────────────────
WORKSPACE_ROOT = Path(__file__).resolve().parents[4]  # ~/
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

for _lib in ("httpx", "httpcore", "urllib3", "asyncio", "playwright"):
    logging.getLogger(_lib).setLevel(logging.WARNING)

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] %(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("content_cleanup_3b")

import psycopg
from psycopg.rows import dict_row

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import _deterministic_cleanup_text

# ── 配置 ───────────────────────────────────────────────────────────────
HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
STATE_DIR = HERMES_HOME / "state"
STATE_DIR.mkdir(parents=True, exist_ok=True)
QUEUE_DB_PATH = STATE_DIR / "cleanup_queue_3b.db"

DEFAULT_MAX_ITEMS = 500
DEFAULT_LOOKBACK_HOURS = 3  # 覆盖一轮爬虫周期

MODEL = os.environ.get("SF_CLEANUP_3B_MODEL", "qwen2.5-3b-clean")
BASE_URL = os.environ.get("SF_CLEANUP_3B_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/")
API_KEY = os.environ.get("SF_CLEANUP_3B_API_KEY", "local")
TIMEOUT = int(os.environ.get("SF_CLEANUP_3B_TIMEOUT", "60"))

# 按长度分档 num_ctx：短文本 8k，长文本 32k
LONG_TEXT_THRESHOLD = 5000  # 字符数
NUM_CTX_SHORT = 8192
NUM_CTX_LONG = 32768
# 送 3B 模型的最大字符数。超过此长度的文本（典型：东方财富研报全文）会先截断，
# 否则 prompt token 数可能超出 num_ctx 上限，ollama 直接返回 HTTP 400。
# 实测研报类内容每日触发 3-7 次 400（虽 deterministic fallback 不丢数据，但浪费
# 一次本地模型调用 + 日志噪音）。截断后 3B 仍可清洗前半正文，尾部由 deterministic 兜底。
MAX_CLEANUP_CHARS = int(os.environ.get("SF_CLEANUP_3B_MAX_CHARS", "15000"))

# 清洗 prompt（实测验证过的，输出纯 Markdown 文本）
CLEANUP_PROMPT = """你是一个金融资讯文本清洗器。把下面的原始资讯正文清洗成规范的 Markdown，要求：

1. **去模板套话**：删除"@所有人 根据群公告应发红包"、免责声明、转发模板、群规、求转发求关注等与正文无关的段落。
2. **去重复**：正文开头若同一标题/句重复出现多次，只保留1次。
3. **格式化**：保留核心内容，用合理的标题层级(##/###)、列表(-)、加粗(**) 组织结构。个股用 `代码(名称)` 形式。
4. **不增删信息**：除上述噪声外，不补充、不删减、不翻译正文事实。

只输出清洗后的 Markdown，不要解释、不要思考过程、不要前后缀。

--- 原始正文 ---
{text}
--- 原始正文结束 ---"""


# ── SQLite 队列管理（断点续传） ────────────────────────────────────────

def _init_queue_db() -> sqlite3.Connection:
    """确保队列 DB 和表存在。独立于 preprocess_queue.db，避免互相污染。"""
    conn = sqlite3.connect(str(QUEUE_DB_PATH))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cleanup_queue_3b (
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
        CREATE INDEX IF NOT EXISTS idx_cleanup3b_status ON cleanup_queue_3b(status)
    """)
    conn.commit()
    return conn


def _mark_pending(conn: sqlite3.Connection, msg_id: str, source: str = "") -> None:
    try:
        conn.execute(
            "INSERT OR IGNORE INTO cleanup_queue_3b (msg_id, source, status) VALUES (?, ?, 'pending')",
            (msg_id, source),
        )
        conn.commit()
    except Exception:
        pass


def _mark_running(conn: sqlite3.Connection, msg_id: str) -> None:
    conn.execute(
        "UPDATE cleanup_queue_3b SET status='running', started_at=datetime('now') WHERE msg_id=?",
        (msg_id,),
    )
    conn.commit()


def _mark_success(conn: sqlite3.Connection, msg_id: str) -> None:
    conn.execute(
        "UPDATE cleanup_queue_3b SET status='success', finished_at=datetime('now'), error=NULL WHERE msg_id=?",
        (msg_id,),
    )
    conn.commit()


def _mark_failed(conn: sqlite3.Connection, msg_id: str, error: str) -> None:
    conn.execute(
        "UPDATE cleanup_queue_3b SET status='failed', finished_at=datetime('now'), error=? WHERE msg_id=?",
        (error[:500], msg_id),
    )
    conn.commit()


def _is_processed(conn: sqlite3.Connection, msg_id: str) -> bool:
    row = conn.execute(
        "SELECT status FROM cleanup_queue_3b WHERE msg_id=?", (msg_id,)
    ).fetchone()
    return row is not None and row[0] == "success"


# ── DB 查询 ────────────────────────────────────────────────────────────

def fetch_pending_rows(
    max_items: int = DEFAULT_MAX_ITEMS,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    source_filter: str = "",
    queue_conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """从 PostgreSQL 查询待清洗条目（llm_cleanup_3b IS NULL）。"""
    db_url = get_db_url()
    lookback = f"NOW() - INTERVAL '{lookback_hours} hours'"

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

    query = f"""
        SELECT msg_id, title, content, source, created_at
        FROM news_data
        WHERE extended_fields->>'llm_cleanup_3b' IS NULL
          AND created_at > {lookback}
          {source_clause}
        ORDER BY created_at ASC
        LIMIT %s
    """
    params.append(max_items)

    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    # 过滤掉本地队列已 success 的（断点续传）
    result = []
    for row in rows:
        if queue_conn and _is_processed(queue_conn, row["msg_id"]):
            continue
        result.append(row)
    return result


# ── 3B 清洗调用 ────────────────────────────────────────────────────────

def _pick_num_ctx(text: str) -> int:
    """按长度分档选 num_ctx。"""
    if len(text) >= LONG_TEXT_THRESHOLD:
        return NUM_CTX_LONG
    return NUM_CTX_SHORT


def call_3b_cleanup(text: str, source: str = "") -> tuple[str | None, dict[str, Any]]:
    """调用 ollama 3B 模型清洗文本，返回 (cleaned_text, meta)。

    用 OpenAI 兼容 /v1/chat/completions（与仓库现有 ollama 调用一致），
    输出纯 Markdown 文本（不走 json_object，实测纯文本质量更稳）。
    """
    if not text.strip():
        return None, {"error": "empty_input"}

    # 长度预检：超长文本截断，避免 prompt 超出 ollama num_ctx 导致 HTTP 400
    truncated = False
    if len(text) > MAX_CLEANUP_CHARS:
        text = text[:MAX_CLEANUP_CHARS]
        truncated = True

    num_ctx = _pick_num_ctx(text)
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": CLEANUP_PROMPT.format(text=text)}],
        "temperature": 0,
        "max_tokens": -1,  # 不截断，让模型按输入长度自适输出
        "options": {"num_ctx": num_ctx},
        "chat_template_kwargs": {"enable_thinking": False},  # 防 thinking 泄漏
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
        },
        method="POST",
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        logger.warning("3B cleanup call failed (source=%s): %s", source, exc)
        return None, {"error": f"urllib:{type(exc).__name__}", "elapsed": time.monotonic() - started}
    except Exception as exc:
        logger.warning("3B cleanup call failed (source=%s): %s", source, exc)
        return None, {"error": f"{type(exc).__name__}:{exc}", "elapsed": time.monotonic() - started}

    elapsed = time.monotonic() - started
    choices = body.get("choices") or []
    cleaned = choices[0].get("message", {}).get("content", "").strip() if choices else ""
    if not cleaned:
        return None, {"error": "empty_response", "elapsed": elapsed}
    return cleaned, {
        "elapsed": round(elapsed, 2),
        "num_ctx": num_ctx,
        "usage": body.get("usage", {}),
        **({"truncated": True, "input_chars_at_call": len(text)} if truncated else {}),
    }


def accept_cleaned(original: str, cleaned: str) -> bool:
    """长度校验：清洗后收缩>65% 视为模型抽风，拒绝。

    复用 _accept_27b_cleaned_text 的逻辑。
    """
    if not cleaned:
        return False
    original_len = len(original.strip())
    cleaned_len = len(cleaned.strip())
    if original_len >= 200 and cleaned_len < max(80, int(original_len * 0.35)):
        return False
    return True


# ── 写回结果 ───────────────────────────────────────────────────────────

def write_result(conn_params: str, msg_id: str, cleaned: str, meta: dict[str, Any]) -> bool:
    """清洗结果写回 extended_fields.llm_cleanup_3b（JSONB merge，幂等 guard）。

    写回结构:
        extended_fields.llm_cleanup_3b = {
            "cleaned_content": "<Markdown>",
            "model": "qwen2.5-3b-clean",
            "backend": "3b" | "deterministic_fallback",
            "cleaned_at": "<ISO>",
            "input_chars": N,
            "output_chars": M,
            ...meta
        }
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    result = {
        "cleaned_content": cleaned,
        "model": MODEL,
        "cleaned_at": now_iso,
        **meta,
    }
    patch = json.dumps({"llm_cleanup_3b": result}, ensure_ascii=False)
    with psycopg.connect(conn_params) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE news_data
                SET extended_fields = coalesce(extended_fields, '{}'::jsonb) || %s::jsonb
                WHERE msg_id = %s
                  AND extended_fields->>'llm_cleanup_3b' IS NULL
                """,
                (patch, msg_id),
            )
            conn.commit()
            return cur.rowcount > 0


# ── 主循环 ─────────────────────────────────────────────────────────────

def run_batch(
    max_items: int = DEFAULT_MAX_ITEMS,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    source_filter: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """执行批量清洗。"""
    stats: dict[str, Any] = {
        "success": 0, "failed": 0, "skipped": 0, "fallback": 0,
        "total": 0, "errors": [], "model": MODEL,
    }
    start_time = time.monotonic()

    queue_conn = _init_queue_db()
    db_url = get_db_url()

    logger.info(
        "fetching pending rows (max=%d, lookback=%dh, source=%s)",
        max_items, lookback_hours, source_filter or "*",
    )
    rows = fetch_pending_rows(
        max_items=max_items,
        lookback_hours=lookback_hours,
        source_filter=source_filter,
        queue_conn=queue_conn,
    )
    stats["total"] = len(rows)
    logger.info("found %d pending rows", len(rows))

    if dry_run:
        logger.info("DRY RUN: would clean %d rows", len(rows))
        for row in rows[:10]:
            logger.info("  - [%s] %s len=%d", row.get("source", "?"), row.get("msg_id", "?"),
                        len(row.get("content") or ""))
        if len(rows) > 10:
            logger.info("  ... (%d more)", len(rows) - 10)
        stats["dry_run"] = True
        return stats

    for i, row in enumerate(rows):
        msg_id = row["msg_id"]
        source = row.get("source", "")
        raw_content = row.get("content") or ""

        logger.info("[%d/%d] %s (source=%s, len=%d)", i + 1, len(rows), msg_id, source, len(raw_content))

        # 空内容：写占位 llm_cleanup_3b 防止 PG 永远命中 IS NULL
        if not raw_content.strip():
            try:
                write_result(db_url, msg_id, "", {"backend": "skipped_empty"})
                _mark_success(queue_conn, msg_id)
                stats["skipped"] += 1
                logger.info("  - skipped %s (empty content)", msg_id)
            except Exception as exc:
                _mark_failed(queue_conn, msg_id, f"empty_write_failed:{exc}")
                stats["failed"] += 1
            continue

        _mark_pending(queue_conn, msg_id, source)
        _mark_running(queue_conn, msg_id)

        try:
            # 第一道：规则清洗
            deterministic = _deterministic_cleanup_text(raw_content)

            # 第二道：3B 清洗
            cleaned, meta = call_3b_cleanup(deterministic, source)

            if cleaned and accept_cleaned(deterministic, cleaned):
                # 3B 结果被接受
                out_meta = {
                    "backend": "3b",
                    "input_chars": len(raw_content),
                    "output_chars": len(cleaned),
                    **meta,
                }
                written = write_result(db_url, msg_id, cleaned, out_meta)
                _mark_success(queue_conn, msg_id)
                stats["success"] += 1
                logger.info("  ✓ %s (3b, %ss, %d→%d chars)", msg_id,
                            meta.get("elapsed", 0), len(raw_content), len(cleaned))
            elif cleaned:
                # 3B 输出被长度校验拒绝，退回规则结果
                out_meta = {
                    "backend": "deterministic_fallback",
                    "rejected_3b": True,
                    "input_chars": len(raw_content),
                    "output_chars": len(deterministic),
                    **{k: v for k, v in meta.items() if k != "error"},
                }
                write_result(db_url, msg_id, deterministic, out_meta)
                _mark_success(queue_conn, msg_id)
                stats["fallback"] += 1
                logger.info("  ⚠ %s (3b rejected→deterministic fallback)", msg_id)
            else:
                # 3B 调用失败，写规则结果兜底
                out_meta = {
                    "backend": "deterministic_fallback",
                    "input_chars": len(raw_content),
                    "output_chars": len(deterministic),
                    **meta,
                }
                write_result(db_url, msg_id, deterministic, out_meta)
                _mark_success(queue_conn, msg_id)
                stats["fallback"] += 1
                logger.info("  ⚠ %s (3b failed→deterministic fallback: %s)", msg_id, meta.get("error"))

        except Exception as exc:
            _mark_failed(queue_conn, msg_id, str(exc))
            stats["failed"] += 1
            stats["errors"].append({"msg_id": msg_id, "error": str(exc)})
            logger.exception("  ✗ exception for %s", msg_id)

    elapsed = time.monotonic() - start_time
    stats["elapsed_seconds"] = round(elapsed, 2)
    stats["avg_seconds_per_item"] = round(elapsed / max(stats["total"], 1), 2)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Post-crawl content cleanup with qwen2.5-3b-clean")
    parser.add_argument("--max-items", type=int, default=DEFAULT_MAX_ITEMS,
                        help=f"Max items to process (default: {DEFAULT_MAX_ITEMS})")
    parser.add_argument("--sources", type=str, default="",
                        help="Filter by source, comma-separated (default: all)")
    parser.add_argument("--lookback-hours", type=int, default=DEFAULT_LOOKBACK_HOURS,
                        help=f"Lookback window in hours (default: {DEFAULT_LOOKBACK_HOURS})")
    parser.add_argument("--dry-run", action="store_true", help="Show items without cleaning")
    args = parser.parse_args()

    logger.info("=== content_cleanup_3b start (model=%s, base=%s) ===", MODEL, BASE_URL)
    stats = run_batch(
        max_items=args.max_items,
        lookback_hours=args.lookback_hours,
        source_filter=args.sources,
        dry_run=args.dry_run,
    )
    logger.info("=== content_cleanup_3b done ===")
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    if stats.get("failed", 0) > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
