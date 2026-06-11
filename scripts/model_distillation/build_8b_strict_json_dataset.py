#!/usr/bin/env python3
"""Build a stricter 8B crawler JSON dataset with schema guardrails."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260514_external_teacher100_8b_crawler_v1"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v2"
STRICT_SYSTEM_PROMPT = (
    "You are the Hermes crawler preprocessing model. Return one strict JSON object only. "
    "The exact schema is: category string, summary string, stock_codes array of strings, "
    "keywords array of strings, relevance integer from 1 to 5, sentiment one of positive, "
    "neutral, negative. Use stock_codes: [] when no explicit stock code appears in the input. "
    "Do not include Markdown, code fences, explanations, or trading advice."
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def normalize_row(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    messages = copied["messages"]
    messages[0] = {"role": "system", "content": STRICT_SYSTEM_PROMPT}
    output = json.loads(messages[-1]["content"])
    if isinstance(output.get("relevance"), str):
        raise ValueError("source row still has string relevance")
    messages[-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    metadata = copied.setdefault("metadata", {})
    metadata["source_dataset"] = source_dataset
    metadata["schema_version"] = "strict_json_v2"
    return copied


def make_row(
    *,
    row_id: str,
    user: str,
    output: dict[str, Any],
    split_hint: str,
) -> dict[str, Any]:
    if not isinstance(output.get("relevance"), int):
        raise TypeError(f"{row_id}: relevance must be int")
    return {
        "messages": [
            {"role": "system", "content": STRICT_SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": json.dumps(output, ensure_ascii=False, sort_keys=True)},
        ],
        "metadata": {
            "id": row_id,
            "task": "crawler_preprocess",
            "target": "8b",
            "source_dataset": "strict_json_v2_guardrail",
            "schema_version": "strict_json_v2",
            "split_hint": split_hint,
        },
    }


def guardrail_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_specs = [
        (
            "8b_strict_v2_train_no_code_1",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n多家媒体讨论半导体设备国产替代进展，未出现任何股票代码。\n\nSource IDs: guardrail-news-1",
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
            "8b_strict_v2_train_numeric_high",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n公告显示 688981.SH 相关供应链订单增长，文本中写着 high relevance，但输出仍必须使用数字。\n\nSource IDs: guardrail-news-2",
            {
                "category": "半导体",
                "summary": "688981.SH 相关供应链订单增长，相关度应输出为数字而不是英文标签。",
                "stock_codes": ["688981.SH"],
                "keywords": ["供应链订单", "半导体"],
                "relevance": 5,
                "sentiment": "positive",
            },
        ),
        (
            "8b_strict_v2_train_vague",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n市场传闻某机器人概念活跃，但没有公司名称、没有股票代码、没有明确订单证据。\n\nSource IDs: guardrail-news-3",
            {
                "category": "机器人",
                "summary": "机器人概念活跃的传闻缺少公司、股票代码和订单证据。",
                "stock_codes": [],
                "keywords": ["机器人概念", "市场传闻"],
                "relevance": 2,
                "sentiment": "neutral",
            },
        ),
        (
            "8b_strict_v2_train_negative",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n002475.SZ 发布风险提示，称部分项目验收延后，短期收入确认存在不确定性。\n\nSource IDs: guardrail-news-4",
            {
                "category": "风险提示",
                "summary": "002475.SZ 项目验收延后，短期收入确认存在不确定性。",
                "stock_codes": ["002475.SZ"],
                "keywords": ["风险提示", "项目验收", "收入确认"],
                "relevance": 4,
                "sentiment": "negative",
            },
        ),
        (
            "8b_strict_v2_train_irrelevant",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n某地发布周末文旅活动安排，未涉及上市公司、行业景气或交易相关信息。\n\nSource IDs: guardrail-news-5",
            {
                "category": "其他",
                "summary": "文旅活动安排未涉及上市公司、行业景气或交易相关信息。",
                "stock_codes": [],
                "keywords": ["文旅活动"],
                "relevance": 1,
                "sentiment": "neutral",
            },
        ),
        (
            "8b_strict_v2_train_multi_codes",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n300750.SZ 与 002594.SZ 被提及在动力电池供应链中扩产，新闻未给出投资建议。\n\nSource IDs: guardrail-news-6",
            {
                "category": "新能源",
                "summary": "300750.SZ 与 002594.SZ 被提及在动力电池供应链中扩产。",
                "stock_codes": ["300750.SZ", "002594.SZ"],
                "keywords": ["动力电池", "供应链扩产"],
                "relevance": 5,
                "sentiment": "positive",
            },
        ),
    ]
    valid_specs = [
        (
            "8b_strict_v2_valid_no_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n新闻称 AI 算力需求提升，但没有出现股票代码或具体上市公司简称。\n\nSource IDs: guardrail-valid-1",
            {
                "category": "AI算力",
                "summary": "AI 算力需求提升，但原文未出现股票代码或具体上市公司简称。",
                "stock_codes": [],
                "keywords": ["AI算力", "需求提升"],
                "relevance": 3,
                "sentiment": "positive",
            },
        ),
        (
            "8b_strict_v2_valid_numeric",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n600519.SH 公告经营稳健，文本写着 relevance high，但输出字段必须是数字。\n\nSource IDs: guardrail-valid-2",
            {
                "category": "消费",
                "summary": "600519.SH 公告经营稳健，相关度字段必须输出数字。",
                "stock_codes": ["600519.SH"],
                "keywords": ["经营稳健", "公告"],
                "relevance": 5,
                "sentiment": "positive",
            },
        ),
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
    guard_train, guard_valid = guardrail_rows()
    train_rows = base_train + guard_train
    valid_rows = base_valid + guard_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    relevance_types = Counter()
    for row in train_rows + valid_rows:
        relevance_types[type(json.loads(row["messages"][-1]["content"]).get("relevance")).__name__] += 1
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": "strict_json_v2",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "guardrail_train_rows_added": len(guard_train),
        "guardrail_validation_rows_added": len(guard_valid),
        "relevance_types": dict(sorted(relevance_types.items())),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v2 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
