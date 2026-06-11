#!/usr/bin/env python3
"""
gbrain_sync — Sync daily memory files to gbrain.

Reads memory/YYYY-MM-DD.md files and writes chunks to gbrain through fusion_write.
Used by consolidate_daily.py for automated daily sync.

SECURITY: All writes to gbrain MUST go through the canonical pending queue
(pending_fusion_write.jsonl). --strict mode enforces the queue requirement and will exit with error if
pending_fusion_write.jsonl is missing or if writes would bypass the queue.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]

for _p in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from paths import MEMORY_DIR
from skills.rainevo.scripts.memory_consolidation.interface_paths import get_fusion_pending_queue

sys.path.insert(0, str(_SCRIPT_DIR))

LOGGER = logging.getLogger("gbrain_sync")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

_CHUNK_SIZE = 500  # lines per chunk
_CHUNK_OVERLAP = 50  # overlap lines

# Canonical queue path (same as fusion_write.py)
PENDING_QUEUE = get_fusion_pending_queue()


def _check_queue_for_strict_mode(strict: bool, dry_run: bool) -> None:
    """Exit with error if strict mode is active but queue is missing."""
    if not strict:
        return
    if dry_run:
        return  # dry-run doesn't actually write
    if not PENDING_QUEUE.exists():
        LOGGER.error(
            "[STRICT MODE] pending_fusion_write.jsonl does not exist at %s. "
            "Direct gbrain writes are blocked in strict mode. "
            "All long-term memories must go through fusion_write queue.",
            PENDING_QUEUE,
        )
        sys.exit(1)
    # Check if queue has been bypassed (empty or stale)
    # If the queue file exists but hasn't been processed, that's OK for this check
    # The actual bypass detection happens at fusion_write time
    LOGGER.info("[STRICT MODE] pending_fusion_write.jsonl exists at %s - queue gate OK", PENDING_QUEUE)


def _read_memory_file(path: Path) -> str:
    """Read a daily memory file."""
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except Exception as e:
        LOGGER.warning("Failed to read %s: %s", path, e)
        return ""


def _chunk_text(text: str, chunk_size: int = _CHUNK_SIZE, overlap: int = _CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks by lines."""
    lines = text.splitlines()
    if not lines:
        return []

    chunks = []
    start = 0
    while start < len(lines):
        end = start + chunk_size
        chunk = "\n".join(lines[start:end])
        if chunk.strip():
            chunks.append(chunk)
        start = end - overlap
        if start >= len(lines):
            break
    return chunks


def sync_memory_file(
    file_path: Path,
    user_id: str = "shared",
    source_type: str = "daily_memory",
    dry_run: bool = False,
    strict: bool = False,
) -> Dict[str, Any]:
    """Sync a single memory file to gbrain via fusion_write."""
    # Strict mode: verify queue exists before any write operation
    _check_queue_for_strict_mode(strict=strict, dry_run=dry_run)

    stem = file_path.stem  # e.g. "2026-03-24"
    text = _read_memory_file(file_path)
    if not text.strip():
        return {"ok": True, "skipped": True, "reason": "empty file"}

    chunks = _chunk_text(text)
    if not chunks:
        return {"ok": True, "skipped": True, "reason": "no chunks"}

    results = []
    for i, chunk in enumerate(chunks):
        source_memory_id = f"daily:{stem}:{i:03d}"
        metadata = {
            "chunk_index": i,
            "chunk_total": len(chunks),
        }

        if dry_run:
            results.append({"source_memory_id": source_memory_id, "dry_run": True})
            continue

        try:
            from skills.rainevo.scripts.memory_consolidation.fusion_write import fusion_write

            output = fusion_write(
                chunk,
                source_memory_id=source_memory_id,
                source_file=f"memory/{stem}.md",
                source_type=source_type,
                user_id=user_id,
                extra_metadata=metadata,
            )
            results.append({
                "source_memory_id": source_memory_id,
                "ok": output.get("ok", False),
                "error": output.get("error") or output.get("failure_reasons"),
            })
        except Exception as e:
            results.append({"source_memory_id": source_memory_id, "error": str(e)})

    return {
        "ok": True,
        "file": str(file_path),
        "chunks": len(chunks),
        "results": results,
    }


def sync_all(
    days_back: int = 7,
    user_id: str = "shared",
    dry_run: bool = False,
    strict: bool = False,
) -> Dict[str, Any]:
    """Sync recent daily memory files."""
    # Strict mode: verify queue exists before any write operation
    _check_queue_for_strict_mode(strict=strict, dry_run=dry_run)

    all_results = []
    for i in range(days_back):
        dt = datetime.now(timezone.utc).date() - timedelta(days=i)
        file_path = MEMORY_DIR / f"{dt.isoformat()}.md"
        if file_path.exists():
            result = sync_memory_file(file_path, user_id=user_id, dry_run=dry_run, strict=False)
            all_results.append(result)

    return {
        "ok": True,
        "days_back": days_back,
        "files_processed": len(all_results),
        "results": all_results,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Sync daily memory to gbrain. "
                    "WARNING: In strict mode, requires pending_fusion_write.jsonl to exist.",
    )
    parser.add_argument("--days-back", type=int, default=7)
    parser.add_argument("--user-id", default="shared")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--file", help="Sync a specific file")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="BLOCK writes if pending_fusion_write.jsonl does not exist. "
             "This enforces that all long-term gbrain writes go through the fusion queue.",
    )
    args = parser.parse_args()

    if args.file:
        result = sync_memory_file(
            Path(args.file),
            dry_run=args.dry_run,
            strict=args.strict,
        )
    else:
        result = sync_all(
            days_back=args.days_back,
            dry_run=args.dry_run,
            strict=args.strict,
        )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
