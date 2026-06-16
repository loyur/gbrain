from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import psycopg
import pytest

from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.sentiment import crawl_batch


def test_infer_schedule_slot_can_be_overridden(monkeypatch):
    monkeypatch.setenv("SENTIMENT_SCHEDULE_SLOT", "evening")

    assert crawl_batch.infer_schedule_slot(datetime(2026, 5, 13, 11, 40)) == "evening"


def test_compute_batch_summary_completed_partial_failed_and_skipped():
    assert crawl_batch.compute_batch_summary(
        expected_count=10,
        success_count=10,
        error_count=0,
    ).status == "completed"
    assert crawl_batch.compute_batch_summary(
        expected_count=10,
        success_count=8,
        error_count=2,
    ).status == "partial"
    assert crawl_batch.compute_batch_summary(
        expected_count=10,
        success_count=0,
        error_count=10,
    ).status == "failed"

    skipped = crawl_batch.compute_batch_summary(
        expected_count=10,
        success_count=0,
        error_count=0,
        skip_reason="low_memory",
    )
    assert skipped.status == "skipped"
    assert skipped.skip_reason == "low_memory"


def test_batch_table_sql_defines_required_tables():
    sql = crawl_batch.CREATE_BATCH_TABLES_SQL

    assert "sf.sentiment_crawl_batch" in sql
    assert "sf.sentiment_crawl_batch_item" in sql
    assert "batch_id UUID PRIMARY KEY" in sql
    assert "diagnostics JSONB" in sql


def _real_db_conn_or_skip():
    try:
        return psycopg.connect(get_db_url())
    except Exception as exc:
        pytest.skip(f"postgres unavailable for batch integration test: {exc}")


def _delete_batch(batch_id):
    with _real_db_conn_or_skip() as conn:
        conn.execute("DELETE FROM sf.sentiment_crawl_batch WHERE batch_id = %s", (batch_id,))
        conn.commit()


def test_batch_crud_flow_on_real_postgres(monkeypatch):
    monkeypatch.setattr(crawl_batch, "_tables_ensured", False)
    batch_id = crawl_batch.create_batch(source="xueqiu", expected_count=2, schedule_slot="noon")
    try:
        crawl_batch.insert_batch_item(
            batch_id=batch_id,
            ts_code="000001.SZ",
            name="平安银行",
            status="success",
            total_posts=12,
            relevant_posts=5,
            diagnostics={"stage": "test"},
        )
        crawl_batch.insert_batch_item(
            batch_id=batch_id,
            ts_code="000002.SZ",
            name="万科A",
            status="failed",
            error="network",
        )

        summary = crawl_batch.finish_batch(
            batch_id=batch_id,
            expected_count=2,
            success_count=1,
            error_count=1,
        )

        assert summary.status == "partial"
        with _real_db_conn_or_skip() as conn:
            batch_row = conn.execute(
                """
                SELECT source, schedule_slot, status, expected_count, success_count, error_count
                FROM sf.sentiment_crawl_batch
                WHERE batch_id = %s
                """,
                (batch_id,),
            ).fetchone()
            item_count = conn.execute(
                "SELECT COUNT(*) FROM sf.sentiment_crawl_batch_item WHERE batch_id = %s",
                (batch_id,),
            ).fetchone()[0]
        assert batch_row == ("xueqiu", "noon", "partial", 2, 1, 1)
        assert item_count == 2
    finally:
        _delete_batch(batch_id)


def test_finish_batch_asserts_expected_count_against_db(monkeypatch):
    monkeypatch.setattr(crawl_batch, "_tables_ensured", False)
    batch_id = crawl_batch.create_batch(source="xueqiu", expected_count=3, schedule_slot="evening")
    try:
        with pytest.raises(AssertionError, match="expected_count mismatch"):
            crawl_batch.finish_batch(
                batch_id=batch_id,
                expected_count=2,
                success_count=2,
                error_count=0,
            )
    finally:
        _delete_batch(batch_id)


def test_record_skipped_batch_crud_flow_on_real_postgres(monkeypatch):
    monkeypatch.setattr(crawl_batch, "_tables_ensured", False)
    stocks = [
        SimpleNamespace(ts_code="000001.SZ", crawl_code="SZ000001", name="平安银行"),
        SimpleNamespace(ts_code="000002.SZ", crawl_code="SZ000002", name="万科A"),
    ]
    batch_id = crawl_batch.record_skipped_batch(
        source="jiuyan",
        stocks=stocks,
        skip_reason="low_memory",
        schedule_slot="evening",
    )
    try:
        with _real_db_conn_or_skip() as conn:
            batch_row = conn.execute(
                """
                SELECT source, schedule_slot, status, expected_count, success_count, error_count, skip_reason
                FROM sf.sentiment_crawl_batch
                WHERE batch_id = %s
                """,
                (batch_id,),
            ).fetchone()
            item_rows = conn.execute(
                """
                SELECT ts_code, status, error, diagnostics->>'skip_reason'
                FROM sf.sentiment_crawl_batch_item
                WHERE batch_id = %s
                ORDER BY ts_code
                """,
                (batch_id,),
            ).fetchall()
        assert batch_row == ("jiuyan", "evening", "skipped", 2, 0, 0, "low_memory")
        assert item_rows == [
            ("000001.SZ", "skipped", "low_memory", "low_memory"),
            ("000002.SZ", "skipped", "low_memory", "low_memory"),
        ]
    finally:
        _delete_batch(batch_id)
