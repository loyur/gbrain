#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared crawl-batch bookkeeping for stock sentiment collectors."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from skills.SupremeFormless.core.settings import get_db_url


CREATE_BATCH_TABLES_SQL = """
CREATE SCHEMA IF NOT EXISTS sf;

CREATE TABLE IF NOT EXISTS sf.sentiment_crawl_batch (
    batch_id UUID PRIMARY KEY,
    source VARCHAR(32) NOT NULL,
    schedule_slot VARCHAR(32),
    started_at TIMESTAMP NOT NULL DEFAULT now(),
    finished_at TIMESTAMP,
    status VARCHAR(32) NOT NULL,
    expected_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    skip_reason TEXT,
    CONSTRAINT sentiment_crawl_batch_source_check
        CHECK (source IN ('xueqiu', 'jiuyan')),
    CONSTRAINT sentiment_crawl_batch_schedule_slot_check
        CHECK (schedule_slot IS NULL OR schedule_slot IN ('noon', 'evening')),
    CONSTRAINT sentiment_crawl_batch_status_check
        CHECK (status IN ('running', 'completed', 'partial', 'skipped', 'failed')),
    CONSTRAINT sentiment_crawl_batch_counts_check
        CHECK (expected_count >= 0 AND success_count >= 0 AND error_count >= 0)
);

CREATE TABLE IF NOT EXISTS sf.sentiment_crawl_batch_item (
    id SERIAL PRIMARY KEY,
    batch_id UUID NOT NULL REFERENCES sf.sentiment_crawl_batch(batch_id) ON DELETE CASCADE,
    ts_code VARCHAR(20),
    name VARCHAR(128),
    status VARCHAR(32) NOT NULL,
    total_posts INTEGER NOT NULL DEFAULT 0,
    relevant_posts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    diagnostics JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT sentiment_crawl_batch_item_status_check
        CHECK (status IN ('success', 'failed', 'skipped')),
    CONSTRAINT sentiment_crawl_batch_item_counts_check
        CHECK (total_posts >= 0 AND relevant_posts >= 0)
);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_source_started
    ON sf.sentiment_crawl_batch (source, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_item_batch
    ON sf.sentiment_crawl_batch_item (batch_id);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_item_stock
    ON sf.sentiment_crawl_batch_item (ts_code);
"""

_tables_ensured = False


@dataclass(frozen=True)
class BatchSummary:
    status: str
    success_count: int
    error_count: int
    skip_reason: str | None = None


def infer_schedule_slot(now: datetime | None = None) -> str:
    override = os.environ.get("SENTIMENT_SCHEDULE_SLOT", "").strip().lower()
    if override in {"noon", "evening"}:
        return override
    current = now or datetime.now()
    return "noon" if current.hour < 15 else "evening"


def ensure_batch_tables(conn: psycopg.Connection[Any] | None = None) -> None:
    global _tables_ensured
    if _tables_ensured:
        return
    if conn is not None:
        conn.execute(CREATE_BATCH_TABLES_SQL)
        _tables_ensured = True
        return
    with psycopg.connect(get_db_url()) as owned:
        owned.execute(CREATE_BATCH_TABLES_SQL)
        owned.commit()
        _tables_ensured = True


def compute_batch_summary(
    *,
    expected_count: int,
    success_count: int,
    error_count: int,
    skip_reason: str | None = None,
) -> BatchSummary:
    expected = max(0, int(expected_count))
    successes = max(0, int(success_count))
    errors = max(0, int(error_count))
    if skip_reason or expected == 0:
        return BatchSummary("skipped", successes, errors, skip_reason or "no_stocks")
    if successes >= expected and errors == 0:
        return BatchSummary("completed", successes, errors)
    if successes > 0:
        return BatchSummary("partial", successes, errors)
    return BatchSummary("failed", successes, errors)


def create_batch(
    *,
    source: str,
    expected_count: int,
    schedule_slot: str | None = None,
) -> UUID:
    batch_id = uuid4()
    with psycopg.connect(get_db_url()) as conn:
        ensure_batch_tables(conn)
        conn.execute(
            """
            INSERT INTO sf.sentiment_crawl_batch
                (batch_id, source, schedule_slot, started_at, status, expected_count)
            VALUES (%s, %s, %s, now(), 'running', %s)
            """,
            (batch_id, source, schedule_slot or infer_schedule_slot(), expected_count),
        )
        conn.commit()
    return batch_id


def insert_batch_item(
    *,
    batch_id: UUID,
    ts_code: str,
    name: str,
    status: str,
    total_posts: int = 0,
    relevant_posts: int = 0,
    error: str | None = None,
    diagnostics: dict[str, Any] | None = None,
) -> None:
    with psycopg.connect(get_db_url()) as conn:
        conn.execute(
            """
            INSERT INTO sf.sentiment_crawl_batch_item
                (batch_id, ts_code, name, status, total_posts, relevant_posts, error, diagnostics)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                batch_id,
                ts_code,
                name,
                status,
                max(0, int(total_posts or 0)),
                max(0, int(relevant_posts or 0)),
                error,
                Jsonb(diagnostics or {}),
            ),
        )
        conn.commit()


def finish_batch(
    *,
    batch_id: UUID,
    expected_count: int,
    success_count: int,
    error_count: int,
    skip_reason: str | None = None,
) -> BatchSummary:
    with psycopg.connect(get_db_url()) as conn:
        row = conn.execute(
            """
            SELECT expected_count
            FROM sf.sentiment_crawl_batch
            WHERE batch_id = %s
            """,
            (batch_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"sentiment crawl batch not found: {batch_id}")

        db_expected_count = int(row[0])
        assert int(expected_count) == db_expected_count, (
            f"finish_batch expected_count mismatch: passed={expected_count} "
            f"db={db_expected_count} batch_id={batch_id}"
        )
        summary = compute_batch_summary(
            expected_count=db_expected_count,
            success_count=success_count,
            error_count=error_count,
            skip_reason=skip_reason,
        )
        conn.execute(
            """
            UPDATE sf.sentiment_crawl_batch
            SET finished_at = now(),
                status = %s,
                success_count = %s,
                error_count = %s,
                skip_reason = %s
            WHERE batch_id = %s
            """,
            (summary.status, summary.success_count, summary.error_count, summary.skip_reason, batch_id),
        )
        conn.commit()
    return summary


def record_skipped_batch(
    *,
    source: str,
    stocks: list[Any],
    skip_reason: str,
    schedule_slot: str | None = None,
) -> UUID:
    batch_id = create_batch(source=source, expected_count=len(stocks), schedule_slot=schedule_slot)
    for stock in stocks:
        insert_batch_item(
            batch_id=batch_id,
            ts_code=str(getattr(stock, "ts_code", "") or getattr(stock, "crawl_code", "")),
            name=str(getattr(stock, "name", "")),
            status="skipped",
            error=skip_reason,
            diagnostics={"skip_reason": skip_reason},
        )
    finish_batch(
        batch_id=batch_id,
        expected_count=len(stocks),
        success_count=0,
        error_count=0,
        skip_reason=skip_reason,
    )
    return batch_id
