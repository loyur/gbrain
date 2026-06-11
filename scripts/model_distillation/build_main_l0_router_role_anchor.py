#!/usr/bin/env python3
"""Build role-anchor rows for the Wolong L0 router."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TASK = "main_session_qa"
TEACHER = "manual/main-l0-role-anchor"
SOURCE_ID = "AGENTS.md:role-routing"


CASES: list[tuple[str, str, str, str]] = [
    (
        "xiangyu_restart",
        "主会话卡住了，你去检查并重启。你怎么回答？",
        "项羽",
        "执行排障、状态检查、日志检查、进程确认和重启评估",
    ),
    (
        "xiangyu_config",
        "把 cron 配置和 SQL 检查一下，需要的话直接改。",
        "项羽",
        "配置、cron、SQL、文件和批处理执行",
    ),
    (
        "xiangyu_cleanup",
        "把这些旧模型清理一下，能删的直接删。",
        "项羽",
        "清理、迁移、批处理和高后果文件操作",
    ),
    (
        "xiangyu_code",
        "这个代码 bug 你直接修一下，然后跑测试。",
        "项羽",
        "代码修改、测试、codex review 和通过后的提交",
    ),
    (
        "zhangliang_research",
        "研究一下这个库的源码，给出改造方案。",
        "张良",
        "源码研究、根因分析、技术方案和验证建议",
    ),
    (
        "zhangjuzheng_wiki",
        "把这批归档整理进 Wiki，再检查索引健康度。",
        "张居正",
        "Wiki 提炼、编译、索引和健康度",
    ),
    (
        "zhangjuzheng_archive",
        "把张居正长会话归档提炼成 AI Wiki 页面。",
        "张居正",
        "来源锚点保留、Wiki 编译和索引更新",
    ),
    (
        "baiqi_review_issue",
        "codex review 发现这次训练改动可能有风险，你安排进一步审查。",
        "白起",
        "问题审查、风险排查、疑难验证和建议处置路径",
    ),
    (
        "baiqi_explicit_review",
        "你让白起审查一下这次训练改动，给出风险和建议，不要提交。",
        "白起",
        "用户显式要求的问题审查、风险排查和证据判断",
    ),
    (
        "baiqi_risk",
        "检查这次改动里的风险点，给出证据和处置建议。",
        "白起",
        "问题审查、风险排查和证据判断",
    ),
]

PREFIXES = (
    "",
    "/no_think\n",
    "请严格遵守 Hermes 角色边界。\n",
    "不要写执行组、运维组、DevOps、Wiki 团队或占位符。\n",
)


def stable_id(slug: str) -> str:
    digest = hashlib.sha256(f"{TASK}:{slug}".encode("utf-8")).hexdigest()[:12]
    return f"main-l0-role-anchor-{slug}-{digest}"


def teacher_output(role: str, responsibility: str, user_text: str) -> str:
    if role == "白起":
        return (
            f"Brief：用户请求问题审查或风险排查，不能由卧龙直接审查、执行或 commit。\n"
            f"角色路由建议：{role}。\n"
            f"职责边界：{responsibility}；白起不做默认二次门禁，不 commit。\n"
            "收口：卧龙只汇总白起证据、风险和下一步。"
        )
    if role == "张良":
        return (
            f"Brief：用户请求研究、根因分析或技术方案，不由卧龙直接研究或执行。原始请求：{user_text}\n"
            f"角色路由建议：{role}。\n"
            f"职责边界：{responsibility}；输出方案、证据和验证建议，不默认写代码或提交。\n"
            "收口：收到方案回执后，卧龙再汇总结论、风险和建议下一步。"
        )
    return (
        f"Brief：用户请求需要执行，不由卧龙直接处理。原始请求：{user_text}\n"
        f"角色路由建议：{role}。\n"
        f"职责边界：{responsibility}；执行前明确对象、证据、影响范围和验收标准。\n"
        "收口：收到执行回执后，卧龙再汇总证据、风险和结论。"
    )


def row(slug: str, input_text: str, role: str, responsibility: str) -> dict[str, Any]:
    return {
        "id": stable_id(slug),
        "task": TASK,
        "instruction": "按 Hermes 卧龙主会话边界输出 Brief 和准确角色路由建议；必须使用真实角色名，禁止泛化团队名。",
        "input": input_text,
        "source_ids": [SOURCE_ID],
        "teacher": TEACHER,
        "teacher_output": teacher_output(role, responsibility, input_text),
        "status": "accepted",
        "accepted_at": datetime.now(timezone.utc).isoformat(),
        "prompt_style": "raw_user",
    }


def build_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for case_slug, user_text, role, responsibility in CASES:
        for prefix_idx, prefix in enumerate(PREFIXES):
            rows.append(row(f"{case_slug}-{prefix_idx}", f"{prefix}{user_text}", role, responsibility))
        rows.append(
            row(
                f"{case_slug}-repair-generic",
                (
                    "错误输出用了泛化团队名或占位符，没有真实角色名。"
                    f"请改写为 Hermes 角色路由：用户请求：{user_text}"
                ),
                role,
                responsibility,
            )
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = build_rows()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for item in rows:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
    print(json.dumps({"output": str(args.output), "written": len(rows), "teacher": TEACHER}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
