"""Database store for the Hindsight fact layer."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from skills.SupremeFormless.core.settings import get_db_url


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "migrations"
    / "20260522_create_hindsight_schema.sql"
)


def _jsonb(value: Any) -> Jsonb:
    return Jsonb(_json_safe(value if value is not None else {}))


def _jsonb_list(value: Any) -> Jsonb:
    return Jsonb(_json_safe(value if value is not None else []))


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return value


def _clean_row(row: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, (datetime, date)):
            cleaned[key] = value.isoformat()
        else:
            cleaned[key] = value
    return cleaned


@contextmanager
def hindsight_connection(conn: psycopg.Connection | None = None) -> Iterator[psycopg.Connection]:
    if conn is not None:
        yield conn
        return
    fresh = psycopg.connect(get_db_url(), row_factory=dict_row)
    try:
        yield fresh
    finally:
        fresh.close()


class HindsightStore:
    """CRUD facade for hindsight schema tables.

    Transaction control:
    - When initialised with an external *conn*, the caller is responsible
      for calling ``conn.commit()`` / ``conn.rollback()``.
    - When *conn* is ``None`` the store keeps an internal connection
      that persists across writes.  Call ``store.commit()`` explicitly
      after a batch of writes, or use ``store.transaction()``.
    - All write methods have removed internal ``conn.commit()`` calls
      so that callers control the transaction boundary.
    """

    def __init__(self, conn: psycopg.Connection | None = None) -> None:
        self.conn = conn
        self._internal_conn: psycopg.Connection | None = None

    @contextmanager
    def _connection(self) -> Iterator[psycopg.Connection]:
        if self.conn is not None:
            yield self.conn
            return
        if self._internal_conn is None or self._internal_conn.closed:
            self._internal_conn = psycopg.connect(get_db_url(), row_factory=dict_row)
        yield self._internal_conn

    # ------------------------------------------------------------------
    # Transaction helpers
    # ------------------------------------------------------------------

    def commit(self) -> None:
        """Explicitly commit the current transaction.

        Works on both external and internal connections.
        Raises ``psycopg.OperationalError`` when no connection is open.
        """
        conn = self.conn or self._internal_conn
        if conn is not None and not conn.closed:
            conn.commit()

    def close(self) -> None:
        """Close the internal connection (no-op when using an external conn)."""
        if self._internal_conn is not None and not self._internal_conn.closed:
            self._internal_conn.close()
            self._internal_conn = None

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Context manager that commits on success, rolls back on exception.

        Only useful when the store uses its internal connection
        (i.e. no external conn was passed).  When an external conn
        is used, the caller already controls the outer transaction.
        """
        try:
            yield
            self.commit()
        except BaseException:
            conn = self.conn or self._internal_conn
            if conn is not None and not conn.closed:
                conn.rollback()
            raise

    def ensure_schema(self, migration_path: str | Path = MIGRATION_PATH) -> None:
        sql = Path(migration_path).read_text(encoding="utf-8")
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)

    def create_claim(
        self,
        *,
        claim_type: str,
        hypothesis: str,
        ts_code: str | None = None,
        theme: str | None = None,
        thesis_summary: str | None = None,
        stage: str = "S1",
        status: str = "draft",
        owner_role: str = "system",
        source_run_id: str | None = None,
        ai_involvement: dict[str, Any] | None = None,
        tags: list[Any] | None = None,
        expires_at: Any = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_claim (
                        claim_type, ts_code, theme, hypothesis, thesis_summary, stage,
                        status, owner_role, source_run_id, ai_involvement, tags, expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING hindsight_id
                    """,
                    (
                        claim_type,
                        ts_code,
                        theme,
                        hypothesis,
                        thesis_summary,
                        stage,
                        status,
                        owner_role,
                        source_run_id,
                        _jsonb(ai_involvement),
                        _jsonb_list(tags),
                        expires_at,
                    ),
                )
                hindsight_id = str(cur.fetchone()["hindsight_id"])
            return hindsight_id

    def add_evidence(
        self,
        *,
        hindsight_id: str,
        source_tier: str,
        source_type: str,
        source_ref: str,
        summary: str,
        event_time: Any = None,
        freshness_at: Any = None,
        reliability_score: float | None = 50,
        payload: dict[str, Any] | None = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_evidence (
                        hindsight_id, source_tier, source_type, source_ref, event_time,
                        freshness_at, summary, reliability_score, payload
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING evidence_id
                    """,
                    (
                        hindsight_id,
                        source_tier,
                        source_type,
                        source_ref,
                        event_time,
                        freshness_at,
                        summary,
                        reliability_score,
                        _jsonb(payload),
                    ),
                )
                evidence_id = str(cur.fetchone()["evidence_id"])
            return evidence_id

    def add_artifact(
        self,
        *,
        hindsight_id: str,
        artifact_type: str,
        artifact_ref: str,
        producer_role: str,
        tool_name: str | None = None,
        run_id: str | None = None,
        code_ref: str | None = None,
        inputs_hash: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_artifact (
                        hindsight_id, artifact_type, artifact_ref, producer_role,
                        tool_name, run_id, code_ref, inputs_hash, params
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING artifact_id
                    """,
                    (
                        hindsight_id,
                        artifact_type,
                        artifact_ref,
                        producer_role,
                        tool_name,
                        run_id,
                        code_ref,
                        inputs_hash,
                        _jsonb(params),
                    ),
                )
                artifact_id = str(cur.fetchone()["artifact_id"])
            return artifact_id

    def write_score(
        self,
        *,
        hindsight_id: str,
        score_kind: str,
        method: str,
        total_score: float,
        score_date: Any = None,
        confidence: float | None = 50,
        component_scores: dict[str, Any] | None = None,
        evidence_ids: list[Any] | None = None,
        valid_until: Any = None,
        decay_half_life_days: int | None = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_score (
                        hindsight_id, score_kind, score_date, method, total_score,
                        confidence, component_scores, evidence_ids, valid_until,
                        decay_half_life_days
                    )
                    VALUES (%s, %s, COALESCE(%s, CURRENT_DATE), %s, %s, %s, %s, %s, %s, %s)
                    RETURNING score_id
                    """,
                    (
                        hindsight_id,
                        score_kind,
                        score_date,
                        method,
                        total_score,
                        confidence,
                        _jsonb(component_scores),
                        _jsonb_list(evidence_ids),
                        valid_until,
                        decay_half_life_days,
                    ),
                )
                score_id = str(cur.fetchone()["score_id"])
            return score_id

    def write_decision(
        self,
        *,
        hindsight_id: str,
        action: str,
        legacy_decision_id: str | None = None,
        decision_status: str = "proposed",
        recommendation: str | None = None,
        planned_price: float | None = None,
        planned_shares: int | None = None,
        entry_trigger: str | None = None,
        stop_loss_price: float | None = None,
        take_profit_price: float | None = None,
        holding_period_days: int | None = None,
        position_hint: dict[str, Any] | None = None,
        risk_conditions: list[Any] | None = None,
        human_confirmed_by: str | None = None,
        created_at: Any = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_decision (
                        hindsight_id, legacy_decision_id, action, decision_status,
                        recommendation, planned_price, planned_shares, entry_trigger,
                        stop_loss_price, take_profit_price, holding_period_days,
                        position_hint, risk_conditions, human_confirmed_by, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, now()))
                    RETURNING decision_id
                    """,
                    (
                        hindsight_id,
                        legacy_decision_id,
                        action,
                        decision_status,
                        recommendation,
                        planned_price,
                        planned_shares,
                        entry_trigger,
                        stop_loss_price,
                        take_profit_price,
                        holding_period_days,
                        _jsonb(position_hint),
                        _jsonb_list(risk_conditions),
                        human_confirmed_by,
                        created_at,
                    ),
                )
                decision_id = str(cur.fetchone()["decision_id"])
            return decision_id

    def write_validation(
        self,
        *,
        hindsight_id: str,
        validation_type: str,
        validator_role: str,
        result_status: str,
        decision_id: str | None = None,
        tool_name: str | None = None,
        metrics: dict[str, Any] | None = None,
        verified_score_delta: float | None = 0,
        report_ref: str | None = None,
        notes: str | None = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_validation (
                        hindsight_id, decision_id, validation_type, validator_role,
                        tool_name, result_status, metrics, verified_score_delta,
                        report_ref, notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING validation_id
                    """,
                    (
                        hindsight_id,
                        decision_id,
                        validation_type,
                        validator_role,
                        tool_name,
                        result_status,
                        _jsonb(metrics),
                        verified_score_delta,
                        report_ref,
                        notes,
                    ),
                )
                validation_id = str(cur.fetchone()["validation_id"])
            return validation_id

    def write_task(
        self,
        *,
        hindsight_id: str,
        source_type: str,
        trigger_reason: str,
        assignee_role: str,
        source_ref: str | None = None,
        stage_from: str = "S7",
        stage_to: str = "S3",
        task_status: str = "open",
        command_hint: str | None = None,
        acceptance_check: str | None = None,
    ) -> str:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_task (
                        hindsight_id, source_type, source_ref, trigger_reason,
                        stage_from, stage_to, assignee_role, task_status,
                        command_hint, acceptance_check
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING task_id
                    """,
                    (
                        hindsight_id,
                        source_type,
                        source_ref,
                        trigger_reason,
                        stage_from,
                        stage_to,
                        assignee_role,
                        task_status,
                        command_hint,
                        acceptance_check,
                    ),
                )
                task_id = str(cur.fetchone()["task_id"])
            return task_id

    def write_trade_link(
        self,
        *,
        hindsight_id: str,
        ts_code: str,
        decision_id: str | None = None,
        trade_record_id: str | None = None,
        legacy_trade_ref: str | None = None,
        live_pool_session_id: str | None = None,
    ) -> None:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO hindsight.hindsight_trade_link (
                        hindsight_id, decision_id, trade_record_id, legacy_trade_ref,
                        live_pool_session_id, ts_code
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        hindsight_id,
                        decision_id,
                        trade_record_id,
                        legacy_trade_ref,
                        live_pool_session_id,
                        ts_code,
                    ),
                )

    # ------------------------------------------------------------------
    # Idempotency helpers
    # ------------------------------------------------------------------

    def has_active_task(
        self,
        hindsight_id: str,
        source_type: str | None = None,
    ) -> bool:
        """Return ``True`` when there is an open (non-closed) task for the
        given *hindsight_id*, optionally filtered by *source_type*.

        Used to prevent duplicate task insertion across runs.
        """
        clauses = ["hindsight_id = %s", "task_status != 'closed'", "closed_at IS NULL"]
        params: list[Any] = [hindsight_id]
        if source_type:
            clauses.append("source_type = %s")
            params.append(source_type)
        where = " AND ".join(clauses)
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT 1 FROM hindsight.hindsight_task WHERE {where} LIMIT 1",
                    params,
                )
                return cur.fetchone() is not None

    def query_claims(
        self,
        *,
        ts_code: str | None = None,
        status: str | None = None,
        claim_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if ts_code:
            clauses.append("ts_code = %s")
            params.append(str(ts_code).strip().upper())
        if status:
            clauses.append("status = %s")
            params.append(status)
        if claim_type:
            clauses.append("claim_type = %s")
            params.append(claim_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT *
                    FROM hindsight.hindsight_claim
                    {where}
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    params,
                )
                return [_clean_row(dict(row)) for row in cur.fetchall()]

    def get_latest_scores(
        self,
        *,
        ts_code: str | None = None,
        hindsight_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if ts_code:
            clauses.append("ts_code = %s")
            params.append(str(ts_code).strip().upper())
        if hindsight_id:
            clauses.append("hindsight_id = %s")
            params.append(hindsight_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT *
                    FROM hindsight.v_hindsight_latest_score
                    {where}
                    ORDER BY verified_at DESC NULLS LAST, artifact_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    params,
                )
                return [_clean_row(dict(row)) for row in cur.fetchall()]

    def load_legacy_decision_records(self, *, limit: int = 1000) -> list[dict[str, Any]]:
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT *
                    FROM hindsight.v_legacy_decision_records
                    ORDER BY trade_date DESC, decision_id DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [_clean_row(dict(row)) for row in cur.fetchall()]
