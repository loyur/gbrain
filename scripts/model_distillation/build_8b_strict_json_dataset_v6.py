#!/usr/bin/env python3
"""Build 8B strict JSON v6 data for non-A-share code exclusion."""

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
    make_row,
    normalize_row,
    read_jsonl,
    write_jsonl,
)
from scripts.model_distillation.build_8b_strict_json_dataset_v5 import cap_keywords


DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v5"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v6"


def non_a_share_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = [
        (
            "8b_strict_v6_train_hk_code_exclusion",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. stock_codes only accepts explicit A-share codes ending in .SH, .SZ, or .BJ. Exclude HK/US/other market codes.\n\nInput:\n报道提到腾讯控股 00700.HK 和港股互联网板块，未出现 A 股标准股票代码。\n\nSource IDs: heldout-repair-hk-1",
            {
                "category": "港股互联网",
                "summary": "报道提到腾讯控股 00700.HK 和港股互联网板块，但未出现 A 股标准股票代码。",
                "stock_codes": [],
                "keywords": ["腾讯控股", "港股互联网", "00700.HK"],
                "relevance": 3,
                "sentiment": "neutral",
            },
            "train",
        ),
        (
            "8b_strict_v6_train_us_code_exclusion",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. stock_codes only accepts explicit A-share codes ending in .SH, .SZ, or .BJ. Exclude HK/US/other market codes.\n\nInput:\n文章提到 NVDA.US 和美股 AI 芯片板块，未出现 A 股标准股票代码。\n\nSource IDs: heldout-repair-us-1",
            {
                "category": "海外科技",
                "summary": "文章提到 NVDA.US 和美股 AI 芯片板块，但未出现 A 股标准股票代码。",
                "stock_codes": [],
                "keywords": ["NVDA.US", "美股", "AI芯片"],
                "relevance": 2,
                "sentiment": "neutral",
            },
            "train",
        ),
        (
            "8b_strict_v6_valid_hk_and_a_share",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Keep A-share codes, exclude HK/US codes.\n\nInput:\n新闻同时提到 00700.HK 和 300750.SZ，A 股新能源公司订单改善。\n\nSource IDs: heldout-repair-valid-hk-a",
            {
                "category": "新能源",
                "summary": "新闻同时提到港股代码和 300750.SZ，其中 A 股新能源公司订单改善。",
                "stock_codes": ["300750.SZ"],
                "keywords": ["300750.SZ", "新能源", "订单改善"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "valid",
        ),
    ]
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for row_id, user, output, split in specs:
        row = make_row(row_id=row_id, user=user, output=output, split_hint=split)
        if split == "train":
            train_rows.append(row)
        else:
            valid_rows.append(row)
    return train_rows, valid_rows


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [cap_keywords(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [cap_keywords(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = non_a_share_repair_rows()
    train_rows = base_train + [cap_keywords(row) for row in repair_train]
    valid_rows = base_valid + [cap_keywords(row) for row in repair_valid]
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v6",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "exclude HK/US/non-A-share stock codes from stock_codes",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v6 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
