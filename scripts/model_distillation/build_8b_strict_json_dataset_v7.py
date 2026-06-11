#!/usr/bin/env python3
"""Build 8B strict JSON v7 after aligning prompt and gate on A-share codes."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_8b_strict_json_dataset_v3 import (
    DEFAULT_DATASET_ROOT,
    STRICT_SYSTEM_PROMPT,
    normalize_row,
    read_jsonl,
    write_jsonl,
)
from scripts.model_distillation.build_8b_strict_json_dataset_v6 import non_a_share_repair_rows
from scripts.model_distillation.build_8b_strict_json_dataset_v5 import cap_keywords


DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v6"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v7"


def with_current_system_prompt(row: dict[str, Any]) -> dict[str, Any]:
    row = cap_keywords(row)
    row["messages"][0]["content"] = STRICT_SYSTEM_PROMPT
    metadata = dict(row.get("metadata") or {})
    metadata["system_prompt_v7"] = "a_share_only_stock_codes"
    row["metadata"] = metadata
    return row


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [with_current_system_prompt(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [with_current_system_prompt(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = non_a_share_repair_rows()
    train_rows = base_train + [with_current_system_prompt(row) for row in repair_train]
    valid_rows = base_valid + [with_current_system_prompt(row) for row in repair_valid]
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v7",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "align system/eval prompt with gate: stock_codes only .SH/.SZ/.BJ",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v7 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
