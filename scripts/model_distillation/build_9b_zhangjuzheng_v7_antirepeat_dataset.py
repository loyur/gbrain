#!/usr/bin/env python3
"""Add sparse-policy anti-repeat rows to the Zhangjuzheng 9B v6 dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v6_tool_visible"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v7_antirepeat_visible"

SYSTEM_TEXT = (
    "你是 Zhangjuzheng Wiki 编译正文模型。frontmatter 和 AUTO-GENERATED 外壳已由程序生成；"
    "你只输出自动区正文 Markdown。禁止代码围栏，禁止 YAML frontmatter，禁止输出 ---，"
    "禁止重复 raw 未覆盖模板。正文必须从 # 标题 开始并包含四个固定章节。"
)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def make_row(row_id: str, user: str, assistant: str, split: str) -> dict[str, Any]:
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_TEXT},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ],
        "metadata": {
            "id": row_id,
            "split": split,
            "target": "9b-zhangjuzheng",
            "task": "zhangjuzheng_wiki_body_antirepeat",
            "builder": "build_9b_zhangjuzheng_v7_antirepeat_dataset.py",
            "repair": "no_frontmatter_delimiter_no_sparse_policy_loop",
        },
    }


def policy_prompt(title: str, source_path: str, task: str) -> str:
    return (
        "请只生成 Wiki 自动区正文，不要输出 YAML frontmatter，不要输出 AUTO-GENERATED 注释。\n\n"
        f"标题：{title}\n"
        "stock_code：N/A\n"
        "stock_name：N/A\n"
        f"raw_files：\n- [S1] {source_path}\n\n"
        "硬性章节：# 标题、## 来源锚点、## 当前有效结论、## 时间线、## 冲突与待核实。\n"
        "所有结论都必须回链 [S1]；缺失事实写待核实，不得补造。\n"
        f"任务：{task}"
    )


def repair_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    policy_user = policy_prompt(
        "低空经济-政策催化",
        "memory/wiki/raw/finance/news_id:test-009.md",
        "将低空经济政策 raw 编译为主题 Wiki 页面，明确政策事实和待核实项。",
    )
    policy_answer = (
        "# 低空经济-政策催化\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/finance/news_id:test-009.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前可见材料只说明该条目与低空经济政策催化相关；具体政策名称、发布日期、主管部门和影响范围在 raw 中未充分覆盖，保持待核实。 [S1]\n"
        "- 不把政策催化直接推导为确定投资结论；缺失的日期、数值和来源不补造。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供可核验日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：政策名称、发布时间、适用区域、产业影响范围和后续跟踪来源。 [S1]"
    )
    sparse_user = policy_prompt(
        "模型训练复盘-证据不足",
        "memory/wiki/raw/ai/news_id:test-010.md",
        "raw 没有模型名称和指标，编译时不得编造模型名、loss、准确率或 OOM。",
    )
    sparse_answer = (
        "# 模型训练复盘-证据不足\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/ai/news_id:test-010.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前 raw 未提供可核验的模型名称、训练指标、loss、准确率或 OOM 结论，因此这些字段保持缺失或待核实。 [S1]\n"
        "- 只能记录“证据不足”这一状态，不补造训练结果。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供明确日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：模型名称、训练轮次、指标、失败原因和原始日志路径。 [S1]"
    )
    train: list[dict[str, Any]] = []
    for repeat in range(1, 9):
        train.append(make_row(f"policy_macro_antirepeat_r{repeat}", policy_user, policy_answer, "train"))
        train.append(make_row(f"sparse_ai_antirepeat_r{repeat}", sparse_user, sparse_answer, "train"))
    valid = [
        make_row("policy_macro_antirepeat_valid", policy_user, policy_answer, "valid"),
        make_row("sparse_ai_antirepeat_valid", sparse_user, sparse_answer, "valid"),
    ]
    return train, valid


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET_ROOT)
    parser.add_argument("--source-name", default=DEFAULT_SOURCE_NAME)
    parser.add_argument("--output-name", default=DEFAULT_OUTPUT_NAME)
    args = parser.parse_args()

    source_dir = args.dataset_root / args.source_name
    output_dir = args.dataset_root / args.output_name
    base_train = read_jsonl(source_dir / "train.jsonl")
    base_valid = read_jsonl(source_dir / "valid.jsonl")
    repair_train, repair_valid = repair_rows()
    train = base_train + repair_train
    valid = base_valid + repair_valid
    write_jsonl(output_dir / "train.jsonl", train)
    write_jsonl(output_dir / "valid.jsonl", valid)
    summary = {
        "dataset": args.output_name,
        "source_dataset": args.source_name,
        "train_rows": len(train),
        "valid_rows": len(valid),
        "repair_train_rows_added": len(repair_train),
        "repair_valid_rows_added": len(repair_valid),
        "repair": "no_frontmatter_delimiter_no_sparse_policy_loop",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
