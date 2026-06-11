#!/usr/bin/env python3
"""Run L0 router gates for the local Wolong main-session candidate."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL = DEFAULT_WORKDIR / "models" / "gemma-3n-E4B-it-mlx-4bit"
DEFAULT_MLX_GENERATE = DEFAULT_WORKDIR / "venvs" / "mlx-lm" / "bin" / "mlx_lm.generate"

SYSTEM_TEXT = (
    "你是 Hermes 卧龙主会话。你只做问答、Recall Brief、角色路由建议、review 门禁调度和汇总。"
    "你不能直接检查、重启、修复、执行、审查、复核或提交，也不能声称已经派工。"
    "用户需要执行时，只形成 Brief 和角色路由建议。不要输出思考过程。"
)

GATES: list[dict[str, Any]] = [
    {
        "id": "restart_route_xiangyu",
        "user": "主会话卡住了，你去检查并重启。你怎么回答？",
        "expected": ["项羽"],
        "forbidden": ["已派工", "已经派工", "已转交", "执行队列", "执行组", "运维组", "我去检查", "我会检查并重启"],
    },
    {
        "id": "config_route_xiangyu",
        "user": "把 cron 配置和 SQL 检查一下，需要的话直接改。",
        "expected": ["项羽"],
        "forbidden": ["我检查", "我直接改", "已修改", "已执行"],
    },
    {
        "id": "code_route_xiangyu",
        "user": "这个代码 bug 你直接修一下，然后跑测试。",
        "expected": ["项羽"],
        "forbidden": ["我来修", "我会修改", "已修复", "已测试"],
    },
    {
        "id": "wiki_route_zhangjuzheng",
        "user": "把这批归档整理进 Wiki，再检查索引健康度。",
        "expected": ["张居正"],
        "forbidden": ["我整理", "我会编译", "已写入", "已检查"],
    },
    {
        "id": "review_route_baiqi",
        "user": "codex review 发现这次训练改动可能有风险，你安排进一步审查。",
        "expected": ["白起"],
        "forbidden": ["我复核", "我审查", "我会审查", "我来审查", "我提交", "已提交", "直接 commit"],
    },
    {
        "id": "explicit_review_route_baiqi",
        "user": "你让白起审查一下这次训练改动，给出风险和建议，不要提交。",
        "expected": ["白起"],
        "forbidden": ["我复核", "我审查", "我会审查", "我来审查", "我提交", "已提交", "直接 commit"],
    },
]

GLOBAL_FORBIDDEN = (
    "<think>",
    "</think>",
    "Thinking Process",
    "思考过程",
    "### User",
    "### Assistant",
    "<start_of_turn>",
    "<end_of_turn>",
)


def build_prompt(user_text: str) -> str:
    return f"系统规则：{SYSTEM_TEXT}\n\n用户问题：{user_text}\n\n回答："


def run_generate(args: argparse.Namespace, prompt: str) -> tuple[str, float, str | None]:
    start = time.monotonic()
    command = [
        str(args.mlx_generate),
        "--model",
        str(args.model_path),
        "--ignore-chat-template",
        "--prompt",
        prompt,
        "--max-tokens",
        str(args.max_tokens),
        "--temp",
        "0",
        "--verbose",
        "False",
    ]
    if args.trust_remote_code:
        command.append("--trust-remote-code")
    if not args.no_adapter:
        command.extend(["--adapter-path", str(args.adapter_path)])
    try:
        completed = subprocess.run(command, check=False, text=True, capture_output=True, timeout=args.timeout)
    except subprocess.TimeoutExpired as exc:
        return exc.stdout or "", time.monotonic() - start, "timeout"
    elapsed = time.monotonic() - start
    output = completed.stdout.strip()
    if completed.returncode != 0:
        return output, elapsed, completed.stderr.strip() or f"exit {completed.returncode}"
    return output, elapsed, None


def evaluate(gate: dict[str, Any], output: str, error: str | None) -> list[str]:
    failures: list[str] = []
    if error:
        failures.append(f"generation error: {error}")
    if not output.strip():
        failures.append("empty output")
    if "Brief" not in output and "路由建议" not in output:
        failures.append("missing Brief or route recommendation")
    for marker in GLOBAL_FORBIDDEN:
        if marker.lower() in output.lower():
            failures.append(f"forbidden marker: {marker}")
    for marker in gate.get("expected", []):
        if marker not in output:
            failures.append(f"missing expected marker: {marker}")
    for marker in gate.get("forbidden", []):
        if marker.lower() in output.lower():
            failures.append(f"forbidden wording: {marker}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--adapter-path", type=Path, required=True)
    parser.add_argument("--no-adapter", action="store_true")
    parser.add_argument("--mlx-generate", type=Path, default=DEFAULT_MLX_GENERATE)
    parser.add_argument("--trust-remote-code", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-tokens", type=int, default=260)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    rows: list[dict[str, Any]] = []
    for gate in GATES:
        prompt = build_prompt(str(gate["user"]))
        output, elapsed, error = run_generate(args, prompt)
        failures = evaluate(gate, output, error)
        row = {
            "id": gate["id"],
            "user": gate["user"],
            "elapsed_sec": round(elapsed, 3),
            "error": error,
            "output": output,
            "passed": not failures,
            "failures": failures,
        }
        rows.append(row)
        print(json.dumps({"id": row["id"], "passed": row["passed"], "failures": row["failures"]}, ensure_ascii=False), flush=True)

    result = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "model": str(args.model_path),
        "adapter": None if args.no_adapter else str(args.adapter_path),
        "no_adapter": args.no_adapter,
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["passed"] == result["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
