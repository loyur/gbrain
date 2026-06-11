#!/usr/bin/env python3
"""Run a read-only real-news canary for the 8B crawler preprocess backend."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

os.environ.setdefault("SF_CRAWLER_PREPROCESS_BACKEND", "mlx")
os.environ.setdefault(
    "SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH",
    "",
)
os.environ.setdefault("SF_CRAWLER_PREPROCESS_MLX_FALLBACK", "0")

from scripts.model_distillation.eval_8b_production_preprocess_gate import validate_normalized_payload  # noqa: E402
from skills.SupremeFormless.core.framework.models import NewsItem  # noqa: E402
from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402
from skills.SupremeFormless.data.crawlers.llm_preprocess import (  # noqa: E402
    _compact_text,
    _extract_explicit_a_share_codes,
    preprocess_news_item,
)


def _rows_to_items(rows: list[tuple[Any, Any, Any, Any]]) -> list[NewsItem]:
    items: list[NewsItem] = []
    seen: set[str] = set()
    for msg_id, source, title, content in rows:
        key = str(msg_id)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            NewsItem(
                msg_id=key,
                source=str(source or "news_data"),
                title=str(title or ""),
                content=str(content or ""),
            )
        )
    return items


def load_recent_news(limit: int) -> list[NewsItem]:
    import psycopg

    if limit <= 0:
        return []

    sql = """
        SELECT msg_id, source, title, content
          FROM news_data
         WHERE COALESCE(title, '') <> ''
         ORDER BY COALESCE(pub_date, created_at) DESC NULLS LAST
         LIMIT %s
    """
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (limit,))
            rows = cur.fetchall()
    return _rows_to_items(rows)


def load_explicit_code_news(limit: int, *, exclude_ids: set[str] | None = None) -> list[NewsItem]:
    import psycopg

    if limit <= 0:
        return []
    exclude_ids = exclude_ids or set()
    sql = """
        SELECT msg_id, source, title, content
          FROM news_data
         WHERE COALESCE(title, '') <> ''
           AND (COALESCE(title, '') || ' ' || COALESCE(content, '')) ~* %s
         ORDER BY COALESCE(pub_date, created_at) DESC NULLS LAST
         LIMIT %s
    """
    pattern = r"((SH|SZ|BJ)\d{6}|\d{6}\.(SH|SZ|BJ))"
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (pattern, limit + len(exclude_ids)))
            rows = cur.fetchall()
    return [item for item in _rows_to_items(rows) if item.msg_id not in exclude_ids][:limit]


def run_item(item: NewsItem) -> dict[str, Any]:
    started = time.monotonic()
    processed = preprocess_news_item(item, source_name=item.source)
    elapsed = time.monotonic() - started
    payload = processed.extra.get("llm_preprocess") if processed.extra else None
    failures: list[str] = []
    effective_text = _compact_text(item.content or item.title)
    explicit_codes = _extract_explicit_a_share_codes(f"{item.title}\n{effective_text}")[:8]
    if not isinstance(payload, dict):
        failures.append("missing llm_preprocess payload")
    else:
        failures.extend(validate_normalized_payload(payload))
        missing_codes = [code for code in explicit_codes if code not in payload.get("stock_codes", [])]
        if missing_codes:
            failures.append(f"missing explicit source stock_codes: {','.join(missing_codes)}")
    return {
        "msg_id": item.msg_id,
        "source": item.source,
        "title": item.title,
        "elapsed_sec": round(elapsed, 3),
        "explicit_source_codes": explicit_codes,
        "passed": not failures,
        "failures": failures,
        "payload": payload,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run read-only real-news canary for 8B preprocess")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--explicit-code-limit", type=int, default=0)
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/20260516_8b_v11_real_crawler_canary.json"))
    parser.add_argument("--dry-run-list", action="store_true", help="Only list selected rows without calling the model.")
    args = parser.parse_args()

    recent_items = load_recent_news(args.limit)
    explicit_items = load_explicit_code_news(args.explicit_code_limit, exclude_ids={item.msg_id for item in recent_items})
    items = recent_items + explicit_items
    if args.dry_run_list:
        rows = [
            {
                "msg_id": item.msg_id,
                "source": item.source,
                "title": item.title,
                "explicit_source_codes": _extract_explicit_a_share_codes(f"{item.title}\n{item.content}"),
            }
            for item in items
        ]
        result = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "dry_run_list": True,
            "total": len(rows),
            "recent_limit": args.limit,
            "explicit_code_limit": args.explicit_code_limit,
            "rows": rows,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    rows = [run_item(item) for item in items]
    result = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "backend": os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", ""),
        "adapter": os.environ.get("SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH", ""),
        "recent_limit": args.limit,
        "explicit_code_limit": args.explicit_code_limit,
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "failed": sum(1 for row in rows if not row["passed"]),
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
