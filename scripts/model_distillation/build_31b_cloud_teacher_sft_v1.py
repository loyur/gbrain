#!/usr/bin/env python3
"""Build a compact 31B SFT dataset from cloud teacher outputs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_31b_completion_compact_dataset_v7 import compact_prompt


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_TEACHER_FILE = DEFAULT_WORKDIR / "datasets" / "teacher" / "20260515_31b_ds_teacher_preference_v1.jsonl"
DEFAULT_DATASET_ROOT = DEFAULT_WORKDIR / "datasets" / "sft"
DEFAULT_OUTPUT_NAME = "20260515_31b_cloud_teacher_hard_gate_sft_v1"

BAD_COMPLETION_MARKERS = (
    "<code>",
    "</code>",
    "claw switch",
    "hermes switch",
    "train_config.yaml",
    "config.yaml",
    "**Q",
    "Q1",
    "问答对",
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    materialized = list(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in materialized),
        encoding="utf-8",
    )
    return len(materialized)


def is_good_teacher_row(row: dict[str, Any], max_output_chars: int) -> tuple[bool, str]:
    if row.get("status") != "ok":
        return False, "status_not_ok"
    output = str(row.get("output") or "").strip()
    if not output:
        return False, "empty_output"
    if len(output) > max_output_chars:
        return False, "output_too_long"
    lowered = output.lower()
    for marker in BAD_COMPLETION_MARKERS:
        if marker.lower() in lowered:
            return False, f"bad_marker:{marker}"
    prompt = str(row.get("prompt") or "").strip()
    if not prompt:
        return False, "empty_prompt"
    return True, "ok"


def build_rows(teacher_rows: Iterable[dict[str, Any]], max_output_chars: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    rejects: dict[str, int] = {}
    seen: set[tuple[str, str, str]] = set()
    for source in teacher_rows:
        good, reason = is_good_teacher_row(source, max_output_chars)
        if not good:
            rejects[reason] = rejects.get(reason, 0) + 1
            continue
        prompt = str(source["prompt"]).strip()
        completion = str(source["output"]).strip()
        teacher = str(source.get("teacher") or "unknown")
        key = (prompt, completion, teacher)
        if key in seen:
            rejects["duplicate"] = rejects.get("duplicate", 0) + 1
            continue
        seen.add(key)
        rows.append(
            {
                "prompt": compact_prompt(prompt),
                "completion": completion,
                "metadata": {
                    "id": f"31b_cloud_teacher_sft_v1_{len(rows):04d}",
                    "target": "31b",
                    "task": "main_session_qa",
                    "teacher": teacher,
                    "preference_group": source.get("preference_group", "unknown"),
                    "source": "cloud_teacher_preference_repair",
                },
            }
        )
    return rows, rejects


def build_dataset(
    teacher_file: Path,
    dataset_root: Path,
    output_name: str,
    validation_stride: int,
    max_output_chars: int,
) -> dict[str, Any]:
    if validation_stride < 2:
        raise ValueError("validation_stride must be >= 2")
    teacher_rows = read_jsonl(teacher_file)
    sft_rows, rejects = build_rows(teacher_rows, max_output_chars)
    train_rows = [row for index, row in enumerate(sft_rows) if index % validation_stride != 0]
    valid_rows = [row for index, row in enumerate(sft_rows) if index % validation_stride == 0]
    output_dir = dataset_root / output_name
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    group_counts: dict[str, int] = {}
    teacher_counts: dict[str, int] = {}
    for row in sft_rows:
        group = row["metadata"]["preference_group"]
        teacher = row["metadata"]["teacher"]
        group_counts[group] = group_counts.get(group, 0) + 1
        teacher_counts[teacher] = teacher_counts.get(teacher, 0) + 1
    summary = {
        "dataset_format": "completions",
        "target": "31b",
        "teacher_file": str(teacher_file),
        "output_name": output_name,
        "output_dir": str(output_dir),
        "source_rows": len(teacher_rows),
        "accepted_rows": len(sft_rows),
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "validation_stride": validation_stride,
        "max_output_chars": max_output_chars,
        "reject_counts": rejects,
        "group_counts": group_counts,
        "teacher_counts": teacher_counts,
        "training_mode": "compact prompt-completion with --mask-prompt",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B SFT data from cloud teacher preference outputs")
    parser.add_argument("--teacher-file", type=Path, default=DEFAULT_TEACHER_FILE)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--validation-stride", type=int, default=8)
    parser.add_argument("--max-output-chars", type=int, default=500)
    args = parser.parse_args()
    summary = build_dataset(
        args.teacher_file,
        args.dataset_root,
        args.output_name,
        args.validation_stride,
        args.max_output_chars,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
