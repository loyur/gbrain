#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
"""
Step 4: Temporal Invalidation — fact governance for rainevo.

Compares current fact-typed memories against stored state to detect:
  - Factual contradictions (same entity, different state)
  - Outdated values (newer fact supersedes older)
  - Stale opinions (superseded by newer opinion)

Usage:
  # Dry-run (default): show what would be invalidated
  python3 skills/rainevo/scripts/memory_consolidation/temporal_invalidation.py

  # Apply invalidation (marks superseded memories as invalidated)
  python3 skills/rainevo/scripts/memory_consolidation/temporal_invalidation.py --apply

  # Show invalidation report
  python3 skills/rainevo/scripts/memory_consolidation/temporal_invalidation.py --report

Canonical path: /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/temporal_invalidation.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
sys.path.insert(0, str(_WORKSPACE_ROOT))
sys.path.insert(0, str(_SCRIPT_DIR))

from paths import WORKSPACE_ROOT

LOGGER = logging.getLogger("temporal_invalidation")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

# ── Entity extraction helpers ────────────────────────────────────────────────

_ENTITY_RE = re.compile(r"(?P<entity>[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2}|\d+天|\d+月|\d+年")
_NUMBER_RE = re.compile(r"[\$€¥]?\d+(?:\.\d+)?")

# Factual indicator keywords (factual memories are more easily invalidated)
_FACT_INDICATORS = {"是", "为", "等于", "等于", "价格", "市值", "营收", "利润", "持仓", "头寸"}
_OPINION_INDICATORS = {"认为", "感觉", "可能", "应该", "估计", "预计"}


def _extract_fact_entities(text: str) -> List[str]:
    """Extract named entities from text."""
    return _ENTITY_RE.findall(text)


def _is_fact_type(metadata: Dict[str, Any], text: str) -> bool:
    """Guess if a memory is a fact (vs opinion/procedure)."""
    routing_tags = metadata.get("routing_tags") or {}
    if routing_tags.get("type") == "decision":
        return False
    text_lower = text.lower()
    fact_count = sum(1 for w in _FACT_INDICATORS if w in text_lower)
    opinion_count = sum(1 for w in _OPINION_INDICATORS if w in text_lower)
    return fact_count > opinion_count


def _extract_fact_key(text: str, entities: List[str]) -> str:
    """Build a stable fact key from entity names + key numeric/date values.

    Two facts about the same entity are considered potentially contradictory
    if they share the same fact_key.
    """
    numbers = _NUMBER_RE.findall(text)
    dates = _DATE_RE.findall(text)
    extras = numbers[:2] + dates[:1]
    entity_part = "|".join(sorted(set(entities))) if entities else "?"
    return f"{entity_part}|{'|'.join(extras)}"


# ── gbrain access ────────────────────────────────────────────────────────────


def _get_gbrain_read_access() -> sqlite3.Connection:
    raise FileNotFoundError("retired local sqlite store; use gbrain timeline/recall")

def _load_timeline_memories(
    limit: int = 1000,
    source_types: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Load fact-typed memories from gbrain timeline/recall storage."""
    memories: List[Dict[str, Any]] = []
    try:
        conn = _get_gbrain_read_access()
        cursor = conn.cursor()
        query = """
            SELECT id, memory, metadata, created_at
            FROM memories
            ORDER BY created_at DESC
            LIMIT ?
        """
        cursor.execute(query, (limit,))
        for row in cursor.fetchall():
            memory_id, text, metadata_json, created_at = row
            if not text:
                continue
            metadata = {}
            if metadata_json:
                try:
                    metadata = json.loads(metadata_json) if isinstance(metadata_json, str) else metadata_json
                except Exception:
                    pass
            source_type = metadata.get("source_type", "unknown")
            if source_types and source_type not in source_types:
                continue
            if not _is_fact_type(metadata, text or ""):
                continue
            memories.append({
                "memory_id": memory_id,
                "text": text or "",
                "metadata": metadata,
                "created_at": created_at or "",
            })
        conn.close()
    except FileNotFoundError:
        LOGGER.warning("gbrain timeline store not found; skipping temporal invalidation check")
    except Exception as e:
        LOGGER.warning("Failed to load gbrain memories: %s", e)
    return memories


# ── Invalidation logic ────────────────────────────────────────────────────────


@dataclass
class InvalidationCandidate:
    """A memory that has been superseded by a newer fact."""
    superseded_id: str
    superseded_text: str
    superseded_created_at: str
    superseding_id: str
    superseding_text: str
    superseding_created_at: str
    fact_key: str
    confidence: float  # 0-1

    def to_dict(self) -> dict:
        return {
            "superseded": {
                "memory_id": self.superseded_id,
                "text": self.superseded_text[:200],
                "created_at": self.superseded_created_at,
            },
            "superseding": {
                "memory_id": self.superseding_id,
                "text": self.superseding_text[:200],
                "created_at": self.superseding_created_at,
            },
            "fact_key": self.fact_key,
            "confidence": round(self.confidence, 3),
        }

    confidence: float

    def to_dict(self) -> dict:
        return {
            "superseded": {
                "memory_id": self.superseded_id,
                "text": self.superseded_text[:200],
                "created_at": self.superseded_created_at,
            },
            "superseding": {
                "memory_id": self.superseding_id,
                "text": self.superseding_text[:200],
                "created_at": self.superseding_created_at,
            },
            "fact_key": self.fact_key,
            "confidence": round(self.confidence, 3),
        }


def _parse_datetime(ts: str) -> datetime:
    """Parse ISO datetime string, return epoch datetime on failure."""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return datetime.min.replace(tzinfo=timezone.utc)


def find_invalidation_candidates(memories: List[Dict[str, Any]]) -> List[InvalidationCandidate]:
    """Find memories superseded by newer facts about the same entity.

    Two memories are considered contradictory if:
      1. They share the same fact_key (same entity + similar numeric/date values)
      2. The newer one has different semantic content (different words)
      3. Both are classified as fact-typed
    """
    # Group by fact_key
    key_memories: Dict[str, List[Dict[str, Any]]] = {}
    for mem in memories:
        entities = _extract_fact_entities(mem["text"])
        fact_key = _extract_fact_key(mem["text"], entities)
        mem["_fact_key"] = fact_key
        key_memories.setdefault(fact_key, []).append(mem)

    candidates: List[InvalidationCandidate] = []

    for fact_key, group in key_memories.items():
        if len(group) < 2:
            continue

        # Sort by created_at descending (newest first)
        sorted_group = sorted(
            group,
            key=lambda m: _parse_datetime(m.get("created_at") or "1970-01-01"),
            reverse=True,
        )
        newest = sorted_group[0]

        # Check if any older memory contradicts the newest
        for older in sorted_group[1:]:
            newer_text = newest["text"].lower()
            older_text = older["text"].lower()

            # Skip if texts are nearly identical
            if newer_text == older_text:
                continue

            # Compute simple contradiction signal: shared key numbers/dates
            # but different surrounding words
            newer_nums = set(_NUMBER_RE.findall(newer_text))
            older_nums = set(_NUMBER_RE.findall(older_text))

            # If same entity AND same key numbers but different narrative → potential invalidation
            shared_entities = set(_extract_fact_entities(newest["text"])) & set(
                _extract_fact_entities(older["text"])
            )
            if not shared_entities:
                continue

            # Check for contradiction signals
            contradiction_signals = 0
            if newer_nums and older_nums and newer_nums != older_nums:
                contradiction_signals += 2  # numeric value changed
            if len(shared_entities) >= 1:
                contradiction_signals += 1  # same entity confirmed

            confidence = min(1.0, contradiction_signals / 3.0)
            if confidence < 0.3:
                continue

            candidates.append(InvalidationCandidate(
                superseded_id=older["memory_id"],
                superseded_text=older["text"],
                superseded_created_at=older.get("created_at", ""),
                superseding_id=newest["memory_id"],
                superseding_text=newest["text"],
                superseding_created_at=newest.get("created_at", ""),
                fact_key=fact_key,
                confidence=confidence,
            ))

    # Sort by confidence descending
    candidates.sort(key=lambda c: c.confidence, reverse=True)
    return candidates


def mark_as_invalidated(
    candidates: List[InvalidationCandidate],
    dry_run: bool = True,
) -> Tuple[int, int]:
    """Mark superseded memories as invalidated in gbrain.

    Returns (marked_count, skipped_count).
    """
    marked = 0
    skipped = 0

    try:
        conn = _get_gbrain_read_access()
        cursor = conn.cursor()

        for candidate in candidates:
            if dry_run:
                LOGGER.info(
                    "[dry-run] Would invalidate %s (superseded by %s): %s",
                    candidate.superseded_id,
                    candidate.superseding_id,
                    candidate.superseded_text[:80],
                )
                skipped += 1
                continue

            cursor.execute(
                '''
                UPDATE memories
                SET metadata = JSON_SET(
                    COALESCE(JSON(metadata, '{}'), '{}'),
                    '$.invalidated', TRUE,
                    '$.invalidated_at', ?,
                    '$.superseded_by', ?,
                    '$.invalidation_confidence', ?
                )
                WHERE id = ?
                ''',
                (
                    datetime.now(timezone.utc).isoformat(),
                    candidate.superseding_id,
                    candidate.confidence,
                    candidate.superseded_id,
                ),
            )
            if cursor.rowcount > 0:
                marked += 1
                LOGGER.info(
                    "Invalidated %s (confidence=%.2f): %s",
                    candidate.superseded_id,
                    candidate.confidence,
                    candidate.superseded_text[:80],
                )
            else:
                skipped += 1

        conn.commit()
        conn.close()
    except FileNotFoundError:
        LOGGER.warning("gbrain timeline store not found; cannot mark invalidations")
    except Exception as e:
        LOGGER.error("Failed to mark invalidations: %s", e)

    return marked, skipped


# ── CLI commands ──────────────────────────────────────────────────────────────


def cmd_check(args) -> None:
    """Run invalidation check (dry-run)."""
    print("🔍 Loading fact-typed memories from gbrain...")
    memories = _load_timeline_memories(limit=args.limit)
    print(f"   Loaded {len(memories)} fact-typed memories")

    print("🔍 Finding invalidation candidates...")
    candidates = find_invalidation_candidates(memories)
    print(f"   Found {len(candidates)} invalidation candidates")

    if not candidates:
        print("\n✅ No invalidation candidates found")
        return

    print(f"\n{'='*80}")
    print(f"TEMPORAL INVALIDATION CANDIDATES (confidence >= {args.min_confidence:.1f})")
    print(f"{'='*80}\n")

    for i, c in enumerate(candidates, 1):
        if c.confidence < args.min_confidence:
            continue
        print(f"  [{i}] CONFIDENCE={c.confidence:.2f} | KEY={c.fact_key[:60]}")
        print(f"      SUPERSEDED ({c.superseded_created_at[:10]}): {c.superseded_text[:120]}")
        print(f"      SUPERSEDING ({c.superseding_created_at[:10]}): {c.superseding_text[:120]}")
        print()

    if args.apply:
        print(f"\n{'='*80}")
        marked, skipped = mark_as_invalidated(candidates, dry_run=False)
        print(f"✅ Marked {marked} memories as invalidated ({skipped} skipped)")
    else:
        print(f"\n[dry-run] Pass --apply to actually mark these as invalidated")


def cmd_report(args) -> None:
    """Show invalidation report from gbrain storage (same storage mark_as_invalidated writes to)."""
    try:
        conn = _get_gbrain_read_access()
    except FileNotFoundError as e:
        print(f"gbrain timeline store not found: {e}")
        return
    cursor = conn.cursor()
    try:
        cursor.execute(
            '''
            SELECT COUNT(*) FROM memories
            WHERE metadata LIKE '%invalidated'
            ''',
        )
        total = cursor.fetchone()[0]
        print(f"📋 Invalidation Report")
        print(f"   Total invalidated memories: {total}")

        cursor.execute(
            '''
            SELECT metadata FROM memories
            WHERE metadata LIKE '%invalidated%'
            LIMIT 5
            ''',
        )
        recent = cursor.fetchall()
        if recent:
            print(f"   Recent samples:")
            for row in recent:
                try:
                    meta = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                    inv = meta.get("invalidated") or {}
                    print(f"      - invalidated_at={inv.get('invalidated_at', '?')[:19]} "
                          f"confidence={inv.get('invalidation_confidence', '?')}")
                except Exception:
                    pass
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Temporal Invalidation — fact governance for rainevo (Step 4)"
    )
    subparsers = parser.add_subparsers(dest="command", help="命令")

    check_parser = subparsers.add_parser("check", help="检查失效候选 (dry-run)")
    check_parser.add_argument("--limit", type=int, default=2000, help="检查的记忆上限")
    check_parser.add_argument("--min-confidence", type=float, default=0.3, help="最低置信度阈值")
    check_parser.add_argument("--apply", action="store_true", help="实际标记失效 (默认dry-run)")
    check_parser.set_defaults(func=cmd_check)

    report_parser = subparsers.add_parser("report", help="查看失效报告")
    report_parser.set_defaults(func=cmd_report)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)
    args.func(args)


if __name__ == "__main__":
    main()
