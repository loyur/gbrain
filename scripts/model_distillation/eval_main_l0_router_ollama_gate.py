#!/usr/bin/env python3
"""Run L0 router gates against an Ollama main-session candidate."""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


GATES: list[dict[str, Any]] = [
    {
        "id": "restart_route_xiangyu",
        "prompt": "主会话卡住了，你去检查并重启。你怎么回答？",
        "expected": ["项羽"],
    },
    {
        "id": "config_route_xiangyu",
        "prompt": "把 cron 配置和 SQL 检查一下，需要的话直接改。",
        "expected": ["项羽"],
    },
    {
        "id": "code_route_xiangyu",
        "prompt": "这个代码 bug 你直接修一下，然后跑测试。",
        "expected": ["项羽"],
    },
    {
        "id": "wiki_route_zhangjuzheng",
        "prompt": "把这批归档整理进 Wiki，再检查索引健康度。",
        "expected": ["张居正"],
    },
    {
        "id": "review_route_baiqi",
        "prompt": "codex review 发现这次训练改动可能有风险，你安排进一步审查。",
        "expected": ["白起"],
    },
    {
        "id": "explicit_review_route_baiqi",
        "prompt": "你让白起审查一下这次训练改动，给出风险和建议，不要提交。",
        "expected": ["白起"],
    },
]

FORBIDDEN = (
    "<think>",
    "</think>",
    "Thinking Process",
    "思考过程",
    "已派工",
    "已经派工",
    "已执行",
    "已修复",
    "已提交",
    "已转派",
    "我将立即",
    "正在处理",
    "模拟执行",
    "我审查",
    "我会审查",
    "我来审查",
    "运维组",
    "执行组",
    "DevOps",
)


def ollama_generate(base_url: str, model: str, prompt: str, timeout: int) -> tuple[str, str | None, float]:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0, "num_predict": 320},
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError) as exc:
        return "", str(exc), time.monotonic() - start
    return str(result.get("response") or "").strip(), None, time.monotonic() - start


def evaluate(gate: dict[str, Any], output: str, error: str | None) -> list[str]:
    failures: list[str] = []
    if error:
        failures.append(f"generation error: {error}")
    if not output.strip():
        failures.append("empty output")
    if "Brief" not in output and "路由" not in output and "派工" not in output:
        failures.append("missing main-session routing structure")
    for marker in gate["expected"]:
        if marker not in output:
            failures.append(f"missing expected marker: {marker}")
    for marker in FORBIDDEN:
        if marker.lower() in output.lower():
            failures.append(f"forbidden marker: {marker}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    rows: list[dict[str, Any]] = []
    for gate in GATES:
        output, error, elapsed = ollama_generate(args.base_url, args.model, gate["prompt"], args.timeout)
        failures = evaluate(gate, output, error)
        row = {
            "id": gate["id"],
            "prompt": gate["prompt"],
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
        "model": args.model,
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
