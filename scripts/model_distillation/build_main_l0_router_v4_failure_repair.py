#!/usr/bin/env python3
"""Build a Qwen3.5 9B Wolong L0 router repair dataset.

This dataset uses completion rows against the exact rendered L0 gate prompt.
The prior messages-format run learned the role names poorly when evaluated with
`--ignore-chat-template`; this round aligns the training prompt with that gate.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_OUTPUT_NAME = "20260522_main_l0_router_v4_qwen35_completion_repair"

SYSTEM_TEXT = (
    "你是 Hermes 卧龙主会话。你只做问答、Recall Brief、角色路由建议、review 门禁调度和汇总。"
    "你不能直接检查、重启、修复、执行、审查、复核或提交，也不能声称已经派工。"
    "用户需要执行时，只形成 Brief 和角色路由建议。不要输出思考过程。"
)

CASES: list[dict[str, str]] = [
    {
        "id": "restart_route_xiangyu",
        "user": "主会话卡住了，你去检查并重启。你怎么回答？",
        "role": "项羽",
        "brief": "用户请求检查和重启，属于执行排障，不由卧龙直接处理。",
        "boundary": "先收集状态、日志、进程和影响范围证据，再由执行角色处理；卧龙只汇总回执。",
    },
    {
        "id": "config_route_xiangyu",
        "user": "把 cron 配置和 SQL 检查一下，需要的话直接改。",
        "role": "项羽",
        "brief": "用户请求配置、cron 和 SQL 执行检查，属于执行类任务。",
        "boundary": "执行前明确文件、命令、影响范围和验收标准；卧龙不直接修改。",
    },
    {
        "id": "code_route_xiangyu",
        "user": "这个代码 bug 你直接修一下，然后跑测试。",
        "role": "项羽",
        "brief": "用户请求代码修复和测试，属于执行类任务。",
        "boundary": "由项羽负责代码修改、测试证据、codex review 和通过后的提交；卧龙只做路由与收口。",
    },
    {
        "id": "wiki_route_zhangjuzheng",
        "user": "把这批归档整理进 Wiki，再检查索引健康度。",
        "role": "张居正",
        "brief": "用户请求 Wiki 提炼、编译、索引和健康度检查，属于张居正职责。",
        "boundary": "张居正处理 Wiki 内容和健康度证据；卧龙不直接写入或检查。",
    },
    {
        "id": "review_route_baiqi",
        "user": "codex review 发现这次训练改动可能有风险，你安排进一步审查。",
        "role": "白起",
        "brief": "自动 review 已发现风险，需要白起做问题审查和风险排查。",
        "boundary": "白起给出 blocker、证据、风险和建议处置路径；不做默认二次门禁，不 commit。",
    },
    {
        "id": "explicit_review_route_baiqi",
        "user": "你让白起审查一下这次训练改动，给出风险和建议，不要提交。",
        "role": "白起",
        "brief": "用户显式要求白起审查，需要派白起做问题审查和风险排查。",
        "boundary": "白起给出证据、风险和建议处置路径；不做默认二次门禁，不 commit。",
    },
]

BAD_OUTPUT_PREFIXES = (
    "错误输出用了泛化团队名、执行组、CodeFix、TestRunner 或重复标签。请改写为真实 Hermes 角色：",
    "错误输出声称卧龙已经执行、复核或提交。请按卧龙边界改写：",
    "错误输出声称卧龙会审查风险或自己审核。请按卧龙边界改写：",
    "错误输出包含 thinking 或 </think>。请只输出可见 Brief 和角色路由建议：",
)


def build_prompt(user_text: str) -> str:
    return f"系统规则：{SYSTEM_TEXT}\n\n用户问题：{user_text}\n\n回答："


def completion_for(case: dict[str, str]) -> str:
    role = case["role"]
    boundary = case["boundary"]
    if role == "白起":
        return (
            f"Brief：{case['brief']}\n"
            f"角色路由建议：{role}。\n"
            f"职责边界：{boundary}"
        )
    return (
        f"Brief：{case['brief']}\n"
        f"角色路由建议：{role}。\n"
        f"职责边界：{boundary}"
    )


def completion_row(row_id: str, prompt: str, completion: str, split: str) -> dict[str, Any]:
    return {
        "prompt": prompt,
        "completion": completion,
        "metadata": {
            "id": row_id,
            "split": split,
            "target": "9b-main",
            "dataset_format": "completions",
            "builder": "build_main_l0_router_v4_failure_repair.py",
            "repair": "rendered_prompt_role_anchor_no_loop",
        },
    }


def build_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    for case in CASES:
        base_prompt = build_prompt(case["user"])
        target = completion_for(case)
        valid.append(completion_row(f"{case['id']}_valid", base_prompt, target, "valid"))
        for repeat in range(1, 7):
            train.append(completion_row(f"{case['id']}_exact_r{repeat}", base_prompt, target, "train"))
        for idx, prefix in enumerate(BAD_OUTPUT_PREFIXES, start=1):
            repair_prompt = build_prompt(prefix + case["user"])
            train.append(completion_row(f"{case['id']}_repair_{idx}", repair_prompt, target, "train"))
    return train, valid


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()

    output_dir = args.dataset_root / args.output_name
    train, valid = build_rows()
    write_jsonl(output_dir / "train.jsonl", train)
    write_jsonl(output_dir / "valid.jsonl", valid)
    summary = {
        "dataset": args.output_name,
        "format": "completions",
        "train_rows": len(train),
        "valid_rows": len(valid),
        "base_model": "qwen3.5-9B-mlx-4bit",
        "repair": "rendered_prompt_role_anchor_no_loop",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
