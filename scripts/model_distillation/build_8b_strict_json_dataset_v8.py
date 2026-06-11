#!/usr/bin/env python3
"""Build 8B strict JSON v8 data for keyword-runaway repair."""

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
from scripts.model_distillation.build_8b_strict_json_dataset_v5 import cap_keywords


DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v7"
DEFAULT_OUTPUT_NAME = "20260516_8b_crawler_strict_json_v8"
KEYWORD_CAP = 6
V8_SYSTEM_PROMPT = (
    STRICT_SYSTEM_PROMPT
    + " keywords must be concise, deduplicated, and contain at most 6 items."
)


def cap_keywords_v8(row: dict[str, Any]) -> dict[str, Any]:
    row = cap_keywords(row)
    output = json.loads(row["messages"][-1]["content"])
    output["keywords"] = output.get("keywords", [])[:KEYWORD_CAP]
    row["messages"][-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    row["messages"][0]["content"] = V8_SYSTEM_PROMPT
    metadata = dict(row.get("metadata") or {})
    metadata["keyword_cap_v8"] = KEYWORD_CAP
    metadata["system_prompt_v8"] = "keyword_cap_and_dedup"
    row["metadata"] = metadata
    return row


def keyword_runaway_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = [
        (
            "8b_strict_v8_train_two_codes_negative_short_keywords",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. Keep keywords concise, deduplicated, at most 6 items. Do not repeat any keyword.\n\nInput:\n000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。\n\nSource IDs: heldout-two-codes-negative-repair",
            {
                "category": "通信设备",
                "summary": "000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。",
                "stock_codes": ["000063.SZ", "600050.SH"],
                "keywords": ["运营商集采", "通信设备", "利润率承压"],
                "relevance": 4,
                "sentiment": "negative",
            },
            "train",
        ),
        (
            "8b_strict_v8_train_keyword_repeat_guard",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. keywords must not repeat. If one keyword is enough, use one keyword.\n\nInput:\n通信设备、通信设备、通信设备被反复提到，但正文只说行业利润率承压，没有股票代码。\n\nSource IDs: keyword-repeat-guard",
            {
                "category": "通信设备",
                "summary": "通信设备行业被反复提到，正文关注利润率承压，但未出现股票代码。",
                "stock_codes": [],
                "keywords": ["通信设备", "利润率承压"],
                "relevance": 3,
                "sentiment": "negative",
            },
            "train",
        ),
        (
            "8b_strict_v8_valid_two_codes_negative_short_keywords",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. Keep keywords concise, deduplicated, at most 6 items.\n\nInput:\n603986.SH 与 688012.SH 被报道库存去化慢，渠道价格仍有压力。\n\nSource IDs: two-codes-negative-valid",
            {
                "category": "半导体",
                "summary": "603986.SH 与 688012.SH 被报道库存去化慢，渠道价格仍有压力。",
                "stock_codes": ["603986.SH", "688012.SH"],
                "keywords": ["库存去化", "渠道价格", "半导体"],
                "relevance": 4,
                "sentiment": "negative",
            },
            "valid",
        ),
    ]
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for row_id, user, output, split in specs:
        row = cap_keywords_v8(make_row(row_id=row_id, user=user, output=output, split_hint=split))
        if split == "train":
            train_rows.append(row)
        else:
            valid_rows.append(row)
    return train_rows, valid_rows


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [cap_keywords_v8(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [cap_keywords_v8(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = keyword_runaway_repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    for row in train_rows + valid_rows:
        output = json.loads(row["messages"][-1]["content"])
        keywords = output.get("keywords")
        if not isinstance(keywords, list):
            raise ValueError(f"{row.get('metadata', {}).get('id')}: keywords must be list")
        if len(keywords) > KEYWORD_CAP:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: too many keywords")
        if len(keywords) != len(set(keywords)):
            raise ValueError(f"{row.get('metadata', {}).get('id')}: duplicate keywords")
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v8",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "keyword runaway after v7 expanded50 failure",
        "keyword_cap": KEYWORD_CAP,
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v8 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
