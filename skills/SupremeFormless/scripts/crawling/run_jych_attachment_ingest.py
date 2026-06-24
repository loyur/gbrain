#!/usr/bin/env python3
"""Daily 基业长青 attachment ingest.

Fetches recent 基业长青 topics, extracts document attachments into news_data,
and defers MP3 transcription to the local audio queue by default.
"""

from __future__ import annotations

import argparse
import json
import os
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


logger = logging.getLogger(__name__)

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

def _configure_27b_preprocess() -> None:
    # This job uses deterministic tools for raw extraction, then 27B for
    # structured post-processing: summary/category/keywords/relevance/stock tags.
    os.environ["SF_CRAWLER_PREPROCESS_BACKEND"] = "llama"
    os.environ["SF_CRAWLER_PREPROCESS_MODEL_NAME"] = "Hermes Qwen3.6 27B MTP"
    os.environ["SF_CRAWLER_PREPROCESS_LLAMA_BASE_URL"] = "http://127.0.0.1:11434/v1"
    os.environ["SF_CRAWLER_PREPROCESS_LLAMA_MODEL"] = "qwen27b"
    os.environ["SF_CRAWLER_PREPROCESS_LLAMA_FALLBACK_TO_MINIMAX"] = "0"
    os.environ["SF_CRAWLER_PREPROCESS_MAX_CHARS"] = "3500"
    os.environ["SF_CRAWLER_PREPROCESS_MAX_TOKENS"] = "600"
    os.environ["SF_CRAWLER_PREPROCESS_TIMEOUT"] = "180"


_configure_27b_preprocess()

from skills.SupremeFormless.core.settings import ensure_project_paths, load_project_env

ensure_project_paths()
load_project_env()
_configure_27b_preprocess()

from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import CACHE_DIR
from skills.SupremeFormless.data.crawlers.zsxq_api_crawler import DB_CONFIG
from skills.SupremeFormless.data.crawlers.zsxq_cli_crawler import (
    DEFAULT_LIMIT,
    ZsxqGroup,
    run_configured_groups,
)
from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status


_DEFAULT_GROUP = ZsxqGroup(id="15285211418852", name="基业长青")
ATTACHMENT_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".mp3"}

# Groups for which attachment download and MP3 transcription should be skipped.
# 金斧头 (28851184124151) has large volumes of MP3 daily summaries and
# docx attachments that the owner does not want downloaded/transcribed.
SKIP_ATTACHMENT_GROUP_IDS: set[str] = {"28851184124151"}


def _attachment_cache_status() -> dict[str, Any]:
    remaining = 0
    bytes_remaining = 0
    if not CACHE_DIR.exists():
        return {"remaining": 0, "bytes_remaining": 0, "cache_dir": str(CACHE_DIR)}

    for path in CACHE_DIR.iterdir():
        if not path.is_file() or path.suffix.lower() not in ATTACHMENT_EXTENSIONS:
            continue
        try:
            bytes_remaining += path.stat().st_size
            remaining += 1
        except FileNotFoundError:
            continue

    return {"remaining": remaining, "bytes_remaining": bytes_remaining, "cache_dir": str(CACHE_DIR)}


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _cleanup_ingested_attachment_files(group_id: str) -> dict[str, Any]:
    cache_root = CACHE_DIR.resolve()
    removed = 0
    bytes_removed = 0
    updated_rows = 0
    errors: list[str] = []

    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT msg_id, extended_fields
                  FROM news_data
                 WHERE msg_id LIKE %s
                   AND extended_fields ? 'zsxq'
                   AND extended_fields::text LIKE %s
                """,
                (f"zsxq:{group_id}:%", f"%{CACHE_DIR}%"),
            )
            rows = cur.fetchall()

            for msg_id, extended_fields in rows:
                data = extended_fields if isinstance(extended_fields, dict) else json.loads(extended_fields or "{}")
                zsxq = data.get("zsxq")
                if not isinstance(zsxq, dict):
                    continue
                attachments = zsxq.get("attachments")
                if not isinstance(attachments, list):
                    continue

                changed = False
                for attachment in attachments:
                    if not isinstance(attachment, dict):
                        continue
                    if int(attachment.get("char_count") or 0) <= 0:
                        continue
                    cache_path_raw = str(attachment.get("cache_path") or "")
                    if not cache_path_raw:
                        continue
                    cache_path = Path(cache_path_raw)
                    try:
                        resolved = cache_path.resolve()
                    except Exception:
                        errors.append(cache_path_raw)
                        continue
                    if cache_root not in resolved.parents:
                        errors.append(cache_path_raw)
                        continue
                    try:
                        size = resolved.stat().st_size
                    except FileNotFoundError:
                        size = 0
                    try:
                        resolved.unlink(missing_ok=True)
                        removed += 1
                        bytes_removed += size
                        attachment["cache_path"] = ""
                        attachment["cleaned_up"] = True
                        changed = True
                    except Exception:
                        errors.append(str(resolved))

                if changed:
                    cur.execute(
                        "UPDATE news_data SET extended_fields = %s WHERE msg_id = %s",
                        (Jsonb(data), msg_id),
                    )
                    updated_rows += 1

    return {
        "removed": removed,
        "bytes_removed": bytes_removed,
        "updated_rows": updated_rows,
        "errors": errors[:10],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="知识星球附件下载、提取、入库、清理（通用）")
    parser.add_argument("--group-id", type=str, default=_DEFAULT_GROUP.id, help=f"知识星球 group_id（默认: {_DEFAULT_GROUP.id} = 基业长青）")
    parser.add_argument("--group-name", type=str, default=_DEFAULT_GROUP.name, help=f"group 名称（默认: {_DEFAULT_GROUP.name}）")
    parser.add_argument("--limit", type=int, default=_positive_int_env("JYCH_ATTACHMENT_LIMIT", DEFAULT_LIMIT))
    parser.add_argument("--pages", type=int, default=_positive_int_env("JYCH_ATTACHMENT_PAGES", 8))
    parser.add_argument(
        "--audio-mode",
        choices=("defer", "inline", "skip"),
        default=os.environ.get("JYCH_ATTACHMENT_AUDIO_MODE", "defer"),
        help="MP3 处理策略：defer=只下载记录，inline=当场本地转写，skip=忽略音频",
    )
    parser.add_argument("--no-start-27b", action="store_true", help="(legacy) Ollama is resident; this flag is kept for backward compatibility")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def _ensure_27b_runtime(args: argparse.Namespace) -> None:
    """Verify the local Ollama qwen27b endpoint is up (resident app, no script to launch)."""
    if args.dry_run:
        return
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/v1/models", timeout=10) as resp:
            if resp.status == 200:
                return
    except Exception:
        pass
    print("WARN: Ollama not reachable on :11434; start Ollama.app before this job", flush=True)


def main() -> int:
    args = parse_args()

    # Skip attachment download for groups in the skip list (e.g. 金斧头).
    if args.group_id in SKIP_ATTACHMENT_GROUP_IDS:
        result = {
            "status": "skipped",
            "group_id": args.group_id,
            "group_name": args.group_name,
            "items_crawled": 0,
            "items_saved": 0,
            "note": f"group {args.group_name}({args.group_id}) in SKIP_ATTACHMENT_GROUP_IDS, attachment download skipped",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
        return 0

    group = ZsxqGroup(id=args.group_id, name=args.group_name)

    # Keep files until the batch has been persisted; cleanup is handled below.
    os.environ["ZSXQ_ATTACHMENT_CLEANUP"] = "0"
    os.environ["ZSXQ_ATTACHMENT_AUDIO_MODE"] = args.audio_mode
    os.environ.setdefault("ZSXQ_FASTER_WHISPER_MODEL", "base")
    _ensure_27b_runtime(args)

    result = run_configured_groups(
        groups=[group],
        use_mcp=True,
        limit=args.limit,
        pages=args.pages,
        skip_existing=False,
        dry_run=args.dry_run,
    )

    cleanup_result = {"removed": 0, "bytes_removed": 0, "updated_rows": 0, "errors": []}
    if not args.dry_run and result.get("status") == "success":
        cleanup_result = _cleanup_ingested_attachment_files(group.id)
    result["attachment_cleanup"] = cleanup_result

    # ── Enrich eastmoney_report cached PDFs (after 基业长青 attachments done) ──
    eastmoney_result = None
    if not args.dry_run and result.get("status") == "success":
        try:
            proc = subprocess.run(
                [sys.executable, str(WORKSPACE_ROOT / "scripts/report_fulltext_enricher.py"),
                 "--eastmoney-limit", "30", "--min-content-chars", "100", "--mode", "cached"],
                capture_output=True, text=True, timeout=600,
            )
            if proc.returncode == 0:
                eastmoney_result = {"status": "ok"}
            else:
                eastmoney_result = {
                    "status": "error",
                    "returncode": proc.returncode,
                    "stdout": proc.stdout[-500:],
                    "stderr": proc.stderr[-500:],
                }
                logger.warning("eastmoney enrichment failed: rc=%d stderr=%s", proc.returncode, proc.stderr[-200:])
        except subprocess.TimeoutExpired:
            eastmoney_result = {"status": "timeout", "error": "eastmoney cache enrichment timed out"}
        except Exception as exc:
            eastmoney_result = {"status": "error", "error": str(exc)}
        result["eastmoney_enrichment"] = eastmoney_result

    cache_status = _attachment_cache_status() if not args.dry_run else {"remaining": 0, "bytes_remaining": 0, "dry_run": True}
    result["attachment_cache"] = cache_status

    if not args.dry_run:
        status = "success" if result.get("status") == "success" else "error"
        update_crawler_status(
            "zsxq_jych_attachments",
            status,
            items_crawled=int(result.get("items_crawled") or 0),
            error=None if status == "success" else str(result.get("note") or "基业长青附件入库失败"),
            note=(
                f"saved={result.get('items_saved', 0)} updated={result.get('items_updated', 0)} "
                f"cache_remaining={cache_status.get('remaining', 0)}"
            ),
        )

    print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
    return 1 if result.get("status") == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
