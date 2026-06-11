#!/usr/bin/env python3
"""Record dispatch decisions into state/agent_metrics.db."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = WORKSPACE_ROOT / "state" / "agent_metrics.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    timestamp TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    from_agent TEXT NOT NULL DEFAULT 'main',
    to_agent TEXT NOT NULL,
    task_type TEXT,
    routing_keywords TEXT,
    rationale TEXT,
    verdict TEXT,
    completed_at TEXT,
    duration_seconds REAL
);
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Insert or complete a dispatch decision trace.")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="SQLite DB path. Default: state/agent_metrics.db")
    parser.add_argument("--task-id", required=True, help="Task identifier")
    parser.add_argument("--from-agent", default="main", help="Dispatching agent. Default: main")
    parser.add_argument("--to-agent", help="Target agent")
    parser.add_argument("--task-type", help="Task type label")
    parser.add_argument("--keywords", default="", help="Comma-separated routing keywords")
    parser.add_argument("--rationale", help="Routing rationale")
    parser.add_argument("--complete", action="store_true", help="Update an existing trace as completed")
    parser.add_argument("--verdict", help="Completion verdict for --complete")
    parser.add_argument("--duration-seconds", type=float, help="Task duration for --complete")
    return parser.parse_args()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute(SCHEMA)
    con.commit()
    return con


def keyword_json(raw: str) -> str:
    keywords = [part.strip() for part in raw.split(",") if part.strip()]
    return json.dumps(keywords, ensure_ascii=False)


def insert_trace(con: sqlite3.Connection, args: argparse.Namespace) -> int:
    if not args.to_agent:
        raise SystemExit("--to-agent is required unless --complete is used")
    cur = con.execute(
        """
        INSERT INTO decision_traces
            (task_id, from_agent, to_agent, task_type, routing_keywords, rationale)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (args.task_id, args.from_agent, args.to_agent, args.task_type, keyword_json(args.keywords), args.rationale),
    )
    con.commit()
    return int(cur.lastrowid)


def complete_trace(con: sqlite3.Connection, args: argparse.Namespace) -> int:
    completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = con.execute(
        """
        UPDATE decision_traces
           SET verdict = COALESCE(?, verdict),
               completed_at = ?,
               duration_seconds = COALESCE(?, duration_seconds)
         WHERE task_id = ?
           AND id = (SELECT id FROM decision_traces WHERE task_id = ? ORDER BY id DESC LIMIT 1)
        """,
        (args.verdict, completed_at, args.duration_seconds, args.task_id, args.task_id),
    )
    con.commit()
    return int(cur.rowcount)


def main() -> int:
    args = parse_args()
    with connect(args.db) as con:
        if args.complete:
            count = complete_trace(con, args)
            if count:
                print(f"[OK] completed task_id={args.task_id}")
                return 0
            print(f"[WARN] no decision_traces row found for task_id={args.task_id}")
            return 1
        row_id = insert_trace(con, args)
        print(f"[OK] inserted decision_traces id={row_id} task_id={args.task_id}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
