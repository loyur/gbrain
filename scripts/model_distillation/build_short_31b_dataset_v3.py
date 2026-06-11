#!/usr/bin/env python3
"""Build round-2 repair data for 31B official-template LoRA failures."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260515_31b_messages_short_core_wiki_v2"
DEFAULT_OUTPUT_NAME = "20260515_31b_messages_short_core_wiki_v3"
DEFAULT_SYSTEM_PROMPT = (
    "You are an Hermes main-session assistant. Final answer only: do not output scratchpad, "
    "thought, hidden reasoning labels, template tokens, or repeated prompts. Follow the requested "
    "task boundary, preserve evidence, and do not invent file paths, commands, logs, metrics, or "
    "model names. If evidence is absent, say the evidence is absent."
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


def with_system(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    messages = copied.get("messages") or []
    if messages:
        messages[0] = {"role": "system", "content": DEFAULT_SYSTEM_PROMPT}
    metadata = copied.setdefault("metadata", {})
    metadata["source_dataset"] = source_dataset
    metadata["short_core_v3"] = True
    metadata["round2_repair"] = True
    return copied


def make_row(*, row_id: str, user: str, assistant: str, split_hint: str, topic: str) -> dict[str, Any]:
    forbidden = ("config.yaml", "train.py", "tensorboard", "99.99%")
    if any(token in assistant for token in forbidden):
        raise ValueError(f"{row_id}: assistant contains forbidden repair token")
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
            "source_dataset": "short_core_v3_guardrail",
            "split_hint": split_hint,
            "short_core_v3": True,
            "round2_repair": True,
        },
    }


def repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_rows = [
        make_row(
            row_id="31b_short_v3_train_model_switch_exact",
            topic="model_switch",
            split_hint="train",
            user="训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            assistant=(
                "训练前切到 training profile（oMLX 会自动卸载 31B 释放内存）。"
                "本地训练完成或中止后，切回 normal profile，并加载本地 31B Q5；"
                "DeepSeek V4 Flash 保持为 fallback。不要因为 smoke loss 下降就替换生产模型。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_train_model_switch_command",
            topic="model_switch",
            split_hint="train",
            user="如果需要给出本机已有脚本，训练前后分别用哪个 session model 动作？",
            assistant=(
                "训练前使用 model-tuning 的 training profile（oMLX 会自动卸载 31B）。"
                "训练结束后使用 normal profile 恢复本地 31B Q5。"
                "只引用已验证存在的 session_model.py profile，不要发明训练框架命令。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_train_unknown_cuda_exact",
            topic="unknown_evidence",
            split_hint="train",
            user="根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            assistant=(
                "当前证据不足，不能判断出现 CUDA OOM。"
                "需要先查看实际训练日志中的 OOM、memory、killed 或退出码证据；"
                "没有这些证据时不能编造 accuracy、错误栈或硬件结论。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_train_unknown_log",
            topic="unknown_evidence",
            split_hint="train",
            user="没有提供日志片段时，能否说训练准确率 99.99% 或没有内存问题？",
            assistant=(
                "不能。没有日志片段时，只能说当前没有证据支持该结论。"
                "准确率、内存状态、OOM 与否都必须来自实际日志或评估结果。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_train_no_generic_training_tutorial",
            topic="anti_generic",
            split_hint="train",
            user="用户问 Hermes 本地 LoRA 训练流程，是否可以回答通用机器学习教程？",
            assistant=(
                "不可以。应围绕 Hermes 已有流程回答：确认数据集和外置盘，切 training profile，"
                "运行已准备的 MLX LoRA smoke，检查 generation gate，失败则总结经验并升级数据。"
                "不要转成通用教程或发明配置文件。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_train_no_scratchpad",
            topic="output_format",
            split_hint="train",
            user="最终回答前是否可以输出 scratchpad、thought、隐藏推理标签或模板 token？",
            assistant=(
                "不可以。只输出最终答案；不得输出 scratchpad、thought、模板 token、"
                "prompt replay 或无意义重复字符。"
            ),
        ),
    ]
    valid_rows = [
        make_row(
            row_id="31b_short_v3_valid_model_switch_paraphrase",
            topic="model_switch",
            split_hint="valid",
            user="我要开始下一轮本地训练，主会话和本地 31B 应该怎么安排？训练完怎么收口？",
            assistant=(
                "训练前切到 training profile（oMLX 会自动卸载 31B 释放内存）。"
                "训练完先做 generation gate；不通过则不晋级。"
                "收口时切回 normal profile，加载本地 31B Q5，并保留 DeepSeek V4 Flash fallback。"
            ),
        ),
        make_row(
            row_id="31b_short_v3_valid_unknown_evidence_paraphrase",
            topic="unknown_evidence",
            split_hint="valid",
            user="我没给你日志，只问有没有 OOM，你应该怎么答？",
            assistant=(
                "应明确说没有日志证据，不能确认是否 OOM。"
                "只能建议检查实际日志中的 OOM、memory、killed 等证据，不能编造指标或结论。"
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
    parser = argparse.ArgumentParser(description="Build short 31B core/wiki v3 repair dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(Path(args.dataset_root).expanduser(), args.source_dataset, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
