#!/usr/bin/env python3
"""Build round-3 repair data for 8B required-key stability."""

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
    make_row,
    normalize_row,
    read_jsonl,
    write_jsonl,
)


DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v3"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v4"
REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")


def key_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_specs = [
        (
            "8b_strict_v4_train_no_code_complete_keys",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Include all required keys even when the answer is short.\n\nInput:\n多家媒体讨论半导体设备国产替代进展，未出现任何股票代码，整体情绪中性。\n\nSource IDs: v4-news-1",
            {
                "category": "半导体",
                "summary": "多家媒体讨论半导体设备国产替代进展，原文未出现明确股票代码。",
                "stock_codes": [],
                "keywords": ["半导体设备", "国产替代"],
                "relevance": 3,
                "sentiment": "neutral",
            },
        ),
        (
            "8b_strict_v4_train_short_complete_keys",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Do not omit summary.\n\nInput:\n市场简讯称机器人板块活跃，但没有股票代码，也没有订单证据。\n\nSource IDs: v4-news-2",
            {
                "category": "机器人",
                "summary": "机器人板块活跃的市场简讯缺少股票代码和订单证据。",
                "stock_codes": [],
                "keywords": ["机器人板块", "市场简讯"],
                "relevance": 2,
                "sentiment": "neutral",
            },
        ),
    ]
    valid_specs = [
        (
            "8b_strict_v4_valid_no_code_complete_keys",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Required keys: category, summary, stock_codes, keywords, relevance, sentiment.\n\nInput:\n新闻称 AI 算力需求提升，但没有股票代码，情绪中性。\n\nSource IDs: v4-valid-1",
            {
                "category": "AI算力",
                "summary": "AI 算力需求提升，但原文没有股票代码，情绪为中性。",
                "stock_codes": [],
                "keywords": ["AI算力", "需求提升"],
                "relevance": 3,
                "sentiment": "neutral",
            },
        )
    ]
    return (
        [make_row(row_id=row_id, user=user, output=output, split_hint="train") for row_id, user, output in train_specs],
        [make_row(row_id=row_id, user=user, output=output, split_hint="valid") for row_id, user, output in valid_specs],
    )


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [normalize_row(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [normalize_row(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = key_repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    for row in train_rows + valid_rows:
        output = json.loads(row["messages"][-1]["content"])
        missing = [key for key in REQUIRED_KEYS if key not in output]
        if missing:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: missing keys {missing}")
        row["messages"][0]["content"] = STRICT_SYSTEM_PROMPT
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v4",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "required_keys": list(REQUIRED_KEYS),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v4 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
