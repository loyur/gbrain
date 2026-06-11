#!/usr/bin/env python3
"""Build 8B strict JSON v9 data after v8 required-key regression."""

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
DEFAULT_OUTPUT_NAME = "20260516_8b_crawler_strict_json_v9_balanced_required_keys"
KEYWORD_CAP = 6
REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")
V9_SYSTEM_PROMPT = (
    STRICT_SYSTEM_PROMPT
    + " Always include all required keys, especially summary. "
    + "keywords must be concise, deduplicated, and contain at most 6 items."
)


def normalize_for_v9(row: dict[str, Any]) -> dict[str, Any]:
    row = cap_keywords(row)
    output = json.loads(row["messages"][-1]["content"])
    for key in REQUIRED_KEYS:
        if key not in output:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: missing required key {key}")
    output["keywords"] = list(dict.fromkeys(output.get("keywords") or []))[:KEYWORD_CAP]
    row["messages"][-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    row["messages"][0]["content"] = V9_SYSTEM_PROMPT
    metadata = dict(row.get("metadata") or {})
    metadata["keyword_cap_v9"] = KEYWORD_CAP
    metadata["system_prompt_v9"] = "required_keys_plus_keyword_cap"
    row["metadata"] = metadata
    return row


def required_key_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = [
        (
            "8b_strict_v9_train_policy_no_code_summary_required",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. Always include category, summary, stock_codes, keywords, relevance, sentiment. Keep keywords concise, deduplicated, at most 6 items.\n\nInput:\n新闻称多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。\n\nSource IDs: v9-policy-no-code",
            {
                "category": "政策宏观",
                "summary": "多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。",
                "stock_codes": [],
                "keywords": ["算力券", "AI推理服务", "中小企业", "政策支持"],
                "relevance": 3,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_strict_v9_train_two_codes_negative_summary_required",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. Always include summary. Do not duplicate keys. Do not repeat keywords.\n\nInput:\n000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。\n\nSource IDs: v9-two-codes-negative",
            {
                "category": "行业资讯",
                "summary": "000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。",
                "stock_codes": ["000063.SZ", "600050.SH"],
                "keywords": ["运营商集采", "通信设备", "利润率承压"],
                "relevance": 4,
                "sentiment": "negative",
            },
            "train",
        ),
        (
            "8b_strict_v9_train_keyword_repeat_with_summary",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON only. keywords must be deduplicated and at most 6 items. summary is mandatory.\n\nInput:\n通信设备、通信设备、通信设备被反复提到，但正文只说行业利润率承压，没有股票代码。\n\nSource IDs: v9-keyword-repeat",
            {
                "category": "行业资讯",
                "summary": "通信设备行业被反复提到，正文关注利润率承压，但未出现股票代码。",
                "stock_codes": [],
                "keywords": ["通信设备", "利润率承压"],
                "relevance": 3,
                "sentiment": "negative",
            },
            "train",
        ),
        (
            "8b_strict_v9_valid_summary_required_no_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn all required keys. summary must be non-empty. keywords must be concise and deduplicated.\n\nInput:\n行业协会提示部分光伏辅材库存压力上升，短期价格仍有下行风险，但原文没有股票代码。\n\nSource IDs: v9-valid-no-code",
            {
                "category": "行业资讯",
                "summary": "行业协会提示部分光伏辅材库存压力上升，短期价格仍有下行风险，但原文没有股票代码。",
                "stock_codes": [],
                "keywords": ["光伏辅材", "库存压力", "价格下行"],
                "relevance": 3,
                "sentiment": "negative",
            },
            "valid",
        ),
    ]
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for row_id, user, output, split in specs:
        row = normalize_for_v9(make_row(row_id=row_id, user=user, output=output, split_hint=split))
        if split == "train":
            train_rows.append(row)
        else:
            valid_rows.append(row)
    return train_rows, valid_rows


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [normalize_for_v9(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [normalize_for_v9(normalize_row(row, source_dataset=source_dataset)) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = required_key_repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    for row in train_rows + valid_rows:
        output = json.loads(row["messages"][-1]["content"])
        missing = [key for key in REQUIRED_KEYS if key not in output]
        if missing:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: missing keys {missing}")
        if not str(output.get("summary") or "").strip():
            raise ValueError(f"{row.get('metadata', {}).get('id')}: empty summary")
        if len(output["keywords"]) > KEYWORD_CAP:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: too many keywords")
        if len(output["keywords"]) != len(set(output["keywords"])):
            raise ValueError(f"{row.get('metadata', {}).get('id')}: duplicate keywords")
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v9",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "balanced required-key preservation after v8 summary regression",
        "keyword_cap": KEYWORD_CAP,
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v9 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
