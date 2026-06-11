#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Score recent recall logs and emit source_memory_id hotspots as JSON."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
RECALL_LOG_DIR = _WORKSPACE_ROOT / "memory" / ".recall-log"
LOOKBACK_DAYS = 7
HALF_LIFE_DAYS = 7
DECAY_LAMBDA = math.log(2) / HALF_LIFE_DAYS


def _load_recent_entries(now: datetime) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for days_ago in range(LOOKBACK_DAYS):
        day = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        log_path = RECALL_LOG_DIR / f"recall-{day}.jsonl"
        if not log_path.exists():
            continue
        try:
            with log_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        item = json.loads(raw)
                    except Exception:
                        continue
                    if isinstance(item, dict):
                        entries.append(item)
        except Exception:
            continue
    return entries


def _parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except Exception:
        return None


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


def score_recall_hotspots() -> List[Dict[str, Any]]:
    now = datetime.now().astimezone()
    entries = _load_recent_entries(now)
    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for entry in entries:
        source_memory_id = str(entry.get("source_memory_id") or "").strip()
        if not source_memory_id:
            continue
        grouped[source_memory_id].append(entry)

    results: List[Dict[str, Any]] = []
    for source_memory_id, hits in grouped.items():
        recall_count = len(hits)
        if recall_count <= 0:
            continue

        query_hashes = {
            str(hit.get("query_hash") or "").strip()
            for hit in hits
            if str(hit.get("query_hash") or "").strip()
        }
        avg_relevance_score = sum(_safe_float(hit.get("final_score")) for hit in hits) / recall_count
        query_diversity_ratio = len(query_hashes) / recall_count if recall_count else 0.0
        normalized_recall_count = min(recall_count / 10.0, 1.0)

        last_recall_at = max(
            (_parse_timestamp(hit.get("ts")) for hit in hits),
            default=None,
        )
        if last_recall_at is None:
            days_since_last_recall = LOOKBACK_DAYS
            time_decay_factor = 0.0
        else:
            days_since_last_recall = max((now - last_recall_at).total_seconds() / 86400.0, 0.0)
            time_decay_factor = math.exp(-DECAY_LAMBDA * days_since_last_recall)

        score = (
            0.40 * normalized_recall_count
            + 0.25 * avg_relevance_score
            + 0.20 * query_diversity_ratio
            + 0.15 * time_decay_factor
        )

        results.append(
            {
                "source_memory_id": source_memory_id,
                "score": round(score, 6),
                "recall_count": recall_count,
                "avg_relevance_score": round(avg_relevance_score, 6),
                "query_diversity_ratio": round(query_diversity_ratio, 6),
                "time_decay_factor": round(time_decay_factor, 6),
                "normalized_recall_count": round(normalized_recall_count, 6),
                "unique_queries": len(query_hashes),
                "last_recall_at": last_recall_at.isoformat() if last_recall_at else None,
                "days_since_last_recall": round(days_since_last_recall, 6),
            }
        )

    results.sort(key=lambda item: (item["score"], item["recall_count"], item["source_memory_id"]), reverse=True)
    return results


def main() -> int:
    print(json.dumps(score_recall_hotspots(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
