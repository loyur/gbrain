#!/usr/bin/env python3
"""Build 8B strict JSON v5 data for keyword-runaway repair."""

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


DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v4"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v5"
REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")
KEYWORD_CAP = 8


def cap_keywords(row: dict[str, Any]) -> dict[str, Any]:
    output = json.loads(row["messages"][-1]["content"])
    deduped: list[str] = []
    for keyword in output.get("keywords", []):
        if keyword not in deduped:
            deduped.append(keyword)
    output["keywords"] = deduped[:KEYWORD_CAP]
    row["messages"][-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    metadata = dict(row.get("metadata") or {})
    metadata["keyword_cap_v5"] = KEYWORD_CAP
    row["metadata"] = metadata
    return row


def keyword_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = [
        (
            "8b_strict_v5_train_policy_no_code_short_keywords",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Keep keywords concise, at most 8 items. Do not repeat keyword variants.\n\nInput:\n新闻称多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。\n\nSource IDs: heldout-repair-1",
            {
                "category": "算力政策",
                "summary": "多地推动算力券政策，支持中小企业采购 AI 推理服务，原文未出现股票代码或上市公司简称。",
                "stock_codes": [],
                "keywords": ["算力券", "AI推理服务", "中小企业", "政策支持"],
                "relevance": 3,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_strict_v5_train_english_source_short_keywords",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Keep keywords concise, at most 8 items. Do not repeat keyword variants.\n\nInput:\nSource says 000333.SZ may benefit from appliance replacement subsidies, but margin pressure remains a risk.\n\nSource IDs: heldout-repair-2",
            {
                "category": "家电",
                "summary": "000333.SZ 可能受益于家电以旧换新补贴，但利润率压力仍是风险。",
                "stock_codes": ["000333.SZ"],
                "keywords": ["appliance subsidies", "margin pressure", "000333.SZ", "家电"],
                "relevance": 4,
                "sentiment": "neutral",
            },
            "train",
        ),
        (
            "8b_strict_v5_valid_no_code_keyword_cap",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion. Keep keywords concise and do not repeat.\n\nInput:\n工信部发布机器人产业标准体系建设指南，产业链公司可能受益，但正文没有股票代码。\n\nSource IDs: heldout-repair-valid-1",
            {
                "category": "机器人",
                "summary": "工信部发布机器人产业标准体系建设指南，产业链公司可能受益，但正文没有股票代码。",
                "stock_codes": [],
                "keywords": ["机器人", "产业标准", "工信部", "政策"],
                "relevance": 3,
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
    base_train = [normalize_row(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [normalize_row(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = keyword_repair_rows()
    train_rows = [cap_keywords(row) for row in base_train + repair_train]
    valid_rows = [cap_keywords(row) for row in base_valid + repair_valid]
    for row in train_rows + valid_rows:
        output = json.loads(row["messages"][-1]["content"])
        missing = [key for key in REQUIRED_KEYS if key not in output]
        if missing:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: missing keys {missing}")
        if len(output["keywords"]) > KEYWORD_CAP:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: too many keywords")
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v5",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "keyword runaway and held-out no-code/English inputs",
        "required_keys": list(REQUIRED_KEYS),
        "keyword_cap": KEYWORD_CAP,
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v5 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
