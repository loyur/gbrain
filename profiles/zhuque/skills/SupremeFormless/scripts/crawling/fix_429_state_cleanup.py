#!/usr/bin/env python3
"""One-time cleanup: move 429-rate-limited records from 'forwarded' to 'failed_retry_queue'.

Scans both legacy and multi state files for entries where result contains HTTP 429,
moves them out of 'forwarded', and optionally clears forwarded_to_huben in the database.

Usage:
    python3 fix_429_state_cleanup.py               # dry run (default)
    python3 fix_429_state_cleanup.py --apply        # actually modify files + DB
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
STATE_FILES = [
    WORKSPACE_ROOT / "state/supremeformless/zsxq_jych_to_huben_forward.json",
    WORKSPACE_ROOT / "state/supremeformless/zsxq_multi_to_huben_forward.json",
]


def _is_429_result(result: object) -> bool:
    """Check if a forwarded result indicates a 429 rate limit error."""
    text = json.dumps(result, ensure_ascii=False) if not isinstance(result, str) else result
    return "HTTP 429" in text or "429" in text and ("rate" in text.lower() or "too many" in text.lower())


def _has_topic_id(result: object) -> bool:
    """Check if result has a genuine topic_id indicating successful creation."""
    if isinstance(result, dict):
        text_result = result.get("text_result", {})
        if isinstance(text_result, dict):
            if text_result.get("topic_id") or text_result.get("topicId") or text_result.get("id"):
                return True
        if result.get("topic_id") or result.get("topicId") or result.get("id"):
            return True
    return False


def cleanup_state_file(state_path: Path, *, apply: bool) -> dict:
    """Process a single state file. Returns stats dict."""
    stats = {"file": str(state_path.name), "total_forwarded": 0, "moved_429": 0, "already_in_retry": 0}
    if not state_path.exists():
        stats["error"] = "file not found"
        return stats

    state = json.loads(state_path.read_text(encoding="utf-8"))
    forwarded = state.get("forwarded", {})
    stats["total_forwarded"] = len(forwarded)

    retry_queue = state.setdefault("failed_retry_queue", {})

    to_move = []
    for topic_id, entry in list(forwarded.items()):
        if not isinstance(entry, dict):
            continue
        result = entry.get("result", {})
        if _is_429_result(result) and not _has_topic_id(result):
            to_move.append(topic_id)

    for topic_id in to_move:
        entry = forwarded.pop(topic_id)
        if topic_id not in retry_queue:
            retry_queue[topic_id] = {
                **entry,
                "retry_reason": "HTTP 429 rate limit (misclassified as forwarded)",
                "moved_at": _now_iso(),
            }
            stats["moved_429"] += 1
        else:
            stats["already_in_retry"] += 1

    if apply and stats["moved_429"] > 0:
        tmp = state_path.with_suffix(state_path.suffix + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(state_path)

    return stats


def cleanup_database(msg_ids: list[str], *, apply: bool) -> dict:
    """Clear forwarded_to_huben flag in DB for the given msg_ids."""
    stats = {"db_candidates": len(msg_ids), "db_cleared": 0}
    if not msg_ids:
        return stats

    try:
        sys.path.insert(0, str(WORKSPACE_ROOT))
        sys.path.insert(0, str(WORKSPACE_ROOT / 'skills/SupremeFormless/scripts/crawling'))
        from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402
        import psycopg  # noqa: E402
    except ImportError as e:
        stats["error"] = f"import failed: {e}"
        return stats

    try:
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                for msg_id in msg_ids:
                    if apply:
                        cur.execute(
                            """
                            UPDATE news_data
                               SET extended_fields = COALESCE(extended_fields, '{}'::jsonb)
                                   || jsonb_build_object(
                                       'forwarded_to_huben', false,
                                       'forwarded_to_huben_cleared_at', %s::text
                                   ),
                                   updated_at = NOW()
                             WHERE msg_id = %s::text
                               AND COALESCE(extended_fields->>'forwarded_to_huben', 'false') = 'true'
                            """,
                            (_now_iso(), msg_id),
                        )
                        stats["db_cleared"] += cur.rowcount
                    else:
                        cur.execute(
                            """
                            SELECT COUNT(*) FROM news_data
                             WHERE msg_id = %s::text
                               AND COALESCE(extended_fields->>'forwarded_to_huben', 'false') = 'true'
                            """,
                            (msg_id,),
                        )
                        count = cur.fetchone()[0]
                        if count > 0:
                            stats["db_cleared"] += count
    except Exception as exc:
        stats["error"] = str(exc)

    return stats


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def main() -> int:
    apply = "--apply" in sys.argv
    mode = "APPLY" if apply else "DRY RUN"
    print(f"=== 429 State Cleanup ({mode}) ===\n")

    all_moved_ids: list[str] = []

    for state_path in STATE_FILES:
        print(f"Processing: {state_path.name}")
        stats = cleanup_state_file(state_path, apply=apply)
        print(f"  total forwarded: {stats['total_forwarded']}")
        print(f"  moved 429 entries: {stats['moved_429']}")
        if stats.get("already_in_retry"):
            print(f"  already in retry queue: {stats['already_in_retry']}")
        if stats.get("error"):
            print(f"  error: {stats['error']}")

        # Collect msg_ids for DB cleanup (only for jiuyan entries that might be in DB)
        if stats["moved_429"] > 0:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for topic_id, entry in state.get("failed_retry_queue", {}).items():
                if "HTTP 429" in json.dumps(entry.get("result", {}), ensure_ascii=False):
                    all_moved_ids.append(topic_id)

    # Also collect IDs from the moved entries we just processed
    for state_path in STATE_FILES:
        if not state_path.exists():
            continue
        state = json.loads(state_path.read_text(encoding="utf-8"))
        for topic_id, entry in state.get("failed_retry_queue", {}).items():
            reason = entry.get("retry_reason", "")
            if "429" in reason and topic_id not in all_moved_ids:
                all_moved_ids.append(topic_id)

    if all_moved_ids:
        print(f"\nDatabase cleanup candidates: {len(all_moved_ids)}")
        db_stats = cleanup_database(all_moved_ids, apply=apply)
        print(f"  DB rows matched: {db_stats.get('db_cleared', 0)}")
        if db_stats.get("error"):
            print(f"  DB error: {db_stats['error']}")

    print(f"\n{'Would apply' if not apply else 'Applied'} changes. Use --apply to write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
