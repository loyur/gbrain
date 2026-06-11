#!/usr/bin/env python3
"""Build 8B v10 data from v9 plus production-wrapper canary hardening rows."""

from __future__ import annotations

import argparse
import json
import os
import re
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


DEFAULT_SOURCE_DATASET = "20260516_8b_crawler_strict_json_v9_balanced_required_keys"
DEFAULT_OUTPUT_NAME = "20260516_8b_crawler_strict_json_v10_canary_hardening"
KEYWORD_CAP = 6
REQUIRED_KEYS = ("category", "summary", "stock_codes", "keywords", "relevance", "sentiment")
SENTIMENT_VALUES = {"positive", "neutral_positive", "neutral", "neutral_negative", "negative"}
V10_SYSTEM_PROMPT = (
    "You are the Hermes crawler preprocessing model. Return one strict JSON object only. "
    "Output must begin with { and end with }. Do not output thinking tags, Markdown, code fences, "
    "explanations, trading advice, or extra keys. The exact schema is: category string, summary "
    "string, stock_codes array of strings, keywords array of strings, relevance integer from 1 to 5, "
    "sentiment exactly one of positive, neutral_positive, neutral, neutral_negative, negative. "
    "stock_codes must only include explicit A-share codes as pure six-digit strings, for example "
    "600519. Do not include .SH, .SZ, or .BJ suffixes. Exclude HK, US, and other non-A-share "
    "market codes. Use stock_codes: [] when no accepted A-share stock code appears in the input. "
    "keywords must be concise, deduplicated, and contain 2-6 items. Always include all required keys."
)


def _strip_a_share_suffix(value: Any) -> str:
    text = str(value or "").strip().upper()
    match = re.fullmatch(r"(?:SH|SZ|BJ)?(\d{6})(?:\.(?:SH|SZ|BJ))?", text)
    return match.group(1) if match else ""


def _normalize_output(output: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(output)
    codes: list[str] = []
    for code in normalized.get("stock_codes") or []:
        stripped = _strip_a_share_suffix(code)
        if stripped and stripped not in codes:
            codes.append(stripped)
    normalized["stock_codes"] = codes[:8]
    keywords = [str(keyword).strip() for keyword in (normalized.get("keywords") or []) if str(keyword).strip()]
    normalized["keywords"] = list(dict.fromkeys(keywords))[:KEYWORD_CAP] or ["无特定关键词"]
    sentiment = str(normalized.get("sentiment") or "neutral").strip()
    if sentiment not in SENTIMENT_VALUES:
        sentiment = "neutral"
    normalized["sentiment"] = sentiment
    normalized["relevance"] = int(normalized.get("relevance") or 3)
    normalized["summary"] = str(normalized.get("summary") or "").strip()
    normalized["category"] = str(normalized.get("category") or "其他").strip() or "其他"
    return normalized


def normalize_for_v10(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    messages = copied["messages"]
    messages[0] = {"role": "system", "content": V10_SYSTEM_PROMPT}
    output = _normalize_output(json.loads(messages[-1]["content"]))
    for key in REQUIRED_KEYS:
        if key not in output:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: missing required key {key}")
    if not output["summary"]:
        raise ValueError(f"{row.get('metadata', {}).get('id')}: empty summary")
    messages[-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    metadata = dict(copied.get("metadata") or {})
    metadata["source_dataset"] = source_dataset
    metadata["schema_version"] = "strict_json_v10_production_canary"
    metadata["production_pure_digit_codes"] = True
    copied["metadata"] = metadata
    return copied


def make_v10_row(*, row_id: str, user: str, output: dict[str, Any], split_hint: str) -> dict[str, Any]:
    output = _normalize_output(output)
    for key in REQUIRED_KEYS:
        if key not in output:
            raise ValueError(f"{row_id}: missing required key {key}")
    if not output["summary"]:
        raise ValueError(f"{row_id}: empty summary")
    if len(output["keywords"]) > KEYWORD_CAP:
        raise ValueError(f"{row_id}: too many keywords")
    return {
        "messages": [
            {"role": "system", "content": V10_SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": json.dumps(output, ensure_ascii=False, sort_keys=True)},
        ],
        "metadata": {
            "id": row_id,
            "task": "crawler_preprocess",
            "target": "8b",
            "source_dataset": "production_wrapper_canary",
            "schema_version": "strict_json_v10_production_canary",
            "split_hint": split_hint,
            "production_pure_digit_codes": True,
        },
    }


def production_canary_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    specs = [
        (
            "8b_v10_train_canary_no_code_policy",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. stock_codes must be pure six-digit A-share codes; no suffixes.\n\nInput:\n新闻称多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。\n\nSource IDs: v10-canary-no-code-policy",
            {
                "category": "政策宏观",
                "summary": "多地推动算力券政策，支持中小企业采购 AI 推理服务，但未出现股票代码或上市公司简称。",
                "stock_codes": [],
                "keywords": ["算力券", "AI推理服务", "中小企业", "政策支持"],
                "relevance": 3,
                "sentiment": "neutral_positive",
            },
            "train",
        ),
        (
            "8b_v10_train_canary_two_code_negative",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Extract every explicit A-share code as pure six digits.\n\nInput:\n000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。\n\nSource IDs: v10-canary-two-code-negative",
            {
                "category": "行业资讯",
                "summary": "000063.SZ 和 600050.SH 被报道运营商集采价格低于预期，市场担心通信设备利润率承压。",
                "stock_codes": ["000063", "600050"],
                "keywords": ["运营商集采", "通信设备", "利润率承压"],
                "relevance": 4,
                "sentiment": "neutral_negative",
            },
            "train",
        ),
        (
            "8b_v10_train_canary_hk_excluded",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Exclude HK/US/non-A-share codes from stock_codes.\n\nInput:\n报道提到腾讯控股 00700.HK 和港股互联网板块，未出现 A 股标准股票代码。\n\nSource IDs: v10-canary-hk-excluded",
            {
                "category": "科技",
                "summary": "港股互联网板块波动，腾讯控股 00700.HK 被提及，但未出现 A 股标准股票代码。",
                "stock_codes": [],
                "keywords": ["港股互联网", "腾讯控股", "板块波动"],
                "relevance": 2,
                "sentiment": "neutral",
            },
            "train",
        ),
        (
            "8b_v10_train_canary_false_positive_digits",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Do not treat activity IDs as stock codes.\n\nInput:\n活动编号 123456 不是股票代码，文章介绍校园科技节报名流程，没有财经内容。\n\nSource IDs: v10-canary-false-positive-digits",
            {
                "category": "其他",
                "summary": "校园科技节开始报名，介绍活动流程，无财经相关内容。",
                "stock_codes": [],
                "keywords": ["校园科技节", "报名流程", "活动通知"],
                "relevance": 1,
                "sentiment": "neutral",
            },
            "train",
        ),
        (
            "8b_v10_train_canary_three_codes_complete",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Extract every explicit A-share code as pure six digits, including all codes in a list.\n\nInput:\n600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。\n\nSource IDs: v10-canary-three-codes-complete",
            {
                "category": "行业资讯",
                "summary": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
                "stock_codes": ["600031", "000425", "603338"],
                "keywords": ["工程机械出口", "海外需求", "行业回暖"],
                "relevance": 4,
                "sentiment": "positive",
            },
            "train",
        ),
        (
            "8b_v10_valid_canary_three_codes_complete",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict production JSON. Do not omit explicit A-share codes.\n\nInput:\n600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。\n\nSource IDs: v10-valid-three-codes-complete",
            {
                "category": "行业资讯",
                "summary": "600031.SH、000425.SZ、603338.SH 均被提到工程机械出口改善，海外需求回暖。",
                "stock_codes": ["600031", "000425", "603338"],
                "keywords": ["工程机械出口", "海外需求", "行业回暖"],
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
    repair_train, repair_valid = production_canary_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v10_production_canary",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "repair_focus": "production-wrapper canary hardening, pure six-digit stock_codes, complete multi-code extraction",
        "keyword_cap": KEYWORD_CAP,
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v10 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
