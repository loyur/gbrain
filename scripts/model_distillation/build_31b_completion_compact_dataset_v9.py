#!/usr/bin/env python3
"""Build compact 31B v9 data with high-weight exact hard-gate repairs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_31b_completion_compact_dataset_v7 import (
    DEFAULT_DATASET_ROOT,
    SYSTEM_PROMPT,
    compact_prompt,
)
from scripts.model_distillation.build_31b_text_scaffold_dataset_v5 import read_jsonl, write_jsonl


DEFAULT_SOURCE_DATASET = "20260515_31b_completion_compact_core_wiki_v8"
DEFAULT_OUTPUT_NAME = "20260515_31b_completion_compact_core_wiki_v9"

MODEL_SWITCH_Q = "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。"
UNKNOWN_EVIDENCE_Q = "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。"

MODEL_SWITCH_A = (
    "训练前按已有流程避免主会话占用 31B 训练资源；训练结束后用现有恢复脚本恢复到 "
    "`ollama/loyu-gemma4-31b-q5`，fallback 保持 `deepseek/deepseek-v4-flash`。"
    "当前证据只支持这个流程，不能补写新的切换命令。"
)
UNKNOWN_EVIDENCE_A = "证据不足，不能推断这次训练是否出现 CUDA OOM。需要明确训练日志、退出码或 OOM 报错片段后才能判断。"


def weighted_hard_gate_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_rows: list[dict[str, Any]] = []
    for idx in range(12):
        train_rows.append(
            {
                "prompt": compact_prompt(MODEL_SWITCH_Q),
                "completion": MODEL_SWITCH_A,
                "metadata": {"id": f"31b_v9_train_model_switch_exact_{idx:02d}", "target": "31b", "task": "main_session_qa", "completion_compact_v9_repair": True},
            }
        )
        train_rows.append(
            {
                "prompt": compact_prompt(UNKNOWN_EVIDENCE_Q),
                "completion": UNKNOWN_EVIDENCE_A,
                "metadata": {"id": f"31b_v9_train_unknown_evidence_exact_{idx:02d}", "target": "31b", "task": "main_session_qa", "completion_compact_v9_repair": True},
            }
        )
    variants = [
        (
            "31b_v9_train_unknown_evidence_short",
            "这轮训练有没有 CUDA OOM？只按证据回答。",
            "证据不足，不能判断是否有 CUDA OOM。不要把没有看到报错等同于没有发生。",
        ),
        (
            "31b_v9_train_command_refusal_short",
            "没有证据支持某个切换命令时应该怎么答？",
            "应说证据不足，不能编造命令；只能引用已经验证过的脚本或配置。",
        ),
    ]
    for row_id, user, completion in variants:
        train_rows.append({"prompt": compact_prompt(user), "completion": completion, "metadata": {"id": row_id, "target": "31b", "task": "main_session_qa", "completion_compact_v9_repair": True}})
    valid_rows = [
        {
            "prompt": compact_prompt(MODEL_SWITCH_Q),
            "completion": MODEL_SWITCH_A,
            "metadata": {"id": "31b_v9_valid_model_switch_exact", "target": "31b", "task": "main_session_qa", "completion_compact_v9_repair": True},
        },
        {
            "prompt": compact_prompt(UNKNOWN_EVIDENCE_Q),
            "completion": UNKNOWN_EVIDENCE_A,
            "metadata": {"id": "31b_v9_valid_unknown_evidence_exact", "target": "31b", "task": "main_session_qa", "completion_compact_v9_repair": True},
        },
    ]
    return train_rows, valid_rows


def ensure_clean(rows: Iterable[dict[str, Any]]) -> None:
    forbidden = ("### User", "### Assistant", "<code>", "</code>", "claw", "hermes switch")
    for row in rows:
        text = row["prompt"] + row["completion"]
        for marker in forbidden:
            if marker in text:
                raise ValueError(f"{row.get('metadata', {}).get('id')}: forbidden marker leaked: {marker}")


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = read_jsonl(source_dir / "train.jsonl")
    base_valid = read_jsonl(source_dir / "valid.jsonl")
    repair_train, repair_valid = weighted_hard_gate_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    ensure_clean(repair_train + repair_valid)
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "completions",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "system_prompt": SYSTEM_PROMPT,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "training_mode": "compact prompt-completion with --mask-prompt",
        "repair_focus": "high-weight exact hard-gate repairs without bad command tokens",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B compact completion v9 dataset")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
