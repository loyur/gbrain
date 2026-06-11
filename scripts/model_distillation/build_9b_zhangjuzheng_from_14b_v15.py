#!/usr/bin/env python3
"""Retarget the Zhangjuzheng v15 Wiki body dataset for a 9B trial."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260521_14b_zhwiki_compile_v15_short_structure_repair"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v1_from_14b_v15"
TARGET = "9b-zhangjuzheng"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def row_chars(row: dict[str, Any]) -> int:
    return sum(len(str(message.get("content") or "")) for message in row.get("messages", []))


def retarget(row: dict[str, Any], *, output_name: str, source_name: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    metadata = copied.setdefault("metadata", {})
    metadata["target"] = TARGET
    metadata["trial_base"] = "Qwen/Qwen3.5-9B"
    metadata["source_target"] = metadata.get("source_target") or row.get("target") or "14b"
    metadata["source_dataset"] = source_name
    copied["target"] = TARGET
    copied["dataset_name"] = output_name
    copied["compile_scope"] = output_name
    copied["provenance"] = {
        **copied.get("provenance", {}),
        "builder": "build_9b_zhangjuzheng_from_14b_v15.py",
        "source_dataset": source_name,
        "retarget_note": "same Zhangjuzheng v15 messages, retargeted for a Qwen3.5 9B main-model trial",
    }
    return copied


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--source-name", default=DEFAULT_SOURCE_NAME)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--max-total-chars", type=int, help="Keep only rows whose message content is within this character budget.")
    args = parser.parse_args()

    source_dir = args.dataset_root / args.source_name
    output_dir = args.dataset_root / args.output_name
    source_train = read_jsonl(source_dir / "train.jsonl")
    source_valid = read_jsonl(source_dir / "valid.jsonl")
    if args.max_total_chars is not None:
        source_train = [row for row in source_train if row_chars(row) <= args.max_total_chars]
        source_valid = [row for row in source_valid if row_chars(row) <= args.max_total_chars]
    train_rows = [retarget(row, output_name=args.output_name, source_name=args.source_name) for row in source_train]
    valid_rows = [retarget(row, output_name=args.output_name, source_name=args.source_name) for row in source_valid]
    write_jsonl(output_dir / "train.jsonl", train_rows)
    write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset": args.output_name,
        "source_dataset": args.source_name,
        "target": TARGET,
        "trial_base": "Qwen/Qwen3.5-9B",
        "max_total_chars": args.max_total_chars,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_path": str(output_dir / "train.jsonl"),
        "validation_path": str(output_dir / "valid.jsonl"),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
