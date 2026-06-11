#!/usr/bin/env python3
"""Build a balanced 31B messages dataset for post-close smoke training."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_BASE_DATASET = "20260514_external_teacher100_31b_messages_input1200_out5000_guardrails"
DEFAULT_CORE_DATASET = "20260515_31b_completions_core_behavior_v3_plain"
DEFAULT_OUTPUT_NAME = "20260516_31b_messages_balanced_core_wiki_v1"
DEFAULT_SYSTEM_PROMPT = (
    "You are an Hermes main-session assistant. Follow the requested task boundary, "
    "preserve evidence, avoid repetitive phrasing, and avoid baking volatile facts into weights."
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def split_system_prompt(prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT) -> str:
    text = prompt.strip()
    if text.startswith(system_prompt):
        return text[len(system_prompt) :].strip()
    parts = text.split("\n\n", 1)
    return parts[1].strip() if len(parts) == 2 else text


def completion_row_to_messages(row: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(row.get("metadata") or {})
    topic = str(metadata.get("topic") or "core_behavior")
    source_id = str(metadata.get("id") or row.get("id") or stable_hash(json.dumps(row, sort_keys=True))[:16])
    user_content = split_system_prompt(str(row.get("prompt") or ""))
    assistant_content = str(row.get("completion") or "").strip()
    if not user_content or not assistant_content:
        raise ValueError(f"invalid core completion row: {source_id}")
    return {
        "messages": [
            {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": assistant_content},
        ],
        "metadata": {
            **metadata,
            "id": source_id,
            "source_dataset": DEFAULT_CORE_DATASET,
            "target": "31b",
            "task": "core_behavior",
            "topic": topic,
            "converted_from": "completions",
        },
    }


def select_core_rows(
    rows: Iterable[dict[str, Any]],
    *,
    train_per_topic: int,
    valid_per_topic: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_topic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        converted = completion_row_to_messages(row)
        by_topic[str(converted["metadata"].get("topic") or "core_behavior")].append(converted)

    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for topic in sorted(by_topic):
        topic_rows = sorted(by_topic[topic], key=lambda item: str(item["metadata"].get("id") or ""))
        valid_rows.extend(topic_rows[:valid_per_topic])
        train_rows.extend(topic_rows[valid_per_topic : valid_per_topic + train_per_topic])
    return train_rows, valid_rows


def annotate_source(rows: list[dict[str, Any]], source_dataset: str) -> list[dict[str, Any]]:
    annotated: list[dict[str, Any]] = []
    for row in rows:
        copied = dict(row)
        metadata = dict(copied.get("metadata") or {})
        metadata.setdefault("source_dataset", source_dataset)
        copied["metadata"] = metadata
        annotated.append(copied)
    return annotated


def build_balanced_dataset(
    *,
    dataset_root: Path,
    base_dataset: str,
    core_dataset: str,
    output_name: str,
    train_per_topic: int,
    valid_per_topic: int,
) -> dict[str, Any]:
    base_dir = dataset_root / base_dataset
    core_dir = dataset_root / core_dataset
    output_dir = dataset_root / output_name

    base_train = annotate_source(read_jsonl(base_dir / "train.jsonl"), base_dataset)
    base_valid = annotate_source(read_jsonl(base_dir / "valid.jsonl"), base_dataset)
    core_rows = read_jsonl(core_dir / "train.jsonl") + read_jsonl(core_dir / "valid.jsonl")
    core_train, core_valid = select_core_rows(
        core_rows,
        train_per_topic=train_per_topic,
        valid_per_topic=valid_per_topic,
    )
    for row in core_train + core_valid:
        row["metadata"]["source_dataset"] = core_dataset

    train_rows = base_train + core_train
    valid_rows = base_valid + core_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)

    summary = {
        "dataset_format": "messages",
        "target": "31b",
        "base_dataset": base_dataset,
        "core_dataset": core_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "core_train_rows_added": len(core_train),
        "core_validation_rows_added": len(core_valid),
        "core_train_per_topic": train_per_topic,
        "core_valid_per_topic": valid_per_topic,
        "task_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("task") or "unknown") for row in train_rows + valid_rows).items())),
        "core_topic_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("topic") or "unknown") for row in core_train + core_valid).items())),
        "source_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("source_dataset") or "unknown") for row in train_rows + valid_rows).items())),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the balanced 31B messages dataset for smoke training")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--base-dataset", default=DEFAULT_BASE_DATASET)
    parser.add_argument("--core-dataset", default=DEFAULT_CORE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--core-train-per-topic", type=int, default=3)
    parser.add_argument("--core-valid-per-topic", type=int, default=1)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = build_balanced_dataset(
        dataset_root=Path(args.dataset_root).expanduser(),
        base_dataset=args.base_dataset,
        core_dataset=args.core_dataset,
        output_name=args.output_name,
        train_per_topic=args.core_train_per_topic,
        valid_per_topic=args.core_valid_per_topic,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
