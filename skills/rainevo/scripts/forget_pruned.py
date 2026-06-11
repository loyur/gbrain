#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Retired compatibility entrypoint for the old ontology prune flow."""

from __future__ import annotations

import argparse
import json
from typing import Any, Dict


def run_prune(
    max_age_days: int = 30,
    topic_max_age_days: int = 14,
    recall_threshold: float = 0.1,
    dry_run: bool = True,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return a successful no-op result after ontology retirement."""
    return {
        "ok": True,
        "skipped": True,
        "retired": True,
        "dry_run": dry_run,
        "total_candidates": 0,
        "candidates": [],
        "deleted_count": 0,
        "deleted_ids": [],
        "max_age_days": max_age_days,
        "topic_max_age_days": topic_max_age_days,
        "recall_threshold": recall_threshold,
        "limit": limit,
        "note": "ontology prune retired; gbrain-backed memory is governed by fusion queue and recall policies",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Retired ontology prune compatibility entrypoint")
    parser.add_argument("--dry-run", action="store_true", help="Compatibility flag; no data is changed")
    parser.add_argument("--execute", action="store_true", help="Compatibility flag; no data is changed")
    parser.add_argument("--max-age-days", type=int, default=30)
    parser.add_argument("--topic-max-age-days", type=int, default=14)
    parser.add_argument("--recall-threshold", type=float, default=0.1)
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()

    if args.execute and args.dry_run:
        parser.error("--dry-run and --execute cannot be used together")

    result = run_prune(
        max_age_days=args.max_age_days,
        topic_max_age_days=args.topic_max_age_days,
        recall_threshold=args.recall_threshold,
        dry_run=not args.execute,
        limit=args.limit,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("[SKIP] ontology prune retired; no data changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
