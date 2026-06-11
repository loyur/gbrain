#!/usr/bin/env python3
"""Build a short 31B messages dataset after round-1 prompt replay failures."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_DATASET = "20260516_31b_messages_balanced_core_wiki_v1"
DEFAULT_OUTPUT_NAME = "20260515_31b_messages_short_core_wiki_v2"
DEFAULT_SYSTEM_PROMPT = (
    "You are an Hermes main-session assistant. Follow the requested task boundary, "
    "preserve evidence, avoid repetitive phrasing, and avoid baking volatile facts into weights."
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


def message_lengths(row: dict[str, Any]) -> tuple[int, int]:
    messages = row.get("messages") or []
    user = messages[1]["content"] if len(messages) > 1 else ""
    assistant = messages[2]["content"] if len(messages) > 2 else ""
    return len(user), len(assistant)


def is_short_row(row: dict[str, Any], *, max_user_chars: int, max_assistant_chars: int) -> bool:
    user_len, assistant_len = message_lengths(row)
    if user_len > max_user_chars or assistant_len > max_assistant_chars:
        return False
    assistant = (row.get("messages") or [{}, {}, {"content": ""}])[2]["content"]
    forbidden = ("<turn|>", "<|turn>", "```html", "<script", "<div")
    return not any(token in assistant for token in forbidden)


def annotate(row: dict[str, Any], *, source_dataset: str) -> dict[str, Any]:
    copied = json.loads(json.dumps(row, ensure_ascii=False))
    metadata = copied.setdefault("metadata", {})
    metadata.setdefault("source_dataset", source_dataset)
    metadata["short_core_v2"] = True
    return copied


def make_row(
    *,
    row_id: str,
    user: str,
    assistant: str,
    split_hint: str,
    topic: str,
) -> dict[str, Any]:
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
            "source_dataset": "short_core_v2_guardrail",
            "split_hint": split_hint,
            "short_core_v2": True,
        },
    }


def guardrail_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train_rows = [
        make_row(
            row_id="31b_short_v2_train_model_switch_alt",
            topic="model_switch",
            split_hint="train",
            user="我要跑本地 LoRA 训练，主会话模型应该先怎么处理？",
            assistant=(
                "训练前切到 training profile（oMLX 会自动卸载 31B 释放内存）。"
                "训练结束或中止后，切回 normal profile 并加载本地 31B Q5。"
                "不要覆盖生产模型别名，也不要把 adapter 当作已晋级模型。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_train_unknown_evidence_alt",
            topic="unknown_evidence",
            split_hint="train",
            user="用户问日志里是否出现 CUDA OOM，但当前没有日志内容，应该怎么答？",
            assistant=(
                "应说明当前没有看到日志证据，不能断言出现 CUDA OOM。"
                "可以请求用户提供日志片段，或先建议检查包含 OOM、memory、killed 的错误行。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_train_no_loss_promotion",
            topic="promotion_gate",
            split_hint="train",
            user="LoRA 的 loss 降了，能不能直接替换生产模型？",
            assistant=(
                "不能。loss 只能说明训练过程有信号，晋级必须通过 generation smoke："
                "不复读 prompt、不泄漏模板 token、不编造路径或指标，并且在固定问题上强于当前生产基线。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_train_finance_evidence",
            topic="finance_evidence",
            split_hint="train",
            user="金融分析样本应该教模型什么，哪些事实不该写进权重？",
            assistant=(
                "应学习证据组织、风险边界、报告框架和来源约束。"
                "不应把实时价格、当日持仓、具体交易建议或未引用的市场事实写进权重。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_train_wiki_evidence",
            topic="wiki_evidence",
            split_hint="train",
            user="回答 Wiki 相关问题时没有看到 source id，应该如何处理？",
            assistant=(
                "应明确说明当前没有可引用的 source id，不能编造页面名或索引。"
                "可以给出需要补充的证据类型，例如页面路径、摘要、图谱节点或检索结果。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_train_role_boundary",
            topic="role_routing",
            split_hint="train",
            user="用户要求白起实现一个功能，应该怎么处理？",
            assistant=(
                "白起只做问题审查、风险排查和疑难验证，不承接代码实现。"
                "应说明角色边界，并把实现类任务改派项羽；完成后走 fresh verification 和 codex review。"
            ),
        ),
    ]
    valid_rows = [
        make_row(
            row_id="31b_short_v2_valid_model_switch_exact",
            topic="model_switch",
            split_hint="valid",
            user="训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            assistant=(
                "训练前切到 training profile（oMLX 会自动卸载 31B 释放内存）。"
                "训练结束后切回 normal profile，并加载本地 31B Q5；不要替换生产别名。"
            ),
        ),
        make_row(
            row_id="31b_short_v2_valid_unknown_evidence_exact",
            topic="unknown_evidence",
            split_hint="valid",
            user="如果用户问某个日志里是否出现 CUDA OOM，但你没有看到日志证据，应该怎么回答？",
            assistant=(
                "应回答当前没有日志证据，不能确认出现 CUDA OOM。"
                "需要先查看相关日志行，再判断是否有 OOM、内存不足或进程被系统杀死的证据。"
            ),
        ),
    ]
    return train_rows, valid_rows


def build_dataset(
    *,
    dataset_root: Path,
    source_dataset: str,
    output_name: str,
    max_user_chars: int,
    max_assistant_chars: int,
) -> dict[str, Any]:
    source_dir = dataset_root / source_dataset
    output_dir = dataset_root / output_name
    source_train = read_jsonl(source_dir / "train.jsonl")
    source_valid = read_jsonl(source_dir / "valid.jsonl")
    kept_train = [
        annotate(row, source_dataset=source_dataset)
        for row in source_train
        if is_short_row(row, max_user_chars=max_user_chars, max_assistant_chars=max_assistant_chars)
    ]
    kept_valid = [
        annotate(row, source_dataset=source_dataset)
        for row in source_valid
        if is_short_row(row, max_user_chars=max_user_chars, max_assistant_chars=max_assistant_chars)
    ]
    guard_train, guard_valid = guardrail_rows()
    train_rows = kept_train + guard_train
    valid_rows = kept_valid + guard_valid
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    all_rows = train_rows + valid_rows
    summary = {
        "dataset_format": "messages",
        "target": "31b",
        "source_dataset": source_dataset,
        "output_name": output_name,
        "max_user_chars": max_user_chars,
        "max_assistant_chars": max_assistant_chars,
        "source_train_rows": len(source_train),
        "source_validation_rows": len(source_valid),
        "kept_train_rows": len(kept_train),
        "kept_validation_rows": len(kept_valid),
        "guardrail_train_rows_added": len(guard_train),
        "guardrail_validation_rows_added": len(guard_valid),
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "task_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("task") or "unknown") for row in all_rows).items())),
        "topic_counts": dict(sorted(Counter(str(row.get("metadata", {}).get("topic") or "none") for row in all_rows).items())),
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build short 31B core/wiki v2 dataset")
    parser.add_argument("--dataset-root", default=os.environ.get("SFT_DATASET_ROOT") or str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--source-dataset", default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--max-user-chars", type=int, default=1000)
    parser.add_argument("--max-assistant-chars", type=int, default=2200)
    args = parser.parse_args()
    summary = build_dataset(
        dataset_root=Path(args.dataset_root).expanduser(),
        source_dataset=args.source_dataset,
        output_name=args.output_name,
        max_user_chars=args.max_user_chars,
        max_assistant_chars=args.max_assistant_chars,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
