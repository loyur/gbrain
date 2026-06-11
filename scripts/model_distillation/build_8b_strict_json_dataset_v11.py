#!/usr/bin/env python3
"""Build 8B v11 data with dense multi-code extraction repairs."""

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

from scripts.model_distillation.build_8b_strict_json_dataset_v3 import (  # noqa: E402
    DEFAULT_DATASET_ROOT,
    read_jsonl,
    write_jsonl,
)
from scripts.model_distillation.build_8b_strict_json_dataset_v10 import make_v10_row, normalize_for_v10  # noqa: E402


DEFAULT_SOURCE_DATASET = "20260516_8b_crawler_strict_json_v10_canary_hardening"
DEFAULT_OUTPUT_NAME = "20260516_8b_crawler_strict_json_v11_multicode_hardening"


def multicode_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs: list[tuple[str, str, dict[str, Any], str]] = [
        (
            "8b_v11_train_three_codes_middle_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Extract every explicit A-share code as pure six digits. Do not omit the middle code in a list.\n\nInput:\n600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。\n\nSource IDs: v11-three-codes-middle",
            {
                "category": "行业资讯",
                "summary": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
                "stock_codes": ["600031", "000425", "603338"],
                "keywords": ["工程机械出口", "海外需求", "多代码提取"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_v11_train_three_codes_comma",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Include all explicit A-share codes, preserving every code after normalization.\n\nInput:\n600031.SH, 000425.SZ, 603338.SH 被提到工程机械出口订单改善，海外需求回暖。\n\nSource IDs: v11-three-codes-comma",
            {
                "category": "行业资讯",
                "summary": "600031.SH、000425.SZ、603338.SH 被提到工程机械出口订单改善，海外需求回暖。",
                "stock_codes": ["600031", "000425", "603338"],
                "keywords": ["工程机械", "出口订单", "海外需求"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_v11_train_four_codes_all",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. A list of four explicit A-share codes must produce four pure six-digit stock_codes.\n\nInput:\n600309.SH、002648.SZ、000830.SZ、603260.SH 均被提到化工品价格回暖。\n\nSource IDs: v11-four-codes-all",
            {
                "category": "行业资讯",
                "summary": "600309.SH、002648.SZ、000830.SZ、603260.SH 均被提到化工品价格回暖。",
                "stock_codes": ["600309", "002648", "000830", "603260"],
                "keywords": ["化工品价格", "行业回暖", "多代码提取"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_v11_train_two_codes_not_one",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Do not collapse multiple explicit stock codes into one.\n\nInput:\n603986.SH 与 688012.SH 被报道库存去化慢，渠道价格仍有压力。\n\nSource IDs: v11-two-codes-not-one",
            {
                "category": "行业资讯",
                "summary": "603986.SH 与 688012.SH 被报道库存去化慢，渠道价格仍有压力。",
                "stock_codes": ["603986", "688012"],
                "keywords": ["库存去化", "渠道价格", "盈利压力"],
                "relevance": 4,
                "sentiment": "negative",
            },
            "train",
        ),
        (
            "8b_v11_valid_three_codes_middle_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Every explicit A-share code in a list must appear in stock_codes.\n\nInput:\n600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。\n\nSource IDs: v11-valid-three-codes-middle",
            {
                "category": "行业资讯",
                "summary": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
                "stock_codes": ["600031", "000425", "603338"],
                "keywords": ["工程机械出口", "海外需求", "多代码提取"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "valid",
        ),
    ]
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for row_id, user, output, split in specs:
        row = make_v10_row(row_id=row_id, user=user, output=output, split_hint=split)
        if split == "valid":
            valid_rows.append(row)
        else:
            train_rows.append(row)
    return train_rows, valid_rows


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [normalize_for_v10(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [normalize_for_v10(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = multicode_repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v11_multicode_hardening",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "complete multi-code extraction, especially middle-code omission",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v11 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
