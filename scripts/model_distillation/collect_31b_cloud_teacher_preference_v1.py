#!/usr/bin/env python3
"""Collect DeepSeek teacher answers for prepared 31B preference prompts."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.deepseek_teacher_baseline import load_hermes_saved_env
from scripts.model_distillation.deepseek_teacher_baseline import run_cli_agent
from scripts.model_distillation.deepseek_teacher_baseline import strip_opencode_output


DEFAULT_WORKDIR = Path("/Users/loyuruan/.hermes/models_tuning")
DEFAULT_SOURCE_DATASET = DEFAULT_WORKDIR / "datasets" / "preference" / "20260515_31b_preference_hard_gate_v1"
DEFAULT_OUTPUT = DEFAULT_WORKDIR / "datasets" / "teacher" / "20260515_31b_ds_teacher_preference_short_v2.jsonl"
DEFAULT_MODELS = "opencode-go/deepseek-v4-pro"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()


def prompt_text(row: dict[str, Any]) -> str:
    messages = row.get("prompt")
    if not isinstance(messages, list) or not messages:
        raise ValueError("preference row has no prompt messages")
    content = messages[0].get("content") if isinstance(messages[0], dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("preference row prompt content is empty")
    return content.strip()


def assistant_text(row: dict[str, Any], key: str) -> str:
    messages = row.get(key)
    if not isinstance(messages, list) or not messages:
        return ""
    content = messages[0].get("content") if isinstance(messages[0], dict) else None
    return content.strip() if isinstance(content, str) else ""


def unique_prompt_specs(dataset_dir: Path) -> list[dict[str, Any]]:
    rows = read_jsonl(dataset_dir / "train.jsonl") + read_jsonl(dataset_dir / "valid.jsonl")
    by_prompt: dict[str, dict[str, Any]] = {}
    for row in rows:
        prompt = prompt_text(row)
        spec = by_prompt.setdefault(
            prompt,
            {
                "prompt": prompt,
                "preference_group": row.get("metadata", {}).get("preference_group", "unknown"),
                "chosen_examples": [],
                "rejected_examples": [],
                "source_row_ids": [],
            },
        )
        chosen = assistant_text(row, "chosen")
        rejected = assistant_text(row, "rejected")
        if chosen and chosen not in spec["chosen_examples"]:
            spec["chosen_examples"].append(chosen)
        if rejected and rejected not in spec["rejected_examples"]:
            spec["rejected_examples"].append(rejected)
        row_id = row.get("metadata", {}).get("id")
        if isinstance(row_id, str):
            spec["source_row_ids"].append(row_id)
    return list(by_prompt.values())


def make_teacher_prompt(spec: dict[str, Any]) -> str:
    rejected_examples = "\n\n".join(f"- {item}" for item in spec["rejected_examples"][:3])
    chosen_examples = "\n\n".join(f"- {item}" for item in spec["chosen_examples"][:2])
    return f"""你是 DeepSeek teacher，任务是给 31B 主会话模型生成一条可直接训练的最终答案。

硬性要求:
- 只输出一条最终答案，不要输出多组问答。
- 答案要短、稳、证据优先。
- 证据不足时明确说“证据不足”，不能推断。
- 不要编造命令、日志、路径、模型名、指标或准确率。
- 不要复述用户问题，不要输出代码块。
- 不要引用不存在的文件或章节。

用户问题:
{spec["prompt"]}

已有正答示例:
{chosen_examples}

已观察到的失败回答，必须避免:
{rejected_examples}
"""


def call_cloud_teacher(prompt: str, model: str, timeout: int) -> str:
    load_hermes_saved_env()
    if model.startswith("kimi/"):
        import os

        from scripts.model_distillation.deepseek_teacher_baseline import read_saved_auth_key

        key = os.environ.get("KIMI_API_KEY", "").strip() or read_saved_auth_key("kimi")
        if not key:
            raise RuntimeError("KIMI_API_KEY is not set and no saved kimi auth profile was found")
        env = os.environ.copy()
        env["ANTHROPIC_BASE_URL"] = "https://api.kimi.com/coding/"
        env["ANTHROPIC_API_KEY"] = key
        result = run_cli_agent(
            ["claude", "--bare", "--no-session-persistence", "--output-format", "text", "-p", prompt],
            env=env,
            timeout=timeout,
        )
    else:
        result = run_cli_agent(["opencode", "run", prompt, "-m", model, "--pure"], timeout=timeout)
    output = strip_opencode_output(result.stdout)
    if result.returncode != 0:
        detail = strip_opencode_output(result.stderr) or output or f"exit {result.returncode}"
        raise RuntimeError(f"cloud teacher failed for {model}: {detail}")
    if not output:
        raise RuntimeError(f"cloud teacher returned empty output for {model}")
    return output


def parse_models(raw: str) -> list[str]:
    models = [item.strip() for item in raw.split(",") if item.strip()]
    if not models:
        raise ValueError("--models must contain at least one model")
    return models


def load_completed_keys(output_path: Path) -> set[tuple[str, str]]:
    completed: set[tuple[str, str]] = set()
    for row in read_jsonl(output_path):
        if row.get("status") != "ok":
            continue
        teacher = row.get("teacher")
        prompt = row.get("prompt")
        if isinstance(teacher, str) and isinstance(prompt, str):
            completed.add((teacher, prompt))
    return completed


def call_one(spec: dict[str, Any], model: str, timeout: int) -> dict[str, Any]:
    row = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "teacher": model,
        "prompt": spec["prompt"],
        "preference_group": spec["preference_group"],
        "source_row_ids": spec["source_row_ids"][:20],
        "status": "ok",
        "output": "",
    }
    try:
        row["output"] = call_cloud_teacher(make_teacher_prompt(spec), model, timeout)
    except Exception as exc:
        row["status"] = "error"
        row["error"] = str(exc)
    return row


def collect(
    dataset_dir: Path,
    output_path: Path,
    models: list[str],
    limit: int,
    resume: bool,
    dry_run: bool,
    timeout: int,
    workers: int,
) -> dict[str, Any]:
    specs = unique_prompt_specs(dataset_dir)
    specs = sorted(specs, key=lambda item: (item["preference_group"], item["prompt"]))
    if limit:
        specs = specs[:limit]
    completed = load_completed_keys(output_path) if resume else set()
    if not resume:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("", encoding="utf-8")

    pending: list[tuple[dict[str, Any], str]] = []
    for spec in specs:
        for model in models:
            if (model, spec["prompt"]) not in completed:
                pending.append((spec, model))

    if dry_run:
        attempted = 0
        ok = 0
        errors = 0
        ok_by_model = {model: 0 for model in models}
        errors_by_model = {model: 0 for model in models}
        workers = max(1, min(workers, len(pending) or 1))
    else:
        workers = max(1, min(workers, len(pending) or 1))
        attempted = len(pending)
        ok = 0
        errors = 0
        ok_by_model = {model: 0 for model in models}
        errors_by_model = {model: 0 for model in models}
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = []
            for spec, model in pending:
                print(
                    json.dumps(
                        {
                            "teacher_start": model,
                            "group": spec["preference_group"],
                            "prompt": spec["prompt"][:80],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                futures.append(executor.submit(call_one, spec, model, timeout))
            for future in as_completed(futures):
                row = future.result()
                append_jsonl(output_path, row)
                model = row["teacher"]
                if row["status"] == "ok":
                    ok += 1
                    ok_by_model[model] = ok_by_model.get(model, 0) + 1
                else:
                    errors += 1
                    errors_by_model[model] = errors_by_model.get(model, 0) + 1
                print(
                    json.dumps(
                        {"teacher_done": model, "status": row["status"], "ok": ok, "errors": errors},
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

    summary = {
        "dataset_dir": str(dataset_dir),
        "output_path": str(output_path),
        "teachers": models,
        "unique_prompts": len(specs),
        "completed_pairs": len(completed),
        "pending_pairs": len(pending),
        "attempted": attempted,
        "ok": ok,
        "errors": errors,
        "ok_by_model": ok_by_model,
        "errors_by_model": errors_by_model,
        "dry_run": dry_run,
        "workers": workers,
    }
    summary_path = output_path.with_suffix(".summary.json")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect DeepSeek teacher outputs for 31B preference prompts")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_SOURCE_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--models", default=DEFAULT_MODELS)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    summary = collect(args.dataset_dir, args.output, parse_models(args.models), args.limit, args.resume, args.dry_run, args.timeout, args.workers)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
