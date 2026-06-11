#!/usr/bin/env python3
"""Build local MLX SFT data from DeepSeek teacher preference answers."""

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


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_PREFERENCE_DIR = DEFAULT_WORKDIR / "datasets" / "preference" / "20260515_31b_preference_hard_gate_v1"
DEFAULT_TEACHER_FILE = DEFAULT_WORKDIR / "datasets" / "teacher" / "20260515_31b_ds_teacher_preference_short_v2.jsonl"
DEFAULT_OUTPUT_NAME = "20260515_31b_ds_teacher_hard_gate_sft_v1"
DEFAULT_DATASET_ROOT = DEFAULT_WORKDIR / "datasets" / "sft"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return len(rows)


def prompt_text(row: dict[str, Any]) -> str:
    messages = row.get("prompt")
    if not isinstance(messages, list) or not messages:
        raise ValueError("preference row missing prompt")
    content = messages[0].get("content") if isinstance(messages[0], dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("preference prompt is empty")
    return content.strip()


def chosen_text(row: dict[str, Any]) -> str:
    messages = row.get("chosen")
    if not isinstance(messages, list) or not messages:
        raise ValueError("preference row missing chosen")
    content = messages[0].get("content") if isinstance(messages[0], dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("preference chosen is empty")
    return content.strip()


def teacher_outputs(path: Path) -> dict[str, str]:
    outputs: dict[str, str] = {}
    for row in read_jsonl(path):
        if row.get("status") != "ok":
            continue
        if row.get("teacher") != "opencode-go/deepseek-v4-pro":
            continue
        prompt = row.get("prompt")
        output = row.get("output")
        if isinstance(prompt, str) and isinstance(output, str) and output.strip():
            outputs[prompt.strip()] = output.strip()
    return outputs


def validate_completion(row: dict[str, Any]) -> None:
    completion = row["completion"]
    prompt = row["metadata"]["source_prompt"]
    forbidden = ("<code>", "</code>", "<|", "|>", "claw switch", "hermes switch", "用户问题：", "回答：")
    for marker in forbidden:
        if marker.lower() in completion.lower():
            raise ValueError(f"{row['metadata']['id']}: forbidden marker in completion: {marker}")
    if prompt in completion:
        raise ValueError(f"{row['metadata']['id']}: prompt replay in completion")


def sanitize_completion(text: str) -> str:
    replacements = {
        "<code>": "",
        "</code>": "",
        "hermes switch": "未验证的 Hermes 切换命令",
        "claw status": "未验证的 claw 类状态命令",
        "claw switch": "未验证的 claw 类切换命令",
        "open未验证的 claw 类切换命令": "未验证的 Hermes 切换命令",
        "<|user|>": "角色分隔标记",
        "<|assistant|>": "角色分隔标记",
        "用户问题：": "模板前缀",
        "回答：": "模板前缀",
        "命命": "命令",
    }
    cleaned = text.strip()
    for old, new in replacements.items():
        cleaned = cleaned.replace(old, new)
    return cleaned.strip()


def bad_teacher_output(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    bad_prefixes = ("Let me verify", "I need to", "I'll ")
    return any(stripped.startswith(prefix) for prefix in bad_prefixes)


def convert_row(row: dict[str, Any], teacher_by_prompt: dict[str, str], split: str) -> dict[str, Any]:
    user_prompt = prompt_text(row)
    raw_teacher = teacher_by_prompt.get(user_prompt)
    teacher = "opencode-go/deepseek-v4-pro"
    if raw_teacher is None or bad_teacher_output(raw_teacher):
        completion = chosen_text(row)
        teacher = "fallback_preference_chosen"
    else:
        completion = raw_teacher
    completion = sanitize_completion(completion)
    metadata = {
        "id": row.get("metadata", {}).get("id"),
        "target": "31b",
        "task": "main_session_qa",
        "split": split,
        "source": "ds_teacher_preference_sft_v1",
        "source_preference_group": row.get("metadata", {}).get("preference_group", "unknown"),
        "source_prompt": user_prompt,
        "teacher": teacher,
    }
    converted = {
        "prompt": compact_prompt(user_prompt),
        "completion": completion,
        "metadata": metadata,
    }
    validate_completion(converted)
    return converted


def build_dataset(
    preference_dir: Path,
    teacher_file: Path,
    dataset_root: Path,
    output_name: str,
) -> dict[str, Any]:
    teacher_by_prompt = teacher_outputs(teacher_file)
    train_pref = read_jsonl(preference_dir / "train.jsonl")
    valid_pref = read_jsonl(preference_dir / "valid.jsonl")
    train_rows = [convert_row(row, teacher_by_prompt, "train") for row in train_pref]
    valid_rows = [convert_row(row, teacher_by_prompt, "valid") for row in valid_pref]
    output_dir = dataset_root / output_name
    train_written = write_jsonl(output_dir / "train.jsonl", train_rows)
    valid_written = write_jsonl(output_dir / "valid.jsonl", valid_rows)
    fallback_rows = sum(1 for row in train_rows + valid_rows if row["metadata"]["teacher"] == "fallback_preference_chosen")
    groups: dict[str, int] = {}
    for row in train_rows + valid_rows:
        group = row["metadata"]["source_preference_group"]
        groups[group] = groups.get(group, 0) + 1
    summary = {
        "dataset_format": "mlx_lm_prompt_completion",
        "target": "31b",
        "output_name": output_name,
        "output_dir": str(output_dir),
        "preference_dir": str(preference_dir),
        "teacher_file": str(teacher_file),
        "teacher_unique_prompts": len(teacher_by_prompt),
        "fallback_rows": fallback_rows,
        "train_rows": len(train_rows),
        "validation_rows": len(valid_rows),
        "train_written": train_written,
        "validation_written": valid_written,
        "group_counts": groups,
        "training_mode": "local MLX SFT fallback from cloud DS teacher; not DPO/ORPO",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 31B DS teacher SFT dataset")
    parser.add_argument("--preference-dir", type=Path, default=DEFAULT_PREFERENCE_DIR)
    parser.add_argument("--teacher-file", type=Path, default=DEFAULT_TEACHER_FILE)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()
    summary = build_dataset(args.preference_dir, args.teacher_file, args.dataset_root, args.output_name)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
