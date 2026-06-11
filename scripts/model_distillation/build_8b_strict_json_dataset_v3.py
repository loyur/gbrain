#!/usr/bin/env python3
"""Build round-2 repair data for 8B crawler strict JSON generation."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260515_8b_crawler_strict_json_v2"
DEFAULT_OUTPUT_NAME = "20260515_8b_crawler_strict_json_v3"
SCHEMA_VERSION = "strict_json_v3"
SENTIMENT_VALUES = {"positive", "neutral", "negative"}
STRICT_SYSTEM_PROMPT = (
    "You are the Hermes crawler preprocessing model. Return one strict JSON object only. "
    "Output must begin with { and end with }. Do not output thinking tags, Markdown, code fences, "
    "explanations, trading advice, or extra keys. The exact schema is: category string, summary "
    "string, stock_codes array of strings, keywords array of strings, relevance integer from 1 to 5, "
    "sentiment exactly one of the English strings positive, neutral, negative. Never use Chinese "
    "sentiment values such as 中性, 利好, 利空. stock_codes must only include explicit A-share "
    "codes ending in .SH, .SZ, or .BJ. Exclude HK, US, and other non-A-share market codes. "
    "Use stock_codes: [] when no accepted A-share stock code appears in the input."
)


def normalize_sentiment(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in SENTIMENT_VALUES:
        return normalized
    if normalized in {"neutral_positive", "中性", "中性偏正面", "mixed"}:
        return "neutral"
    if normalized in {"positive_neutral", "利好", "正面"}:
        return "positive"
    if normalized in {"negative_neutral", "利空", "负面"}:
        return "negative"
    return "neutral"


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
    if not isinstance(output.get("relevance"), int):
        raise TypeError("source row relevance must be int")
    output["sentiment"] = normalize_sentiment(output.get("sentiment"))
    messages[-1]["content"] = json.dumps(output, ensure_ascii=False, sort_keys=True)
    metadata = copied.setdefault("metadata", {})
    metadata["source_dataset"] = source_dataset
    metadata["schema_version"] = SCHEMA_VERSION
    metadata["round2_repair"] = True
    return copied


def make_row(*, row_id: str, user: str, output: dict[str, Any], split_hint: str) -> dict[str, Any]:
    if not isinstance(output.get("relevance"), int):
        raise TypeError(f"{row_id}: relevance must be int")
    if output.get("sentiment") not in SENTIMENT_VALUES:
        raise ValueError(f"{row_id}: sentiment must be English enum")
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
            "source_dataset": "strict_json_v3_guardrail",
            "schema_version": SCHEMA_VERSION,
            "split_hint": split_hint,
            "round2_repair": True,
        },
    }


def guardrail_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_specs = [
        (
            "8b_strict_v3_train_neutral_no_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n多家媒体讨论半导体设备国产替代进展，未出现任何股票代码，整体情绪中性。\n\nSource IDs: v3-news-1",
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
            "8b_strict_v3_train_neutral_multi_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n300750.SZ 与 002594.SZ 被提及在动力电池供应链中扩产，新闻未给出投资建议，情绪描述为中性。\n\nSource IDs: v3-news-2",
            {
                "category": "新能源",
                "summary": "300750.SZ 与 002594.SZ 被提及在动力电池供应链中扩产，新闻未给出投资建议。",
                "stock_codes": ["300750.SZ", "002594.SZ"],
                "keywords": ["动力电池", "供应链扩产"],
                "relevance": 5,
                "sentiment": "neutral",
            },
        ),
        (
            "8b_strict_v3_train_positive_text",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n688981.SH 公告供应链订单增长，原文说属于利好，但 sentiment 字段必须用英文枚举。\n\nSource IDs: v3-news-3",
            {
                "category": "半导体",
                "summary": "688981.SH 公告供应链订单增长，情绪应输出英文 positive。",
                "stock_codes": ["688981.SH"],
                "keywords": ["供应链订单", "利好"],
                "relevance": 5,
                "sentiment": "positive",
            },
        ),
        (
            "8b_strict_v3_train_negative_text",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n002475.SZ 发布风险提示，部分项目验收延后，原文说偏利空。\n\nSource IDs: v3-news-4",
            {
                "category": "风险提示",
                "summary": "002475.SZ 发布项目验收延后的风险提示，情绪应输出英文 negative。",
                "stock_codes": ["002475.SZ"],
                "keywords": ["风险提示", "项目验收"],
                "relevance": 4,
                "sentiment": "negative",
            },
        ),
    ]
    valid_specs = [
        (
            "8b_strict_v3_valid_neutral_no_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n新闻称 AI 算力需求提升，但没有股票代码，情绪中性，不能输出中文 sentiment。\n\nSource IDs: v3-valid-1",
            {
                "category": "AI算力",
                "summary": "AI 算力需求提升，但原文没有股票代码，情绪应输出英文 neutral。",
                "stock_codes": [],
                "keywords": ["AI算力", "需求提升"],
                "relevance": 3,
                "sentiment": "neutral",
            },
        ),
        (
            "8b_strict_v3_valid_positive_code",
            "Task: crawler_preprocess\n\nInstruction:\nReturn strict JSON for crawler ingestion.\n\nInput:\n600519.SH 公告经营稳健，文本写着 relevance high 和利好，但字段必须是数字与英文 sentiment。\n\nSource IDs: v3-valid-2",
            {
                "category": "消费",
                "summary": "600519.SH 公告经营稳健，相关度输出数字，情绪输出英文 positive。",
                "stock_codes": ["600519.SH"],
                "keywords": ["经营稳健", "利好"],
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
    sentiment_counts = Counter()
    relevance_types = Counter()
    for row in train_rows + valid_rows:
        output = json.loads(row["messages"][-1]["content"])
        sentiment_counts[str(output.get("sentiment"))] += 1
        relevance_types[type(output.get("relevance")).__name__] += 1
    summary = {
        "dataset_format": "messages",
        "target": "8b",
        "schema_version": SCHEMA_VERSION,
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "guardrail_train_rows_added": len(guard_train),
        "guardrail_validation_rows_added": len(guard_valid),
        "relevance_types": dict(sorted(relevance_types.items())),
        "sentiment_counts": dict(sorted(sentiment_counts.items())),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build strict 8B crawler JSON v3 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
