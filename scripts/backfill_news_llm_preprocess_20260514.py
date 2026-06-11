#!/usr/bin/env python3
"""Backfill 8B llm_preprocess metadata for 2026-05-14 news_data rows."""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from skills.SupremeFormless.core.framework.models import NewsItem
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_item


TARGET_DATE = date(2026, 5, 14)
JSON_FIELD = "extended_fields"


@dataclass
class BackfillStats:
    total: int = 0
    success: int = 0
    failed: int = 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill news_data.extended_fields['llm_preprocess'] for a single crawl date."
    )
    parser.add_argument("--date", default=TARGET_DATE.isoformat(), help="Target date in YYYY-MM-DD format.")
    parser.add_argument("--limit", type=int, default=0, help="Optional row limit for controlled runs.")
    parser.add_argument("--dry-run", action="store_true", help="Run preprocessing without updating the database.")
    return parser.parse_args()


def pending_count(conn: psycopg.Connection[Any], target_date: date) -> int:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT COUNT(*)
            FROM public.news_data
            WHERE DATE(COALESCE(pub_date, created_at)) = %s
              AND (
                {JSON_FIELD} IS NULL
                OR NOT ({JSON_FIELD} ? 'llm_preprocess')
                OR {JSON_FIELD}->'llm_preprocess' = 'null'::jsonb
              )
            """,
            (target_date,),
        )
        row = cur.fetchone()
    return int(row[0] if row else 0)


def fetch_pending_rows(
    conn: psycopg.Connection[Any],
    target_date: date,
    *,
    limit: int = 0,
) -> list[dict[str, Any]]:
    limit_sql = "LIMIT %s" if limit > 0 else ""
    params: list[Any] = [target_date]
    if limit > 0:
        params.append(limit)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""
            SELECT
                id,
                msg_id,
                title,
                content,
                pub_date,
                created_at,
                source,
                category,
                author,
                url,
                stock_codes,
                {JSON_FIELD} AS extra
            FROM public.news_data
            WHERE DATE(COALESCE(pub_date, created_at)) = %s
              AND (
                {JSON_FIELD} IS NULL
                OR NOT ({JSON_FIELD} ? 'llm_preprocess')
                OR {JSON_FIELD}->'llm_preprocess' = 'null'::jsonb
              )
            ORDER BY COALESCE(pub_date, created_at), id
            {limit_sql}
            """,
            params,
        )
        return list(cur.fetchall())


def row_to_news_item(row: dict[str, Any]) -> NewsItem:
    extra = row.get("extra")
    if not isinstance(extra, dict):
        extra = {}
    stock_codes = row.get("stock_codes") or []
    return NewsItem(
        msg_id=str(row.get("msg_id") or row["id"]),
        title=str(row.get("title") or ""),
        content=str(row.get("content") or ""),
        pub_date=row.get("pub_date"),
        source=str(row.get("source") or ""),
        category=str(row.get("category") or ""),
        author=str(row.get("author") or ""),
        url=str(row.get("url") or ""),
        stock_codes=list(stock_codes),
        extra=dict(extra),
        created_at=row.get("created_at"),
    )


def update_extra(conn: psycopg.Connection[Any], row_id: int, extra: dict[str, Any]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE public.news_data
            SET {JSON_FIELD} = %s
            WHERE id = %s
              AND (
                {JSON_FIELD} IS NULL
                OR NOT ({JSON_FIELD} ? 'llm_preprocess')
                OR {JSON_FIELD}->'llm_preprocess' = 'null'::jsonb
              )
            """,
            (Jsonb(extra), row_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError(f"row {row_id} was not updated; rowcount={cur.rowcount}")


def backfill(target_date: date, *, limit: int = 0, dry_run: bool = False) -> BackfillStats:
    stats = BackfillStats()
    with psycopg.connect(get_db_url()) as conn:
        stats.total = pending_count(conn, target_date)
        rows = fetch_pending_rows(conn, target_date, limit=limit)
        logging.info("pending rows for %s: %d", target_date, stats.total)
        if limit > 0:
            logging.info("processing limited subset: %d", len(rows))

        for row in rows:
            row_id = int(row["id"])
            try:
                item = row_to_news_item(row)
                processed = preprocess_news_item(item, source_name=item.source)
                result = (processed.extra or {}).get("llm_preprocess")
                if result is None:
                    raise RuntimeError("preprocess returned no llm_preprocess result")
                if not dry_run:
                    update_extra(conn, row_id, processed.extra)
                    conn.commit()
                stats.success += 1
                logging.info("processed row id=%s msg_id=%s", row_id, item.msg_id)
            except Exception as exc:  # noqa: BLE001 - keep batch moving and report failures.
                conn.rollback()
                stats.failed += 1
                logging.exception("failed row id=%s: %s", row_id, exc)

    if limit > 0:
        stats.total = len(rows)
    return stats


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args()
    target_date = date.fromisoformat(args.date)
    stats = backfill(target_date, limit=args.limit, dry_run=args.dry_run)
    print(f"total={stats.total} success={stats.success} failed={stats.failed}")
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
