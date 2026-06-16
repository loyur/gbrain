#!/usr/bin/env python3
"""Migrate legacy feedback JSONL records into the hindsight fact layer."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.feedback import DEFAULT_LOG_PATH, DecisionRecord
from skills.SupremeFormless.core.hindsight import HindsightStore, hindsight_connection

LEGACY_SOURCE = "jsonl:feedback_decisions"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="迁移旧 feedback_decisions.jsonl 到 hindsight schema")
    parser.add_argument("--jsonl", type=Path, default=DEFAULT_LOG_PATH, help="旧 JSONL 路径")
    parser.add_argument("--since-date", help="只迁移该日期及之后的记录（YYYY-MM-DD）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只输出对账报告，不写库")
    mode.add_argument("--apply", action="store_true", help="执行落库")
    return parser.parse_args()


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def _record_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_jsonl(path: Path, since_date: date | None) -> tuple[list[dict[str, Any]], int]:
    if not path.exists():
        return [], 0
    total = 0
    rows: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        total += 1
        payload = json.loads(line)
        record = DecisionRecord.from_dict(payload)
        if since_date and datetime.fromisoformat(record.trade_date).date() < since_date:
            continue
        payload["_normalized"] = record.to_dict()
        rows.append(payload)
    return rows, total


def _existing_migration(cur: Any, legacy_id: str) -> dict[str, Any] | None:
    cur.execute(
        """
        SELECT hindsight_id, decision_id
        FROM hindsight.hindsight_migration_map
        WHERE legacy_source = %s AND legacy_id = %s
        """,
        (LEGACY_SOURCE, legacy_id),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def _insert_migration(cur: Any, legacy_id: str, hindsight_id: str, decision_id: str, payload_hash: str) -> None:
    cur.execute(
        """
        INSERT INTO hindsight.hindsight_migration_map (
            legacy_source, legacy_id, hindsight_id, decision_id, payload_hash
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (legacy_source, legacy_id) DO NOTHING
        """,
        (LEGACY_SOURCE, legacy_id, hindsight_id, decision_id, payload_hash),
    )


def _result_status(record: DecisionRecord) -> str:
    if record.pnl_pct is None:
        return "watch"
    return "pass" if float(record.pnl_pct) >= 0 else "fail"


def _migrate_record(store: HindsightStore, cur: Any, payload: dict[str, Any]) -> dict[str, Any]:
    normalized = DecisionRecord.from_dict(payload["_normalized"])
    legacy_id = normalized.decision_id
    existing = _existing_migration(cur, legacy_id)
    if existing:
        return {"legacy_id": legacy_id, "status": "skipped_existing", **existing}

    metadata = dict(normalized.metadata or {})
    hindsight_id = metadata.get("hindsight_id")
    if not hindsight_id:
        hindsight_id = store.create_claim(
            claim_type="legacy_decision",
            ts_code=normalized.ts_code,
            hypothesis=normalized.reason or f"Legacy {normalized.action} decision for {normalized.ts_code}",
            thesis_summary=normalized.reason,
            stage="S7",
            status="active",
            owner_role="system",
            source_run_id=LEGACY_SOURCE,
            tags=["legacy", normalized.strategy_type],
        )

    position_hint = {
        **metadata,
        "trade_date": normalized.trade_date,
        "strategy_type": normalized.strategy_type,
        "expected_pnl": normalized.expected_pnl,
        "expected_pnl_pct": normalized.expected_pnl_pct,
        "expected_holding_days": normalized.expected_holding_days,
        "legacy_payload": {key: value for key, value in payload.items() if key != "_normalized"},
    }
    decision_id = store.write_decision(
        hindsight_id=str(hindsight_id),
        legacy_decision_id=legacy_id,
        action=normalized.action,
        recommendation=normalized.reason,
        planned_price=normalized.planned_price,
        planned_shares=normalized.planned_shares,
        entry_trigger=normalized.expected_trigger,
        holding_period_days=normalized.expected_holding_days,
        position_hint=position_hint,
        created_at=f"{normalized.trade_date}T00:00:00+08:00",
    )

    metrics = {
        "decision_id": legacy_id,
        "ts_code": normalized.ts_code,
        "actual_price": normalized.actual_price,
        "actual_shares": normalized.actual_shares,
        "actual_trigger": normalized.actual_trigger,
        "pnl": normalized.pnl,
        "pnl_pct": normalized.pnl_pct,
        "holding_days": normalized.holding_days,
    }
    store.write_validation(
        hindsight_id=str(hindsight_id),
        decision_id=decision_id,
        validation_type="legacy_outcome",
        validator_role="system",
        tool_name="scripts.hindsight_migrate_legacy",
        result_status=_result_status(normalized),
        metrics=metrics,
    )
    _insert_migration(cur, legacy_id, str(hindsight_id), decision_id, _record_hash(payload))
    return {
        "legacy_id": legacy_id,
        "status": "migrated",
        "hindsight_id": str(hindsight_id),
        "decision_id": decision_id,
    }


def _migration_counts(cur: Any) -> dict[str, int]:
    cur.execute(
        """
        SELECT legacy_source, count(*) AS count
        FROM hindsight.hindsight_migration_map
        GROUP BY legacy_source
        """
    )
    return {str(row["legacy_source"]): int(row["count"]) for row in cur.fetchall()}


def main() -> int:
    args = parse_args()
    since_date = _parse_date(args.since_date)
    rows, total = _load_jsonl(args.jsonl, since_date)
    mode = "apply" if args.apply else "dry_run"

    report: dict[str, Any] = {
        "mode": mode,
        "jsonl_path": str(args.jsonl),
        "legacy_total": total,
        "selected_records": len(rows),
        "since_date": args.since_date,
    }
    if not args.apply:
        report["would_create_claims"] = len(rows)
        report["would_create_decisions"] = len(rows)
        report["would_create_validations"] = len(rows)
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0

    with hindsight_connection() as conn:
        store = HindsightStore(conn)
        store.ensure_schema()
        with conn.cursor() as cur:
            results = [_migrate_record(store, cur, payload) for payload in rows]
            conn.commit()
            report["results"] = results
            report["migrated"] = sum(1 for item in results if item["status"] == "migrated")
            report["skipped_existing"] = sum(1 for item in results if item["status"] == "skipped_existing")
            report["migration_map_counts"] = _migration_counts(cur)

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
