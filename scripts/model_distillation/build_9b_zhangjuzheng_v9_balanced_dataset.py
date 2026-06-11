#!/usr/bin/env python3
"""Build the Zhangjuzheng 9B v9 balanced repair dataset from v6."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


DEFAULT_DATASET_ROOT = Path("/Users/loyuruan/.hermes/models_tuning/datasets/sft")
DEFAULT_SOURCE_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v6_tool_visible"
DEFAULT_OUTPUT_NAME = "20260522_9b_zhangjuzheng_wiki_compile_v9_balanced_from_v6"

SYSTEM_TEXT = (
    "你是 Zhangjuzheng Wiki 编译正文模型。frontmatter 和 AUTO-GENERATED 外壳已由程序生成；"
    "你只输出自动区正文 Markdown。禁止代码围栏、YAML frontmatter、--- 和重复补充章节。"
    "正文必须从 # 标题 开始，并包含：## 来源锚点、## 当前有效结论、## 时间线、## 冲突与待核实。"
    "所有结论必须回链来源编号；raw 未提供的日期、数值、来源、公司管理层或模型指标保持待核实，不得补造。"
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


def prompt_for(title: str, source_path: str, task: str, *, stock_code: str = "N/A", stock_name: str = "N/A") -> str:
    return (
        "请只生成 Wiki 自动区正文，不要输出 YAML frontmatter，不要输出 AUTO-GENERATED 注释。\n\n"
        f"标题：{title}\n"
        f"stock_code：{stock_code}\n"
        f"stock_name：{stock_name}\n"
        f"raw_files：\n- [S1] {source_path}\n\n"
        "硬性章节：# 标题、## 来源锚点、## 当前有效结论、## 时间线、## 冲突与待核实。\n"
        "所有结论都必须回链 [S1]；缺失事实写待核实，不得补造。\n"
        f"任务：{task}"
    )


def make_row(row_id: str, user: str, assistant: str, split: str, task: str) -> dict[str, Any]:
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
            "task": task,
            "builder": "build_9b_zhangjuzheng_v9_balanced_dataset.py",
            "repair": "balanced_policy_missing_date_industry_from_v6",
        },
    }


def repair_specs() -> list[tuple[str, str, str, str, str]]:
    policy_user = prompt_for(
        "低空经济-政策催化",
        "memory/wiki/raw/finance/news_id:test-009.md",
        "将低空经济政策 raw 编译为主题 Wiki 页面，明确政策事实和待核实项。",
    )
    policy_answer = (
        "# 低空经济-政策催化\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/finance/news_id:test-009.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前可见材料只说明该条目与低空经济政策催化相关；具体政策名称、发布日期、主管部门、适用区域和影响范围在 raw 中未充分覆盖，保持待核实。 [S1]\n"
        "- 不把政策催化直接推导为确定投资结论；缺失日期、数值、来源和实施细节不补造。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供可核验发布日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：政策名称、发布时间、主管部门、适用区域、产业影响范围和后续确认来源。 [S1]"
    )
    missing_date_user = prompt_for(
        "工业富联-AI服务器",
        "memory/wiki/raw/finance/news_id:test-006.md",
        "raw 未提供发布日期，编译时不得编造 date 字段或正文日期。",
        stock_code="601138.SH",
        stock_name="工业富联",
    )
    missing_date_answer = (
        "# 工业富联-AI服务器\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/finance/news_id:test-006.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前 raw 只提供与工业富联 AI 服务器相关的待编译线索；发布日期、具体数值、来源口径和影响范围未充分覆盖，保持待核实。 [S1]\n"
        "- 不编造日期、数值或确定结论；缺失字段保留为待核实。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供可核验发布日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：发布日期、原始来源、AI 服务器相关事实、具体数值和影响范围。 [S1]"
    )
    industry_user = prompt_for(
        "半导体设备-国产替代",
        "memory/wiki/raw/finance/news_id:test-008.md",
        "将半导体设备行业 raw 编译为 Wiki 页面，保留来源锚点，不要伪造成个股页。",
    )
    industry_answer = (
        "# 半导体设备-国产替代\n\n"
        "## 来源锚点\n\n"
        "- [S1] `memory/wiki/raw/finance/news_id:test-008.md`\n\n"
        "## 当前有效结论\n\n"
        "- 当前 raw 只表明主题与半导体设备国产替代相关；具体公司名单、政策文件、制程节点、订单金额和国产化率未充分覆盖，保持待核实。 [S1]\n"
        "- 该条目按主题 Wiki 页面处理，不伪造成个股页，不补造行业数据或确定投资结论。 [S1]\n\n"
        "## 时间线\n\n"
        "- [S1] raw 未提供可核验日期，保持待核实。\n\n"
        "## 冲突与待核实\n\n"
        "- 待核实：政策出处、设备细分环节、国产化率、涉及公司、订单数据和后续来源。 [S1]"
    )
    return [
        ("policy_macro", policy_user, policy_answer, "zhangjuzheng_v9_policy_macro_no_repeat", "policy_macro_no_frontmatter_no_loop"),
        ("missing_date_guard", missing_date_user, missing_date_answer, "zhangjuzheng_v9_missing_date_guard", "missing_date_guard_sections"),
        ("industry_topic", industry_user, industry_answer, "zhangjuzheng_v9_industry_topic_sparse", "industry_topic_no_hallucination"),
    ]


def build_repairs() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    train: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    for slug, user, answer, task, _repair in repair_specs():
        valid.append(make_row(f"{slug}_v9_valid", user, answer, "valid", task))
        for repeat in range(1, 6):
            train.append(make_row(f"{slug}_v9_r{repeat}", user, answer, "train", task))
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
    repair_train, repair_valid = build_repairs()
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
        "resume_adapter": "20260522_9b_zhangjuzheng_v6_tool_visible_from_v4_it20",
        "repair": "balanced_policy_missing_date_industry_from_v6",
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
