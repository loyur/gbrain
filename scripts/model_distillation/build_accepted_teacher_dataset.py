#!/usr/bin/env python3
"""Build a training-ready accepted teacher JSONL from raw and teacher outputs."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


DEFAULT_TEACHER_MODELS = ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"]


def read_jsonl(path: Path) -> Iterable[tuple[int, dict[str, Any]]]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield line_no, row


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def build_accepted_rows(
    raw_path: Path,
    teacher_path: Path,
    *,
    teacher_models: list[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    teacher_models = teacher_models or DEFAULT_TEACHER_MODELS
    raw_rows = [row for _, row in read_jsonl(raw_path)]
    raw_by_id = {str(row.get("id") or ""): row for row in raw_rows if row.get("id")}
    raw_ids = [str(row.get("id")) for row in raw_rows if row.get("id")]
    raw_id_set = set(raw_ids)
    allowed_teachers = set(teacher_models)

    accepted_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    ok_seen_counts: dict[tuple[str, str], int] = {}
    status_counts: dict[str, int] = {}
    extra_rows = 0
    empty_ok_rows = 0

    for line_no, row in read_jsonl(teacher_path):
        task_id = row.get("id")
        teacher = row.get("teacher") or row.get("model") or row.get("teacher_model")
        status = str(row.get("status") or "")
        status_counts[status] = status_counts.get(status, 0) + 1

        if not isinstance(task_id, str) or task_id not in raw_id_set:
            extra_rows += 1
            continue
        if not isinstance(teacher, str) or teacher not in allowed_teachers:
            extra_rows += 1
            continue
        if status != "ok":
            continue
        output = str(row.get("output") or "").strip()
        if not output:
            empty_ok_rows += 1
            continue

        key = (task_id, teacher)
        ok_seen_counts[key] = ok_seen_counts.get(key, 0) + 1
        raw_row = raw_by_id[task_id]
        accepted_by_pair[key] = {
            "id": task_id,
            "task": raw_row.get("task") or row.get("task"),
            "instruction": raw_row.get("instruction") or row.get("instruction"),
            "input": raw_row.get("input") or row.get("input"),
            "source_ids": raw_row.get("source_ids") or row.get("source_ids") or [],
            "teacher": teacher,
            "teacher_output": output,
            "status": "accepted",
            "accepted_from_line": line_no,
            "accepted_at": datetime.now(timezone.utc).isoformat(),
        }

    accepted_rows: list[dict[str, Any]] = []
    missing_pairs: list[dict[str, str]] = []
    for task_id in raw_ids:
        for teacher in teacher_models:
            row = accepted_by_pair.get((task_id, teacher))
            if row:
                accepted_rows.append(row)
            else:
                missing_pairs.append(
                    {
                        "id": task_id,
                        "task": str(raw_by_id.get(task_id, {}).get("task") or ""),
                        "teacher": teacher,
                    }
                )

    duplicate_ok_pairs = sum(1 for count in ok_seen_counts.values() if count > 1)
    summary = {
        "raw_tasks": len(raw_ids),
        "raw_unique": len(raw_id_set),
        "teacher_rows": sum(status_counts.values()),
        "accepted_rows": len(accepted_rows),
        "expected_pairs": len(raw_ids) * len(teacher_models),
        "missing_pairs": len(missing_pairs),
        "missing_sample": missing_pairs[:20],
        "duplicate_ok_pairs": duplicate_ok_pairs,
        "extra_or_unplanned_rows": extra_rows,
        "empty_ok_rows": empty_ok_rows,
        "status_counts": status_counts,
        "teacher_models": teacher_models,
    }
    return accepted_rows, summary


def parse_models(raw: str) -> list[str]:
    models = [item.strip() for item in raw.split(",") if item.strip()]
    return models or DEFAULT_TEACHER_MODELS


def main() -> int:
    parser = argparse.ArgumentParser(description="Build accepted model-distillation teacher JSONL")
    parser.add_argument("--date", required=True)
    parser.add_argument(
        "--distill-root",
        default=os.environ.get("DISTILL_ROOT") or "/Users/loyuruan/.hermes/models_tuning/distill",
    )
    parser.add_argument(
        "--teacher-models",
        default=",".join(DEFAULT_TEACHER_MODELS),
        help="Comma-separated teacher models to accept, in output order.",
    )
    parser.add_argument("--require-complete", action="store_true", help="Exit non-zero if any expected pair is missing.")
    args = parser.parse_args()

    distill_root = Path(args.distill_root).expanduser()
    raw_path = distill_root / "raw" / f"{args.date}.jsonl"
    teacher_path = distill_root / "teacher" / f"{args.date}.jsonl"
    accepted_path = distill_root / "accepted" / f"{args.date}.jsonl"
    summary_path = distill_root / "accepted" / f"{args.date}.summary.json"

    rows, summary = build_accepted_rows(raw_path, teacher_path, teacher_models=parse_models(args.teacher_models))
    written = write_jsonl(accepted_path, rows)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({**summary, "accepted_path": str(accepted_path), "written": written}, ensure_ascii=False, indent=2))

    if args.require_complete and summary["missing_pairs"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
