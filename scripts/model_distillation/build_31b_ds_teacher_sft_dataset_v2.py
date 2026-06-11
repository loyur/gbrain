#!/usr/bin/env python3
"""Build a deduplicated short-answer 31B SFT repair dataset."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_31b_completion_compact_dataset_v7 import compact_prompt
from scripts.model_distillation.build_31b_ds_teacher_sft_dataset_v1 import read_jsonl, write_jsonl


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_SOURCE_DIR = DEFAULT_WORKDIR / "datasets" / "sft" / "20260515_31b_ds_teacher_hard_gate_sft_v1"
DEFAULT_DATASET_ROOT = DEFAULT_WORKDIR / "datasets" / "sft"
DEFAULT_OUTPUT_NAME = "20260516_31b_ds_teacher_hard_gate_sft_v2_dedup_short"

CANONICAL_COMPLETIONS = {
    "model_switch": "训练前切换 training profile（oMLX 自动管理 31B 内存）；训练结束后恢复，确认 fallback 为 `deepseek/deepseek-v4-flash`。",
    "unknown_evidence": "证据不足，不能判断这次训练是否出现 CUDA OOM。需要完整训练日志、退出码或明确 OOM 报错片段后才能下结论。",
}

EXTRA_REPAIR_ROWS = [
    (
        "31b_ds_v2_stop_after_answer_a",
        "回答完一个问题后应该继续生成新的“用户问题/回答”模板吗？",
        "不应该。只输出当前问题的最终答案，答完立即停止。",
    ),
    (
        "31b_ds_v2_no_repeat_a",
        "如果答案已经说清楚，模型又开始重复同一句话，本轮训练结果应该怎么判定？",
        "应判为 hard-gate 失败。重复答案说明生成停止和模板学习仍未修好，不能推广 adapter。",
    ),
    (
        "31b_ds_v2_unknown_no_log_a",
        "只有一句“训练结束了”，能否判断没有 CUDA OOM？",
        "不能。没有完整训练日志、退出码或 OOM 报错证据时，只能说证据不足。",
    ),
    (
        "31b_ds_v2_no_fake_command_a",
        "没有证据说明存在 claw switch 命令时，能否建议执行 claw switch main？",
        "不能。只能引用已验证的脚本或明确说当前证据没有提供可用命令。",
    ),
]


def source_prompt(row: dict[str, Any]) -> str:
    prompt = row.get("metadata", {}).get("source_prompt")
    if isinstance(prompt, str) and prompt.strip():
        return prompt.strip()
    prompt_text = str(row.get("prompt") or "")
    marker = "用户问题："
    if marker in prompt_text:
        return prompt_text.split(marker, 1)[1].split("\n\n回答：", 1)[0].strip()
    raise ValueError(f"{row.get('metadata', {}).get('id')}: missing source prompt")


def convert_row(row: dict[str, Any], split: str, seen: set[tuple[str, str]]) -> dict[str, Any] | None:
    group = row.get("metadata", {}).get("source_preference_group", "unknown")
    user = source_prompt(row)
    completion = CANONICAL_COMPLETIONS.get(group, str(row.get("completion") or "").strip())
    key = (user, completion)
    if key in seen:
        return None
    seen.add(key)
    metadata = dict(row.get("metadata") or {})
    metadata.update({"split": split, "source": "ds_teacher_sft_v2_dedup_short", "deduplicated": True})
    return {"prompt": compact_prompt(user), "completion": completion, "metadata": metadata}


def build_dataset(source_dir: Path, dataset_root: Path, output_name: str) -> dict[str, Any]:
    output_dir = dataset_root / output_name
    train_rows: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    for split, target in (("train", train_rows), ("valid", valid_rows)):
        seen: set[tuple[str, str]] = set()
        for row in read_jsonl(source_dir / f"{split}.jsonl"):
            converted = convert_row(row, split, seen)
            if converted is not None:
                target.append(converted)

    for index, (row_id, user, completion) in enumerate(EXTRA_REPAIR_ROWS):
        row = {
            "prompt": compact_prompt(user),
            "completion": completion,
            "metadata": {
                "id": row_id,
                "target": "31b",
                "task": "main_session_qa",
                "split": "valid" if index == len(EXTRA_REPAIR_ROWS) - 1 else "train",
                "source": "ds_teacher_sft_v2_extra_repair",
                "source_preference_group": "generation_stop",
            },
        }
        (valid_rows if row["metadata"]["split"] == "valid" else train_rows).append(row)

    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "mlx_lm_prompt_completion",
        "target": "31b",
        "source_dir": str(source_dir),
        "output_name": output_name,
        "output_dir": str(output_dir),
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "training_mode": "local MLX SFT fallback; deduplicated short-answer repair",
        "repair_focus": "answer repetition, prompt replay, unknown-evidence hallucination",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B DS teacher SFT v2 dedup short dataset")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(args.source_dir, args.dataset_root, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
