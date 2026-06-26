#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""爬虫→macraw→Wiki 自动提炼管道。

每次 crawl 完成后自动从 news_data 提炼到 macraw，然后触发 Wiki 编译。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Sequence

import psycopg
from psycopg.rows import dict_row

# ── Paths ──────────────────────────────────────────────────────────────────────

def find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")

WORKSPACE_ROOT = find_workspace_root(Path(__file__).resolve())
MACRAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"
MARKER_FILE = WORKSPACE_ROOT / "state" / "refine" / "marker.json"
LOCK_FILE = Path("/tmp/hermes-postcrawl-refine.lock")
LOG_DIR = WORKSPACE_ROOT / "logs" / "cron" / "no_agent"

# Ensure sys.path has workspace
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

logger = logging.getLogger("postcrawl_refine")

# ── Routing Matrix ─────────────────────────────────────────────────────────────

ROUTING_MATRIX: list[tuple[set[str], set[str], str]] = [
    # (source_set, category_set, subdir)
    ({"zsxq"}, {"宏观经济", "市场热点", "行业资讯", "政策宏观", "金融"}, "宏观分析"),
    ({"zsxq"}, {"个股分析"}, "个股分析"),
    ({"zsxq"}, set(), "知识星球"),          # 其他/空 fallback for zsxq
    ({"jiuyan"}, set(), "韭研公社"),
    ({"eastmoney_news"}, set(), "宏观分析"),
    ({"jinfutou_zsxq"}, set(), "金斧头"),
    ({"xueqiu"}, set(), "雪球"),
]

FALLBACK_SUBDIRS: dict[str, str] = {
    "retail": "散户情绪",
    "emotion": "散户情绪",
}

DEFAULT_FALLBACK_SUBDIR = "其他新闻"

# ── Marker Helpers ─────────────────────────────────────────────────────────────

def load_marker(path: Path) -> dict:
    if not path.exists():
        return {"last_processed_id": 0, "last_processed_at": None}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_marker(path: Path, marker: dict) -> None:
    """原子写入：先写 .tmp 再 rename。"""
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(marker, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(str(tmp), str(path))


# ── Lock Helpers ───────────────────────────────────────────────────────────────

def acquire_lock() -> bool:
    """Try to acquire an exclusive lock file. Returns True if acquired."""
    try:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        now = datetime.now(timezone.utc).isoformat()
        os.write(fd, f"locked at {now}\n".encode())
        os.close(fd)
        return True
    except FileExistsError:
        # Check if lock is stale (older than 2 hours)
        try:
            mtime = os.path.getmtime(LOCK_FILE)
            if time.time() - mtime > 7200:
                os.unlink(LOCK_FILE)
                return acquire_lock()
        except OSError:
            pass
        return False


def release_lock() -> None:
    try:
        os.unlink(LOCK_FILE)
    except OSError:
        pass


# ── Database ───────────────────────────────────────────────────────────────────

def get_db_url() -> str:
    """Load DB URL from SupremeFormless settings."""
    from skills.SupremeFormless.core.settings import get_db_url as sf_get_db_url
    return sf_get_db_url()


def fetch_incremental(db_url: str, last_id: int, limit: int) -> list[dict]:
    """Fetch news_data rows with id > last_id, ordered by id ASC."""
    sql = """
    SELECT
        id, title, content, source, created_at,
        COALESCE(url, source_url, '') AS url,
        extended_fields::text AS extended_fields
    FROM news_data
    WHERE id > %s
    ORDER BY id ASC
    LIMIT %s
    """
    items: list[dict] = []
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (last_id, limit))
            for row in cur.fetchall():
                item = dict(row)
                ef_raw = item.get("extended_fields") or ""
                ef: dict = {}
                if ef_raw:
                    try:
                        ef = json.loads(ef_raw)
                    except (json.JSONDecodeError, TypeError):
                        ef = {}
                item["extended_fields"] = ef
                # Extract llm_preprocess
                lp = ef.get("llm_preprocess") or ef.get("llm_preprocess_8b") or {}
                item["_preprocess"] = lp
                items.append(item)
    return items


def max_id(db_url: str) -> int:
    """Get the maximum id in news_data."""
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT MAX(id) FROM news_data")
            result = cur.fetchone()
            return int(result[0]) if result and result[0] else 0


# ── Routing ────────────────────────────────────────────────────────────────────

def route_category(source: str | None, category: str | None) -> str:
    """Return macraw subdirectory name based on source + category."""
    source = (source or "").strip().lower()
    category = (category or "").strip()

    # Check retail/emotion source routing
    for key, subdir in FALLBACK_SUBDIRS.items():
        if key in source:
            return subdir

    # Check routing matrix
    for src_set, cat_set, subdir in ROUTING_MATRIX:
        if any(s in source for s in src_set):
            if not cat_set:  # set() = match any category
                return subdir
            if category in cat_set:
                return subdir
            # For zsxq with specific categories: if category doesn't match,
            # continue to next entry (which should be the fallback)
            continue

    # If source has "zsxq" but category fell through all zsxq entries
    if "zsxq" in source or "知识星球" in source:
        return "知识星球"
    if "jiuyan" in source or "韭研" in source:
        return "韭研公社"
    if "eastmoney" in source or "东方财富" in source:
        return "宏观分析"
    if "jinfutou" in source or "金斧头" in source:
        return "金斧头"
    if "xueqiu" in source or "雪球" in source:
        return "雪球"

    return DEFAULT_FALLBACK_SUBDIR


# ── LLM Summary ────────────────────────────────────────────────────────────────

def call_llm_summary(item: dict) -> str | None:
    """Call SupremeFormless call_llm() with fallback to deepseek.

    Returns summary text or None on failure.
    """
    title = item.get("title") or ""
    content = item.get("content") or ""
    text = (title + " " + content)[:2000]

    prompt = (
        f"为以下新闻写一段20-80字的中文摘要，简洁专业，直接输出摘要文本，不要额外解释。\n\n"
        f"标题：{title}\n内容：{text[:1500]}"
    )
    system_prompt = "你是一个金融新闻摘要助手。输出简洁、信息密集的中文摘要。"

    # Priority 1: SupremeFormless call_llm()
    try:
        from skills.SupremeFormless.core.llm.caller import call_llm
        result = call_llm(prompt=prompt, system_prompt=system_prompt, max_tokens=200, temperature=0.3)
        if result.get("ok"):
            text_out = str(result.get("content") or "").strip()
            if text_out:
                return text_out
        logger.warning("SF call_llm failed: %s", result.get("error"))
    except ImportError as e:
        logger.warning("SF call_llm import error: %s", e)
    except Exception as e:
        logger.warning("SF call_llm exception: %s", e)

    # Priority 2: Fallback to deepseek/deepseek-v4-flash
    try:
        api_key = os.environ.get("DEEPSEEK_API_KEY", "")
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        if not api_key:
            # Try to load from .env
            env_path = WORKSPACE_ROOT / "skills" / "SupremeFormless" / ".env"
            if env_path.exists():
                for line in env_path.read_text().splitlines():
                    line = line.strip()
                    if line.startswith("DEEPSEEK_API_KEY="):
                        api_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if line.startswith("DEEPSEEK_BASE_URL="):
                        base_url = line.split("=", 1)[1].strip().strip('"').strip("'")

        if not api_key:
            logger.error("DEEPSEEK_API_KEY not set in env or .env")
            return None

        import urllib.request

        url = f"{base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": "deepseek-v4-flash",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 200,
            "temperature": 0.3,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        choices = body.get("choices", [])
        if choices:
            msg = choices[0].get("message", {})
            text_out = (msg.get("content") or "").strip()
            if text_out:
                return text_out
        logger.warning("deepseek fallback returned no content: %s", json.dumps(body)[:200])
    except Exception as e:
        logger.warning("deepseek fallback failed: %s", e)

    return None


# ── Macraw Writing ─────────────────────────────────────────────────────────────

def _clean_filename(s: str, max_len: int = 60) -> str:
    """Clean string for use in filenames."""
    s = re.sub(r"[^\w\s\u4e00-\u9fff\-]", "", s)
    s = re.sub(r"\s+", "-", s).strip("-")
    return s[:max_len]


def write_macraw_file(
    item: dict,
    macraw_root: Path,
    subdir: str,
    crawl_window: str,
    llm_summary: str | None,
) -> Path | None:
    """Write a single news item to macraw as a markdown file.

    Returns the Path of the written file, or None if skipped (duplicate).
    """
    # Build filename
    dt_str = item.get("created_at")
    if dt_str:
        try:
            dt_obj = dt_str if isinstance(dt_str, datetime) else datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
            date_str = dt_obj.strftime("%Y%m%d_%H%M%S")
        except (ValueError, TypeError):
            date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    else:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")

    source = (item.get("source") or "unknown").strip()
    item_id = item.get("id") or 0
    title_clean = _clean_filename(item.get("title") or f"item-{item_id}", 40)
    filename = f"{date_str}-{source}-{title_clean}-{item_id}.md"
    if len(filename) > 200:
        # Truncate from middle
        mid = len(filename) // 2
        filename = filename[:90] + "..." + filename[-105:]

    subdir_path = macraw_root / "finance" / "raw" / subdir
    subdir_path.mkdir(parents=True, exist_ok=True)
    filepath = subdir_path / filename

    if filepath.exists():
        return None  # Skip duplicate

    # Extract llm_preprocess fields
    lp = item.get("_preprocess") or {}
    category = lp.get("category") or item.get("category") or ""
    sentiment = lp.get("sentiment") or ""
    stock_codes = lp.get("stock_codes") or []
    if isinstance(stock_codes, str):
        stock_codes = [s.strip() for s in stock_codes.split(",") if s.strip()]
    stock_codes_str = ", ".join(str(c) for c in stock_codes[:8])

    title_display = item.get("title") or "(无标题)"
    content_display = (item.get("content") or "")[:500]
    summary_display = llm_summary or lp.get("summary") or "(无摘要)"
    url = item.get("url") or ""

    # Build markdown content
    lines = [
        "---",
        f'title: "{date_str}-{source}-batch"',
        'type: "raw"',
        'domain: "finance"',
        f'source: "{source}"',
        f'category: "{category}"',
        f'crawl_window: "{crawl_window}"',
        f'crawled_at: "{dt_str}"',
        "items_count: 1",
        "llm_processed: true",
        "tags:",
        '  - "auto_ingested"',
        f'  - "{source}"',
        "---",
        "",
        f"## {date_str} {source}·{category}",
        "",
        f"### 1. {title_display}",
        f"- **来源**: {source}",
        f"- **情绪**: {sentiment}",
        f"- **股票**: {stock_codes_str}",
        f"- **URL**: {url}",
        f"- **摘要**: {summary_display}",
        f"- **内容预览**: {content_display}",
        f"- **news_data_id**: {item_id}",
        "",
    ]

    # Atomic write
    tmp_path = filepath.with_suffix(".md.tmp")
    tmp_path.write_text("\n".join(lines), encoding="utf-8")
    os.replace(str(tmp_path), str(filepath))

    return filepath


# ── Wiki Compile Trigger ──────────────────────────────────────────────────────

def trigger_compile(macraw_files: list[Path], dry_run: bool = False) -> dict:
    """写入 macraw 后触发 Wiki 增量编译。"""
    if dry_run or not macraw_files:
        return {"returncode": 0, "stdout_tail": "", "stderr_tail": "", "dry_run": dry_run}

    cmd = [
        sys.executable,
        "scripts/wiki_compile_router.py",
        "--domains", "finance",
        "--tiers", "parallel",
        "--max-parallel", "20",
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(WORKSPACE_ROOT),
            timeout=600,
            capture_output=True, text=True,
        )
        return {
            "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-2000:] if proc.stdout else "",
            "stderr_tail": proc.stderr[-2000:] if proc.stderr else "",
        }
    except subprocess.TimeoutExpired:
        logger.warning("wiki compile timed out after 600s")
        return {"returncode": -1, "stdout_tail": "", "stderr_tail": "timeout"}
    except FileNotFoundError as e:
        logger.warning("wiki compile script not found: %s", e)
        return {"returncode": -1, "stdout_tail": "", "stderr_tail": str(e)}
    except Exception as e:
        logger.warning("wiki compile trigger failed: %s", e)
        return {"returncode": -1, "stdout_tail": "", "stderr_tail": str(e)}


# ── Main Pipeline ──────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="爬虫→macraw→Wiki 自动提炼管道",
    )
    parser.add_argument("--window", default="crawl-auto", help="爬虫窗口标识，如 crawl-01-midnight")
    parser.add_argument("--limit", type=int, default=500, help="最大处理条数，默认 500")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入、不触发编译")
    parser.add_argument("--since", help="覆盖 marker，从指定时间戳开始处理 (ISO8601)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )

    result: dict[str, Any] = {
        "window": args.window,
        "fetched": 0,
        "written_files": 0,
        "skipped": 0,
        "errors": 0,
        "error_details": [],
        "compile_triggered": {},
        "dry_run": args.dry_run,
    }

    # ── Lock ──
    if not args.dry_run:
        if not acquire_lock():
            logger.warning("Another instance is running (lock held)")
            result["error_details"].append("lock_held")
            print(json.dumps(result, ensure_ascii=False))
            return 0

    try:
        # ── Marker ──
        marker = load_marker(MARKER_FILE)
        last_id = marker.get("last_processed_id", 0)

        if args.since:
            # Override: find id from timestamp
            logger.info("Overriding marker with --since %s", args.since)
            try:
                from skills.SupremeFormless.core.settings import get_db_url as sf_gdu
                db_url = sf_gdu()
                sql = "SELECT MIN(id) FROM news_data WHERE created_at >= %s"
                with psycopg.connect(db_url) as conn:
                    with conn.cursor() as cur:
                        cur.execute(sql, (args.since,))
                        r = cur.fetchone()
                        if r and r[0]:
                            last_id = int(r[0]) - 1
                            logger.info("Override last_id to %d (before first id >= %s)", last_id, args.since)
            except Exception as e:
                logger.warning("Failed to resolve --since: %s", e)

        logger.info("Starting refine. last_processed_id=%d, window=%s, limit=%d, dry_run=%s",
                     last_id, args.window, args.limit, args.dry_run)

        # ── Fetch —─
        db_url = get_db_url()
        items = fetch_incremental(db_url, last_id, args.limit)
        result["fetched"] = len(items)

        if not items:
            logger.info("No new items to process")
            result["compile_triggered"] = {"skipped": "no_items"}
            print(json.dumps(result, ensure_ascii=False))
            return 0

        logger.info("Fetched %d new items from news_data (id > %s)", len(items), last_id)

        # ── Process each item ──
        written_files: list[Path] = []
        max_processed_id = last_id

        for idx, item in enumerate(items):
            item_id = item.get("id") or 0
            if item_id > max_processed_id:
                max_processed_id = item_id

            source = item.get("source") or "unknown"
            lp = item.get("_preprocess") or {}
            category = lp.get("category") or ""

            # Route
            subdir = route_category(source, category)
            logger.debug("[%d/%d] id=%d source=%s category=%s -> %s",
                         idx + 1, len(items), item_id, source, category, subdir)

            if args.dry_run:
                result["written_files"] += 1
                continue

            # LLM summary
            llm_summary = call_llm_summary(item)
            if llm_summary:
                logger.debug("  LLM summary: %s", llm_summary[:80])
            else:
                logger.debug("  No LLM summary (using preprocess or empty)")

            # Write macraw file
            filepath = write_macraw_file(
                item=item,
                macraw_root=MACRAW_ROOT,
                subdir=subdir,
                crawl_window=args.window,
                llm_summary=llm_summary,
            )
            if filepath:
                written_files.append(filepath)
                result["written_files"] += 1
                logger.info("  Written: %s", filepath.name)
            else:
                result["skipped"] += 1
                logger.debug("  Skipped (duplicate): id=%d", item_id)

        # ── Update marker ──
        if not args.dry_run:
            marker["last_processed_id"] = max_processed_id
            marker["last_processed_at"] = datetime.now(timezone.utc).isoformat()
            save_marker(MARKER_FILE, marker)
            logger.info("Updated marker: last_processed_id=%s", max_processed_id)

        # ── Trigger compile ──
        if not args.dry_run and written_files:
            compile_result = trigger_compile(written_files, dry_run=False)
            result["compile_triggered"] = compile_result
            logger.info("Wiki compile triggered: rc=%s", compile_result.get("returncode"))
        else:
            result["compile_triggered"] = {"skipped": "no_new_files" if not written_files else "dry_run"}

        # ── Output JSON result ──
        print(json.dumps(result, ensure_ascii=False))

    except Exception as e:
        logger.exception("Pipeline failed")
        result["errors"] = 1
        result["error_details"].append(str(e))
        print(json.dumps(result, ensure_ascii=False))
        return 1
    finally:
        if not args.dry_run:
            release_lock()

    return 0 if result["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
