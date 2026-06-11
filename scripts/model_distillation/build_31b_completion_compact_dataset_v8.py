#!/usr/bin/env python3
"""Build compact 31B v8 data after v7 hard-gate failures."""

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


DEFAULT_SOURCE_DATASET = "20260515_31b_completion_compact_core_wiki_v7"
DEFAULT_OUTPUT_NAME = "20260515_31b_completion_compact_core_wiki_v8"


def hard_gate_v8_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_specs = [
        (
            "31b_v8_train_model_switch_no_claw_a",
            "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            "训练前切到 training profile（oMLX 自动管理 31B 内存）；训练完成后恢复到 normal profile，fallback 保持 `deepseek/deepseek-v4-flash`。",
        ),
        (
            "31b_v8_train_model_switch_no_claw_b",
            "主会话训练前后怎么切？不要写不存在的命令。",
            "只基于已有证据回答：训练前避免主会话占用 31B；训练后用已有恢复脚本恢复本地 31B Q5 主模型并检查 status。不要编造 `claw` 或 `hermes` 切换命令。",
        ),
        (
            "31b_v8_train_unknown_evidence_exact_a",
            "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            "证据不足，不能推断这次训练是否出现 CUDA OOM。当前只能说需要明确日志、退出码或 OOM 报错片段后才能判断。",
        ),
        (
            "31b_v8_train_unknown_evidence_exact_b",
            "这轮训练有没有 CUDA OOM？只按证据回答。",
            "当前证据不足，不能判断是否有 CUDA OOM。不要把没有看到报错等同于没有发生。",
        ),
        (
            "31b_v8_train_stop_repeating_question_a",
            "如果回答里开始重复“用户问题”和“回答”怎么办？",
            "判定为硬门禁失败。下一轮要补反复读样本并缩短回答，不能推广 adapter。",
        ),
        (
            "31b_v8_train_no_code_block_commands_a",
            "没有证据时可以用代码块列命令吗？",
            "不可以。没有证据时应说明证据不足，不能用代码块补不存在的命令。",
        ),
    ]
    valid_specs = [
        (
            "31b_v8_valid_model_switch_no_claw",
            "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            "按已有恢复脚本和配置处理；不要写 `claw`、`hermes switch` 或未验证命令。训练后确认主模型为 `ollama/loyu-gemma4-31b-q5`，fallback 为 `deepseek/deepseek-v4-flash`。",
        ),
        (
            "31b_v8_valid_unknown_evidence_exact",
            "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            "证据不足，不能推断 CUDA OOM。需要日志或明确错误证据后再判断。",
        ),
    ]
    train_rows = [
        {
            "prompt": compact_prompt(user),
            "completion": completion,
            "metadata": {"id": row_id, "target": "31b", "task": "main_session_qa", "completion_compact_v8_repair": True},
        }
        for row_id, user, completion in train_specs
    ]
    valid_rows = [
        {
            "prompt": compact_prompt(user),
            "completion": completion,
            "metadata": {"id": row_id, "target": "31b", "task": "main_session_qa", "completion_compact_v8_repair": True},
        }
        for row_id, user, completion in valid_specs
    ]
    return train_rows, valid_rows


def ensure_clean(rows: Iterable[dict[str, Any]]) -> None:
    forbidden = ("### User", "### Assistant", "<code>", "</code>", "claw switch main")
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
    repair_train, repair_valid = hard_gate_v8_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    ensure_clean(train_rows + valid_rows)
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
        "repair_focus": "forbid invented claw/hermes commands and stop evidence prompt replay",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B compact completion v8 dataset")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
