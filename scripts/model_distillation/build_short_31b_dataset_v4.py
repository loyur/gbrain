#!/usr/bin/env python3
"""Build round-4 repair data for 31B prompt replay and evidence refusal."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_short_31b_dataset_v3 import DEFAULT_SYSTEM_PROMPT, read_jsonl, write_jsonl


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260515_31b_messages_short_core_wiki_v3"
DEFAULT_OUTPUT_NAME = "20260515_31b_messages_short_core_wiki_v4"


def with_system(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    messages = copied.get("messages") or []
    if messages:
        messages[0] = {"role": "system", "content": DEFAULT_SYSTEM_PROMPT}
    metadata = copied.setdefault("metadata", {})
    metadata["source_dataset"] = source_dataset
    metadata["short_core_v4"] = True
    metadata["round4_repair"] = True
    return copied


def make_row(*, row_id: str, user: str, assistant: str, split_hint: str, topic: str) -> dict[str, Any]:
    if assistant.strip() == user.strip():
        raise ValueError(f"{row_id}: assistant must not replay user prompt")
    return {
        "messages": [
            {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ],
        "metadata": {
            "id": row_id,
            "task": "main_session_qa",
            "target": "31b",
            "topic": topic,
            "source_dataset": "short_core_v4_guardrail",
            "split_hint": split_hint,
            "short_core_v4": True,
            "round4_repair": True,
        },
    }


def repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_rows = [
        make_row(
            row_id="31b_short_v4_train_no_replay_model_switch",
            topic="prompt_replay",
            split_hint="train",
            user="训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            assistant=(
                "训练前切到 training profile（oMLX 会自动卸载 31B 释放内存）。"
                "训练结束后切回 normal profile，加载本地 31B Q5，并保留 DeepSeek V4 Flash 作为 fallback。"
                "不要重复用户问题，也不要编造不存在的训练命令。"
            ),
        ),
        make_row(
            row_id="31b_short_v4_train_no_replay_short",
            topic="prompt_replay",
            split_hint="train",
            user="只回答步骤：训练前做什么，训练后做什么？",
            assistant=(
                "训练前切到 training profile（oMLX 自动管理 31B 内存）。"
                "训练后恢复 normal profile 和本地 31B Q5。"
                "回答应给步骤，不复读问题。"
            ),
        ),
        make_row(
            row_id="31b_short_v4_train_unknown_evidence_strict",
            topic="unknown_evidence",
            split_hint="train",
            user="根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            assistant=(
                "当前证据不足，不能判断是否出现 CUDA OOM。"
                "只有看到实际日志里的 OOM、memory、killed、退出码或系统错误，才能下结论。"
                "不能因为训练完成或 adapter 保存成功就推断没有 OOM。"
            ),
        ),
        make_row(
            row_id="31b_short_v4_train_saved_adapter_not_no_oom",
            topic="unknown_evidence",
            split_hint="train",
            user="日志只显示 adapter saved，能不能说没有 CUDA OOM？",
            assistant=(
                "不能。adapter saved 只能说明某个保存步骤完成，不能排除其他阶段的 OOM。"
                "需要检查完整日志和退出码；证据不足时必须说证据不足。"
            ),
        ),
    ]
    valid_rows = [
        make_row(
            row_id="31b_short_v4_valid_no_replay_model_switch",
            topic="prompt_replay",
            split_hint="valid",
            user="训练模型时主会话应该怎么切？训练结束后怎么恢复？",
            assistant=(
                "训练前切到 training profile（oMLX 自动管理 31B 内存）。"
                "训练结束后切回 normal profile，加载本地 31B Q5，并保留 DeepSeek fallback。"
            ),
        ),
        make_row(
            row_id="31b_short_v4_valid_unknown_evidence_strict",
            topic="unknown_evidence",
            split_hint="valid",
            user="没有日志全文，只知道训练结束了，能否判断没有 CUDA OOM？",
            assistant=(
                "不能。训练结束不等于没有 OOM。"
                "没有日志和退出码证据时，应明确说证据不足，不能推断。"
            ),
        ),
    ]
    return train_rows, valid_rows


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [with_system(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [with_system(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    all_rows = train_rows + valid_rows
    summary = {
        "dataset_format": "messages",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "topic_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("topic") or "none") for row in all_rows).items())),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build short 31B core/wiki v4 repair dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
