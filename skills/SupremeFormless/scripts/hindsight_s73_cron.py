#!/usr/bin/env python3
"""S7 -> S3 hindsight task dispatcher.

Only ``backtest`` and ``recalibrate`` tasks are executed automatically.
``research`` tasks are converted into a validation record and closed so the
daily report can include them without repeated direct pushes.
"""

from __future__ import annotations

import argparse
import logging
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.analysis.hindsight.gap_analyzer import analyze_gap, summarize_gaps
from skills.SupremeFormless.analysis.hindsight.outcome_tracker import track_outcomes
from skills.SupremeFormless.core.feedback import load_decisions
from skills.SupremeFormless.core.hindsight import HindsightStore
from skills.SupremeFormless.core.settings import get_db_url

logger = logging.getLogger("hindsight_s73_cron")

PROJECT_ROOT = WORKSPACE_ROOT / "skills" / "SupremeFormless"
PYTHON = PROJECT_ROOT / "venv" / "bin" / "python"
DEFAULT_BACKTEST_SCRIPT = PROJECT_ROOT / "scripts" / "backtest_buy_strategy.py"
SINGLE_STOCK_BACKTEST = PROJECT_ROOT / "backtest" / "single_stock_backtest.py"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _has_column(conn: psycopg.Connection, table: str, column: str) -> bool:
    schema, table_name = table.split(".", 1)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = %s AND table_name = %s AND column_name = %s
            LIMIT 1
            """,
            (schema, table_name, column),
        )
        return cur.fetchone() is not None


def _fetch_pending_tasks(conn: psycopg.Connection, limit: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.*, c.ts_code, c.hypothesis
            FROM hindsight.hindsight_task t
            JOIN hindsight.hindsight_claim c ON c.hindsight_id = t.hindsight_id
            WHERE t.task_status IN ('open', 'pending_review')
            ORDER BY t.created_at ASC
            LIMIT %s
            """,
            (limit,),
        )
        return [dict(row) for row in cur.fetchall()]


def _fetch_pending_claims(conn: psycopg.Connection, limit: int = 20) -> list[dict[str, Any]]:
    """直接从 claim 表获取待处理的评分建议（绕过空 task 表）"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.ts_code, c.hypothesis, c.created_at
            FROM hindsight.hindsight_claim c
            WHERE c.stage = 'S7'
              AND c.status = 'draft'
            ORDER BY c.created_at ASC
            LIMIT %s
            """,
            (limit,),
        )
        cols = [desc[0] for desc in cur.description] if cur.description else []
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def _task_type(task: dict[str, Any]) -> str:
    return str(task.get("type") or task.get("source_type") or "").strip().lower()


def _update_task(
    conn: psycopg.Connection,
    task_id: str,
    status: str,
    summary: str | None = None,
    *,
    close: bool = False,
) -> None:
    set_parts = ["task_status = %s"]
    params: list[Any] = [status]
    if close:
        set_parts.append("closed_at = now()")
    if summary is not None and _has_column(conn, "hindsight.hindsight_task", "result_summary"):
        set_parts.append("result_summary = %s")
        params.append(summary)
    params.append(task_id)
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE hindsight.hindsight_task SET {', '.join(set_parts)} WHERE task_id = %s",
            params,
        )


def _write_task_validation(
    conn: psycopg.Connection,
    task: dict[str, Any],
    *,
    validation_type: str,
    result_status: str,
    metrics: dict[str, Any],
    notes: str | None = None,
) -> str:
    store = HindsightStore(conn=conn)
    return store.write_validation(
        hindsight_id=str(task["hindsight_id"]),
        validation_type=validation_type,
        validator_role="system",
        tool_name="scripts.hindsight_s73_cron",
        result_status=result_status,
        metrics={
            "task_id": str(task["task_id"]),
            "task_type": _task_type(task),
            "executed_at": _utc_now(),
            **metrics,
        },
        notes=notes,
    )


def _command_for_backtest(task: dict[str, Any]) -> list[str]:
    command_hint = str(task.get("command_hint") or "").strip()
    if command_hint:
        return shlex.split(command_hint)

    ts_code = str(task.get("ts_code") or "").strip().upper()
    if SINGLE_STOCK_BACKTEST.exists() and ts_code:
        return [str(PYTHON), str(SINGLE_STOCK_BACKTEST), "--stock-code", ts_code]
    return [str(PYTHON), str(DEFAULT_BACKTEST_SCRIPT)]


def _run_backtest(task: dict[str, Any]) -> dict[str, Any]:
    command = _command_for_backtest(task)
    completed = subprocess.run(
        command,
        cwd=str(WORKSPACE_ROOT),
        text=True,
        capture_output=True,
        timeout=1800,
        check=False,
    )
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout_tail": completed.stdout[-4000:],
        "stderr_tail": completed.stderr[-4000:],
        "single_stock_entry_exists": SINGLE_STOCK_BACKTEST.exists(),
    }


def _run_recalibrate(task: dict[str, Any]) -> dict[str, Any]:
    hindsight_id = str(task["hindsight_id"])
    records = [
        record
        for record in load_decisions()
        if str(record.metadata.get("hindsight_id") or "") == hindsight_id
    ]
    if not records:
        return {"status": "skipped", "reason": "no_decision_records", "gap_count": 0}

    outcomes = track_outcomes(records)
    outcome_map = {str(item.get("decision_id")): item for item in outcomes}
    gaps = [
        analyze_gap(record, outcome_map[str(record.decision_id)])
        for record in records
        if str(record.decision_id) in outcome_map
    ]
    return {
        "status": "ok",
        "record_count": len(records),
        "outcome_count": len(outcomes),
        "gap_count": len(gaps),
        "summary": summarize_gaps(gaps),
    }


def _handle_task(conn: psycopg.Connection, task: dict[str, Any]) -> dict[str, Any]:
    task_id = str(task["task_id"])
    task_type = _task_type(task)
    _update_task(conn, task_id, "in_progress")
    conn.commit()

    try:
        if task_type == "backtest":
            metrics = _run_backtest(task)
            if int(metrics["returncode"]) == 0:
                _write_task_validation(
                    conn,
                    task,
                    validation_type="backtest",
                    result_status="pass",
                    metrics=metrics,
                    notes="S7->S3 automatic backtest finished",
                )
                _update_task(conn, task_id, "closed", "backtest completed", close=True)
                return {"task_id": task_id, "type": task_type, "status": "closed"}
            raise RuntimeError(f"backtest failed rc={metrics['returncode']}: {metrics['stderr_tail'][-800:]}")

        if task_type == "recalibrate":
            metrics = _run_recalibrate(task)
            result_status = "watch" if metrics.get("status") == "skipped" else "pass"
            _write_task_validation(
                conn,
                task,
                validation_type="recalibrate",
                result_status=result_status,
                metrics=metrics,
                notes="S7->S3 recalibration finished",
            )
            _update_task(conn, task_id, "closed", "recalibrate completed", close=True)
            return {"task_id": task_id, "type": task_type, "status": "closed", **metrics}

        if task_type == "research":
            _write_task_validation(
                conn,
                task,
                validation_type="research_pending",
                result_status="watch",
                metrics={
                    "source_ref": task.get("source_ref"),
                    "trigger_reason": task.get("trigger_reason"),
                    "hypothesis": task.get("hypothesis"),
                    "note": "research task queued for hindsight daily report; no automatic execution",
                },
                notes="Research task is not auto-executed by S7->S3 cron.",
            )
            _update_task(conn, task_id, "closed", "research queued for daily report", close=True)
            return {"task_id": task_id, "type": task_type, "status": "closed"}

        _write_task_validation(
            conn,
            task,
            validation_type="s73_dispatch",
            result_status="fail",
            metrics={
                "reason": "unsupported_task_type",
                "error": f"Unsupported S7->S3 task type: {task_type}",
            },
            notes=f"Unsupported S7->S3 task type: {task_type}",
        )
        _update_task(conn, task_id, "failed", f"unsupported task type: {task_type}")
        return {"task_id": task_id, "type": task_type, "status": "failed"}
    except Exception as exc:
        conn.rollback()
        _update_task(conn, task_id, "failed", str(exc), close=False)
        _write_task_validation(
            conn,
            task,
            validation_type="s73_dispatch",
            result_status="fail",
            metrics={"error": str(exc)},
            notes=str(exc),
        )
        conn.commit()
        return {"task_id": task_id, "type": task_type, "status": "failed", "error": str(exc)}


def run(limit: int = 20) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        tasks = _fetch_pending_tasks(conn, limit)
        if not tasks:
            tasks = _fetch_pending_claims(conn, limit)
        for task in tasks:
            result = _handle_task(conn, task)
            conn.commit()
            results.append(result)
    return {
        "status": "ok",
        "task_count": len(results),
        "closed": sum(1 for item in results if item.get("status") == "closed"),
        "failed": sum(1 for item in results if item.get("status") == "failed"),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Dispatch hindsight S7->S3 tasks.")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run(limit=args.limit)
    print(result)
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
