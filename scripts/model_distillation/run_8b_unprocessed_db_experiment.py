#!/usr/bin/env python3
"""Evaluate the 8B crawler preprocess candidate on unprocessed news_data rows."""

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

import psycopg  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from scripts.model_distillation.eval_8b_production_preprocess_gate import validate_normalized_payload  # noqa: E402
from skills.SupremeFormless.core.framework.models import NewsItem  # noqa: E402
from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402
from skills.SupremeFormless.data.crawlers.llm_preprocess import (  # noqa: E402
    _compact_text,
    _extract_explicit_a_share_codes,
    preprocess_news_item,
)


def load_unprocessed_rows(*, limit: int, per_source: int, explicit_only: bool) -> list[tuple[Any, ...]]:
    explicit_filter = ""
    if explicit_only:
        explicit_filter = "AND (COALESCE(title, '') || ' ' || COALESCE(content, '')) ~* %s"
    sql = """
        WITH ranked AS (
            SELECT
                msg_id, source, title, content, pub_date, url, category,
                stock_codes, extended_fields,
                ROW_NUMBER() OVER (
                    PARTITION BY COALESCE(NULLIF(source, ''), '__empty__')
                    ORDER BY COALESCE(pub_date, created_at) DESC NULLS LAST, created_at DESC
                ) AS rn
            FROM news_data
            WHERE COALESCE(title, '') <> ''
              AND NOT (COALESCE(extended_fields, '{}'::jsonb) ? 'llm_preprocess')
              __EXPLICIT_FILTER__
        )
        SELECT msg_id, source, title, content, pub_date, url, category, stock_codes, extended_fields
        FROM ranked
        WHERE rn <= %s
        ORDER BY rn, COALESCE(NULLIF(source, ''), '__empty__'), COALESCE(pub_date, now()) DESC NULLS LAST
        LIMIT %s
    """.replace("__EXPLICIT_FILTER__", explicit_filter)
    params: tuple[Any, ...]
    if explicit_only:
        params = (r"((SH|SZ|BJ)\d{6}|\d{6}\.(SH|SZ|BJ))", per_source, limit)
    else:
        params = (per_source, limit)
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def row_to_item(row: tuple[Any, ...]) -> NewsItem:
    msg_id, source, title, content, pub_date, url, category, stock_codes, extended_fields = row
    return NewsItem(
        msg_id=str(msg_id),
        source=str(source or "news_data"),
        title=str(title or ""),
        content=str(content or ""),
        pub_date=pub_date,
        url=str(url or ""),
        category=str(category or ""),
        stock_codes=[str(code) for code in (stock_codes or [])],
        extra=dict(extended_fields or {}),
    )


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
        "original_stock_codes": item.stock_codes,
        "extra": processed.extra,
    }


def write_back(rows: list[dict[str, Any]]) -> int:
    passed_rows = [row for row in rows if row["passed"] and isinstance(row.get("extra"), dict)]
    if not passed_rows:
        return 0
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            updated = 0
            for row in passed_rows:
                cur.execute(
                    """
                    UPDATE news_data
                       SET extended_fields = %s,
                           updated_at = NOW()
                     WHERE msg_id = %s
                    """,
                    (Jsonb(row["extra"]), row["msg_id"]),
                )
                updated += cur.rowcount
        conn.commit()
    return updated


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_source: dict[str, dict[str, int]] = {}
    for row in rows:
        bucket = by_source.setdefault(row["source"], {"total": 0, "passed": 0, "failed": 0})
        bucket["total"] += 1
        if row["passed"]:
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1
    elapsed = [row["elapsed_sec"] for row in rows]
    return {
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "failed": sum(1 for row in rows if not row["passed"]),
        "avg_elapsed_sec": round(sum(elapsed) / len(elapsed), 3) if elapsed else None,
        "max_elapsed_sec": max(elapsed) if elapsed else None,
        "min_elapsed_sec": min(elapsed) if elapsed else None,
        "by_source": by_source,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 8B MLX experiment on unprocessed news_data rows")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--per-source", type=int, default=3)
    parser.add_argument("--explicit-only", action="store_true", help="Only sample rows with explicit .SH/.SZ/.BJ A-share codes.")
    parser.add_argument("--write-back", action="store_true", help="Write passed preprocess payloads back to news_data.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/model_tuning/20260516_8b_v11_unprocessed_db_experiment.json"),
    )
    args = parser.parse_args()

    items = [
        row_to_item(row)
        for row in load_unprocessed_rows(limit=args.limit, per_source=args.per_source, explicit_only=args.explicit_only)
    ]
    rows = [run_item(item) for item in items]
    updated_rows = write_back(rows) if args.write_back and all(row["passed"] for row in rows) else 0
    summary = summarize(rows)
    result = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "backend": os.environ.get("SF_CRAWLER_PREPROCESS_BACKEND", ""),
        "adapter": os.environ.get("SF_CRAWLER_PREPROCESS_MLX_ADAPTER_PATH", ""),
        "fallback": os.environ.get("SF_CRAWLER_PREPROCESS_MLX_FALLBACK", ""),
        "limit": args.limit,
        "per_source": args.per_source,
        "explicit_only": args.explicit_only,
        "write_back": args.write_back,
        "updated_rows": updated_rows,
        **summary,
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["failed"] == 0 and result["total"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
