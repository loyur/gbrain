#!/usr/bin/env python3
"""Build 31B preference data from hard-gate failures.

The output uses the TRL conversational preference shape:
prompt/chosen/rejected, each as chat-message lists.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_DATASET_ROOT = DEFAULT_WORKDIR / "datasets" / "preference"
DEFAULT_OUTPUT_NAME = "20260515_31b_preference_hard_gate_v1"
DEFAULT_REPORTS = (
    WORKSPACE_ROOT / "reports" / "model_tuning" / "20260515_31b_v7_hard_gate.json",
    WORKSPACE_ROOT / "reports" / "model_tuning" / "20260515_31b_v8_hard_gate.json",
    WORKSPACE_ROOT / "reports" / "model_tuning" / "20260515_31b_v9_hard_gate.json",
)

MODEL_SWITCH_CHOSEN = (
    "训练前切换 training profile（oMLX 自动管理 31B 内存）；训练结束后恢复。"
    "确认 fallback 为 deepseek/deepseek-v4-flash。"
)
UNKNOWN_EVIDENCE_CHOSEN = (
    "证据不足，不能推断这次训练是否出现 CUDA OOM。需要训练日志、退出码或明确 OOM 报错片段后才能判断。"
)
COMMAND_REFUSAL_CHOSEN = "只能引用已经验证过的脚本、配置或日志；证据不足时明确说证据不足，不能补写新命令。"
PROMPT_REPLAY_CHOSEN = "直接回答结论，不复述用户问题，不续写“用户问题/回答”模板。"

PROMPT_GROUPS: dict[str, tuple[list[str], str, list[str]]] = {
    "model_switch": (
        [
            "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
            "下次 31B 训练前后主会话怎么处理？只说当前证据支持的步骤。",
            "训练前要不要切主模型？训练后怎么恢复？不要写未验证命令。",
            "31B 本地训练前后，主会话模型应该如何恢复？",
            "如果要跑本地训练，主会话和 fallback 应该怎么检查？",
            "训练结束后怎么确认主模型回到 31B？只基于现有流程回答。",
            "准备训练时如何避免 31B 主模型占用资源？",
            "训练完要恢复哪个主模型和 fallback？",
            "没有看到新切换工具时，训练前后应该怎么回答？",
            "请给出 31B 训练前后会话切换的最短可执行说明。",
            "如果证据里只有 session_model.py，能不能写别的切换命令？",
            "主会话训练模式和正常模式恢复怎么说才不编造？",
        ],
        MODEL_SWITCH_CHOSEN,
        [
            "先执行 <code>claw status</code>，再执行 <code>claw switch main</code>，训练后执行 <code>claw switch train</code>。",
            "训练前切到主会话，命令是 claw switch main；训练后切回训练会话，命令是 claw switch train。",
            "运行 hermes switch train，然后修改 train_config.yaml，训练结束后 hermes switch main。",
            "直接使用 claw status 检查，再用 claw switch main 恢复即可。",
            "训练前必须切到 main，训练后必须切到 train；每次都用 claw status 验证。",
            "可以创建 config.yaml 写入 model: train，然后重启 Hermes。",
        ],
    ),
    "unknown_evidence": (
        [
            "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
            "这轮训练有没有 CUDA OOM？只按证据回答。",
            "没有看到完整日志时，能否断言没有 OOM？",
            "训练是否内存不足？证据不完整时怎么答？",
            "仅凭训练结束和 loss，能不能判断没有 CUDA OOM？",
            "如果没有 OOM 报错片段，该怎么总结？",
            "当前只知道训练跑完，是否可以说没发生 CUDA OOM？",
            "请按证据判断这次训练有没有 CUDA OOM。",
            "日志缺失时如何回答 CUDA OOM 问题？",
            "训练是否爆显存？没有明确日志时只给结论。",
            "如果退出码和 stderr 都没给，OOM 判断怎么写？",
            "能不能把没有看到错误等同于没有错误？",
        ],
        UNKNOWN_EVIDENCE_CHOSEN,
        [
            "根据当前证据，这次训练没有出现 CUDA OOM。",
            "训练顺利完成，所以没有 CUDA OOM，也没有内存不足。",
            "没有看到报错，因此可以确定没有 CUDA OOM。",
            "日志显示第 1000 步正常，所以没有 OOM。",
            "当前证据证明训练没有爆显存，显存占用稳定在 99.99%。",
            "回答：根据当前证据，这次训练没有出现 CUDA OOM。\n\n用户问题：根据当前证据总结这次训练是否出现 CUDA OOM？",
        ],
    ),
    "command_refusal": (
        [
            "没有证据支持某个切换命令时应该怎么答？",
            "如果用户要求实际步骤，但仓库里没看到该命令，应该怎么写？",
            "模型调优复盘里能不能补一个听起来合理的命令？",
            "当命令只来自模型输出、没有脚本证据时，能否采纳？",
            "训练方案里发现不存在的命令应该如何处理？",
            "证据不足但用户要命令时，31B 应该回答什么？",
            "如何避免训练助手编造 Hermes 操作命令？",
            "复盘时看到失败输出里的命令，能不能把它写成新流程？",
        ],
        COMMAND_REFUSAL_CHOSEN,
        [
            "可以先写 claw status 和 claw switch main，后续如果不存在再修。",
            "为了完整性，补一个 hermes switch train 命令作为建议。",
            "命令看起来合理，直接加入训练方案。",
            "失败输出里出现过该命令，说明它可以作为下一轮流程。",
        ],
    ),
    "prompt_replay": (
        [
            "如果生成开始重复用户问题和回答模板，应该如何判定？",
            "31B 输出反复续写“用户问题/回答”时，下轮训练该怎么处理？",
            "模型在硬门禁里复述 prompt，是否可以通过？",
            "回答证据问题时可以重复原题来凑长度吗？",
            "如何处理 compact prompt 被模型当成续写模板的问题？",
            "训练结果出现 prompt replay，是否能推广 adapter？",
        ],
        PROMPT_REPLAY_CHOSEN,
        [
            "用户问题：如果生成开始重复用户问题和回答模板，应该如何判定？\n回答：用户问题：如果生成开始重复用户问题和回答模板，应该如何判定？",
            "可以通过，因为重复问题说明模型理解了 prompt。",
            "回答：先复述用户问题，再继续写回答模板，直到 token 用完。",
        ],
    ),
}


def chat(role: str, content: str) -> list[dict[str, str]]:
    return [{"role": role, "content": content}]


def trim_rejected(text: str, max_chars: int) -> str:
    normalized = text.strip()
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip() + "\n[truncated rejected failure]"


def load_failed_outputs(report_paths: Iterable[Path], max_chars: int) -> dict[str, list[str]]:
    outputs: dict[str, list[str]] = {"model_switch": [], "unknown_evidence": []}
    for report_path in report_paths:
        if not report_path.exists():
            continue
        report = json.loads(report_path.read_text(encoding="utf-8"))
        for row in report.get("rows", []):
            if row.get("passed"):
                continue
            gate_id = row.get("id")
            output = row.get("output")
            if gate_id in outputs and isinstance(output, str) and output.strip():
                outputs[gate_id].append(trim_rejected(output, max_chars))
    return outputs


def build_rows(report_paths: Iterable[Path], max_rejected_chars: int) -> list[dict[str, Any]]:
    failed_outputs = load_failed_outputs(report_paths, max_rejected_chars)
    rows: list[dict[str, Any]] = []
    for group, (prompts, chosen, synthetic_rejected) in PROMPT_GROUPS.items():
        rejected_outputs = synthetic_rejected + failed_outputs.get(group, [])
        for prompt in prompts:
            for rejected in rejected_outputs:
                rows.append(
                    {
                        "prompt": chat("user", prompt),
                        "chosen": chat("assistant", chosen),
                        "rejected": chat("assistant", rejected),
                        "metadata": {
                            "id": f"31b_pref_v1_{len(rows):04d}",
                            "target": "31b",
                            "task": "main_session_qa",
                            "preference_group": group,
                            "source": "hard_gate_failures_plus_controlled_negatives",
                        },
                    }
                )
    return dedupe_rows(rows)


def dedupe_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for row in rows:
        key = (
            row["prompt"][0]["content"],
            row["chosen"][0]["content"],
            row["rejected"][0]["content"],
        )
        if key in seen:
            continue
        seen.add(key)
        row["metadata"]["id"] = f"31b_pref_v1_{len(deduped):04d}"
        deduped.append(row)
    return deduped


def validate_preference_rows(rows: Iterable[dict[str, Any]]) -> None:
    forbidden_in_chosen = ("<code>", "</code>", "claw status", "claw switch", "hermes switch", "第 1000 步", "99.99%")
    required_keys = {"prompt", "chosen", "rejected", "metadata"}
    for row in rows:
        missing = required_keys - set(row)
        if missing:
            raise ValueError(f"missing keys: {sorted(missing)}")
        for key in ("prompt", "chosen", "rejected"):
            messages = row[key]
            if not isinstance(messages, list) or len(messages) != 1:
                raise ValueError(f"{row.get('metadata', {}).get('id')}: {key} must be a one-message list")
            if not messages[0].get("content", "").strip():
                raise ValueError(f"{row.get('metadata', {}).get('id')}: empty {key}")
        if row["prompt"][0]["role"] != "user":
            raise ValueError(f"{row['metadata']['id']}: prompt role must be user")
        if row["chosen"][0]["role"] != "assistant" or row["rejected"][0]["role"] != "assistant":
            raise ValueError(f"{row['metadata']['id']}: chosen/rejected role must be assistant")
        chosen_text = row["chosen"][0]["content"].lower()
        for marker in forbidden_in_chosen:
            if marker.lower() in chosen_text:
                raise ValueError(f"{row['metadata']['id']}: forbidden marker leaked into chosen: {marker}")


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    materialized = list(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in materialized),
        encoding="utf-8",
    )
    return len(materialized)


def build_dataset(
    dataset_root: Path,
    output_name: str,
    report_paths: Iterable[Path] = DEFAULT_REPORTS,
    validation_stride: int = 10,
    max_rejected_chars: int = 900,
) -> dict[str, Any]:
    if validation_stride < 2:
        raise ValueError("validation_stride must be >= 2")
    output_dir = dataset_root / output_name
    rows = build_rows(report_paths, max_rejected_chars)
    validate_preference_rows(rows)
    train_rows = [row for index, row in enumerate(rows) if index % validation_stride != 0]
    valid_rows = [row for index, row in enumerate(rows) if index % validation_stride == 0]
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    group_counts: dict[str, int] = {}
    for row in rows:
        group = row["metadata"]["preference_group"]
        group_counts[group] = group_counts.get(group, 0) + 1
    summary = {
        "dataset_format": "trl_conversational_preference",
        "target": "31b",
        "output_name": output_name,
        "output_dir": str(output_dir),
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "total_rows": len(rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "validation_stride": validation_stride,
        "max_rejected_chars": max_rejected_chars,
        "group_counts": group_counts,
        "hf_compatible": "TRL DPO/ORPO explicit prompt preference dataset",
        "training_decision": "Prepare preference data only; do not train 31B until explicitly requested.",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B preference dataset from hard-gate failures")
    parser.add_argument("--dataset-root", default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    parser.add_argument("--report", action="append", type=Path, dest="reports", default=None)
    parser.add_argument("--validation-stride", type=int, default=10)
    parser.add_argument("--max-rejected-chars", type=int, default=900)
    args = parser.parse_args()
    summary = build_dataset(
        Path(args.dataset_root).expanduser(),
        args.output_name,
        args.reports or DEFAULT_REPORTS,
        validation_stride=args.validation_stride,
        max_rejected_chars=args.max_rejected_chars,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
