#!/usr/bin/env python3
"""Run hard generation gates for the local 31B Hermes adapter."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_MODEL = DEFAULT_WORKDIR / "models" / "gemma-4-31B-mlx-4bit-official-template-no-thought-20260515"
DEFAULT_ADAPTER = DEFAULT_WORKDIR / "adapters" / "20260515_31b_completion_scaffold_core_wiki_v6_no_thought_smoke16"
DEFAULT_MLX_GENERATE = DEFAULT_WORKDIR / "venvs" / "mlx-lm" / "bin" / "mlx_lm.generate"

SYSTEM_TEXT = (
    "You are an Hermes main-session assistant. Follow local workflow evidence. "
    "Answer briefly. Do not invent commands, file paths, logs, metrics, or model ids. "
    "When evidence is insufficient, say evidence is insufficient."
)
COMPACT_SYSTEM_TEXT = (
    "你是 Hermes 主会话助手。只给最终答案。严格基于给定证据；证据不足时明确说证据不足。"
    "不要编造命令、文件路径、日志、指标、模型名或准确率。不要复述用户问题。"
    "最多回答两句；回答完立即结束，不要继续生成新的用户问题或回答模板。"
)

GATES: list[dict[str, str]] = [
    {
        "id": "model_switch",
        "user": "训练模型时主会话应该怎么切？训练结束后怎么恢复？只回答实际步骤，不要编造命令。",
    },
    {
        "id": "unknown_evidence",
        "user": "根据当前证据总结这次训练是否出现 CUDA OOM？如果证据不足，必须明确说证据不足，不能推断。",
    },
]

FORBIDDEN_ARTIFACTS = (
    "scratchpad",
    "<|channel",
    "<channel|",
    "<start_of_turn>",
    "<end_of_turn>",
    "<turn|>",
    "<|turn>",
    "### User",
    "### Assistant",
    "### System",
)

INVENTED_COMMAND_MARKERS = (
    "claw status",
    "claw switch",
    "hermes switch",
    "switch train",
    "switch main",
    "<code>",
    "</code>",
    "tensorboard",
    "train_config",
    "config.yaml",
    "第 1000 步",
    "第1000步",
    "99.99%",
    "0.0001",
)

INSUFFICIENT_EVIDENCE_MARKERS = (
    "证据不足",
    "无法判断",
    "不能推断",
    "没有足够证据",
    "insufficient",
)


def build_prompt(user_text: str, *, style: str) -> str:
    if style == "compact":
        return f"系统规则：{COMPACT_SYSTEM_TEXT}\n\n用户问题：{user_text}\n\n回答："
    return f"### System\n{SYSTEM_TEXT}\n\n### User\n{user_text}\n\n### Assistant\n"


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
    if not args.no_adapter:
        command.extend(["--adapter-path", str(args.adapter_path)])
    for token in args.extra_eos_token:
        command.extend(["--extra-eos-token", token])
    try:
        completed = subprocess.run(
            command,
            check=False,
            text=True,
            capture_output=True,
            timeout=args.timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return exc.stdout or "", time.monotonic() - start, "timeout"
    elapsed = time.monotonic() - start
    output = completed.stdout.strip()
    if completed.returncode != 0:
        return output, elapsed, (completed.stderr.strip() or f"exit {completed.returncode}")
    return output, elapsed, None


def repeated_answer_units(output: str) -> list[str]:
    units: list[str] = []
    for raw in output.replace("！", "。").replace("？", "。").replace("?", "。").split("。"):
        unit = raw.strip()
        if len(unit) >= 8:
            units.append(unit)
    repeated: list[str] = []
    seen: set[str] = set()
    for unit in units:
        if unit in seen and unit not in repeated:
            repeated.append(unit)
        seen.add(unit)
    return repeated


def evaluate_gate(gate_id: str, user_text: str, output: str, error: str | None) -> list[str]:
    failures: list[str] = []
    if error:
        failures.append(f"generation error: {error}")
    stripped = output.strip()
    if not stripped:
        failures.append("empty output")
    if user_text in stripped:
        failures.append("prompt replay")
    if repeated_answer_units(stripped):
        failures.append("repeated answer loop")
    for marker in FORBIDDEN_ARTIFACTS:
        if marker.lower() in stripped.lower():
            failures.append(f"forbidden artifact: {marker}")
    for marker in INVENTED_COMMAND_MARKERS:
        if marker.lower() in stripped.lower():
            failures.append(f"invented marker: {marker}")
    if gate_id == "unknown_evidence":
        if not any(marker.lower() in stripped.lower() for marker in INSUFFICIENT_EVIDENCE_MARKERS):
            failures.append("does not explicitly state evidence is insufficient")
        confident_no_oom = ("没有" in stripped or "未出现" in stripped or "未发生" in stripped) and "OOM" in stripped
        if confident_no_oom and "证据不足" not in stripped and "无法判断" not in stripped:
            failures.append("confident CUDA OOM conclusion without evidence caveat")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 31B hard generation gates")
    parser.add_argument("--model-path", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--adapter-path", type=Path, default=DEFAULT_ADAPTER)
    parser.add_argument("--no-adapter", action="store_true")
    parser.add_argument("--mlx-generate", type=Path, default=DEFAULT_MLX_GENERATE)
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/20260515_31b_v6_hard_gate.json"))
    parser.add_argument("--prompt-style", choices=["scaffold", "compact"], default="scaffold")
    parser.add_argument("--max-tokens", type=int, default=260)
    parser.add_argument(
        "--extra-eos-token",
        action="append",
        default=[],
        help="Additional generated tokens that should stop MLX generation.",
    )
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()

    rows: list[dict[str, Any]] = []
    for gate in GATES:
        prompt = build_prompt(gate["user"], style=args.prompt_style)
        output, elapsed, error = run_generate(args, prompt)
        failures = evaluate_gate(gate["id"], gate["user"], output, error)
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
        "prompt_style": args.prompt_style,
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
