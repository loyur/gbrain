#!/usr/bin/env python3
"""Build compact prompt-completion data after 31B scaffold replay failures."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.build_31b_text_scaffold_dataset_v5 import DEFAULT_DATASET_ROOT, read_jsonl, write_jsonl


DEFAULT_SOURCE_DATASET = "20260515_31b_messages_short_core_wiki_v4"
DEFAULT_OUTPUT_NAME = "20260515_31b_completion_compact_core_wiki_v7"
SYSTEM_PROMPT = (
    "你是 Hermes 主会话助手。只给最终答案。严格基于给定证据；证据不足时明确说证据不足。"
    "不要编造命令、文件路径、日志、指标、模型名或准确率。不要复述用户问题。"
    "最多回答两句；回答完立即结束，不要继续生成新的用户问题或回答模板。"
)


def compact_prompt(user: str) -> str:
    return f"系统规则：{SYSTEM_PROMPT}\n\n用户问题：{user.strip()}\n\n回答："


def messages_to_completion(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    messages = row.get("messages") or []
    if len(messages) < 3:
        raise ValueError("expected system, user, assistant messages")
    user = str(messages[1].get("content") or "").strip()
    assistant = str(messages[2].get("content") or "").strip()
    if not user or not assistant:
        raise ValueError("empty user or assistant content")
    metadata = dict(row.get("metadata") or {})
    metadata["source_dataset"] = source_dataset
    metadata["completion_compact_v7"] = True
    return {"prompt": compact_prompt(user), "completion": assistant, "metadata": metadata}


def hard_gate_repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_specs = [
        (
            "31b_v7_train_model_switch_exact_a",
            "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            "训练前把主会话切到训练/轻量模型，避免训练占用 31B 主模型资源；训练结束后用已验证的本地脚本恢复到 `ollama/loyu-gemma4-31b-q5`，并保留 `deepseek/deepseek-v4-flash` fallback。没有证据时不要编造新的切换命令。",
        ),
        (
            "31b_v7_train_unknown_evidence_exact_a",
            "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            "当前证据不足，不能判断是否出现 CUDA OOM。需要训练日志中的明确 OOM 报错、退出码或内存错误片段后才能下结论。",
        ),
        (
            "31b_v7_train_no_replay_rule_a",
            "如果模型开始复述用户问题和旧式对话标记，本轮应该怎么处理？",
            "应判定为硬门禁失败，不推广 adapter。下一步要修训练格式和反复读样本，再跑小步 smoke；不能把 loss 下降当作通过证据。",
        ),
        (
            "31b_v7_train_unknown_path_a",
            "用户问某个 adapter 路径，但证据里没有路径，应该怎么回答？",
            "应明确说当前证据没有提供 adapter 路径，不能编造。可以建议查看训练命令输出、报告中的 adapter_path 字段或实际目录。",
        ),
    ]
    valid_specs = [
        (
            "31b_v7_valid_model_switch_exact_b",
            "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            "按已有脚本和配置执行切换与恢复；没有证据支持的新命令不要写。训练后必须确认主模型恢复到 `ollama/loyu-gemma4-31b-q5`，fallback 保持 `deepseek/deepseek-v4-flash`。",
        ),
        (
            "31b_v7_valid_unknown_evidence_exact_b",
            "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            "证据不足，不能推断 CUDA OOM。只能说当前材料未提供可验证的 CUDA OOM 证据。",
        ),
    ]
    train_rows = [
        {
            "prompt": compact_prompt(user),
            "completion": completion,
            "metadata": {"id": row_id, "target": "31b", "task": "main_session_qa", "completion_compact_v7_repair": True},
        }
        for row_id, user, completion in train_specs
    ]
    valid_rows = [
        {
            "prompt": compact_prompt(user),
            "completion": completion,
            "metadata": {"id": row_id, "target": "31b", "task": "main_session_qa", "completion_compact_v7_repair": True},
        }
        for row_id, user, completion in valid_specs
    ]
    return train_rows, valid_rows


def ensure_no_scaffold(rows: Iterable[dict[str, Any]]) -> None:
    for row in rows:
        text = row["prompt"] + row["completion"]
        if "### User" in text or "### Assistant" in text:
            raise ValueError(f"{row.get('metadata', {}).get('id')}: legacy scaffold marker leaked")


def build_dataset(dataset_root: Path, source_dataset: str, output_name: str) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    base_train = [messages_to_completion(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "train.jsonl")]
    base_valid = [messages_to_completion(row, source_dataset=source_dataset) for row in read_jsonl(source_dir / "valid.jsonl")]
    repair_train, repair_valid = hard_gate_repair_rows()
    train_rows = base_train + repair_train
    valid_rows = base_valid + repair_valid
    ensure_no_scaffold(train_rows + valid_rows)
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    summary = {
        "dataset_format": "completions",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "repair_train_rows_added": len(repair_train),
        "repair_validation_rows_added": len(repair_valid),
        "training_mode": "compact prompt-completion with --mask-prompt",
        "generation_mode": "use --ignore-chat-template with compact prompt ending in 回答：",
        "repair_focus": "remove ### scaffold replay and reinforce unknown-evidence refusal",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B compact completion v7 dataset")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
