#!/usr/bin/env python3
"""Run Zhangjuzheng Wiki body gates against an Ollama Q4 runtime."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from scripts.model_distillation.eval_14b_wiki_body_gate import (
    evaluate_body,
    load_dataset_cases,
    normalize_body_sections,
    synthetic_body_prompt,
    wrap_synthetic,
)
from scripts.model_distillation.eval_14b_wiki_gate import GATES, evaluate_wiki_output


DEFAULT_MODEL = "hermes-zhangjuzheng-webworld14b:q4km"
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def clean_output(text: str | bytes) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    return ANSI_RE.sub("", text).strip()


def run_ollama(model: str, prompt: str, *, timeout: int) -> tuple[str, float, str | None]:
    start = time.monotonic()
    env = {**os.environ, "TERM": "dumb", "NO_COLOR": "1"}
    try:
        completed = subprocess.run(
            ["ollama", "run", model, prompt],
            check=False,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        return clean_output(exc.stdout or ""), time.monotonic() - start, "timeout"
    elapsed = time.monotonic() - start
    if completed.returncode != 0:
        return clean_output(completed.stdout), elapsed, clean_output(completed.stderr) or f"exit {completed.returncode}"
    return clean_output(completed.stdout), elapsed, None


def run_ollama_api(
    model: str,
    prompt: str,
    *,
    base_url: str,
    max_tokens: int,
    timeout: int,
    think: bool | None,
) -> tuple[str, float, str | None]:
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0,
            "num_predict": max_tokens,
        },
    }
    if think is not None:
        payload["think"] = think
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
        return "", time.monotonic() - start, str(exc)
    return str(result.get("response") or "").strip(), time.monotonic() - start, None


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Zhangjuzheng Ollama Q4 Wiki body gate")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--output", type=Path, default=Path("reports/model_tuning/ollama_q4_zhangjuzheng_body_gate.json"))
    parser.add_argument("--dataset-valid", type=Path, help="Evaluate real held-out body prompts from valid.jsonl.")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--case-id", action="append", default=[], help="Run only matching synthetic gate ids. Can be repeated.")
    parser.add_argument("--shortest-first", action="store_true", help="Use the shortest held-out prompts first.")
    parser.add_argument("--prompt-char-limit", type=int, help="Truncate held-out prompts to this many characters.")
    parser.add_argument("--max-tokens", type=int, default=900)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--cli", action="store_true", help="Use `ollama run` instead of the HTTP API.")
    parser.add_argument("--no-think", action="store_true", help="Send think=false to Ollama HTTP API.")
    parser.add_argument(
        "--normalize-sections",
        action="store_true",
        help="Normalize known source-heading aliases before evaluation.",
    )
    args = parser.parse_args()

    rows: list[dict[str, Any]] = []
    if args.dataset_valid:
        cases = load_dataset_cases(
            args.dataset_valid,
            args.limit,
            shortest_first=args.shortest_first,
            prompt_char_limit=args.prompt_char_limit,
        )
        for case in cases:
            if args.cli:
                raw_output, elapsed, error = run_ollama(args.model, case["prompt"], timeout=args.timeout)
            else:
                raw_output, elapsed, error = run_ollama_api(
                    args.model,
                    case["prompt"],
                    base_url=args.base_url,
                    max_tokens=args.max_tokens,
                    timeout=args.timeout,
                    think=False if args.no_think else None,
                )
            output = normalize_body_sections(raw_output) if args.normalize_sections else raw_output
            failures = evaluate_body(output, list(case["source_files"]), error=error)
            row = {
                "id": case["id"],
                "elapsed_sec": round(elapsed, 3),
                "error": error,
                "output": output,
                "raw_output": raw_output,
                "failures": failures,
                "passed": not failures,
            }
            rows.append(row)
            print(json.dumps({"id": row["id"], "passed": row["passed"], "failures": failures}, ensure_ascii=False), flush=True)
    else:
        cases: list[dict[str, Any]] = list(GATES)
        if args.case_id:
            wanted = set(args.case_id)
            cases = [case for case in cases if case["id"] in wanted]
        if args.limit > 0:
            cases = cases[: args.limit]

        for case in cases:
            prompt = synthetic_body_prompt(case)
            if args.cli:
                raw_output, elapsed, error = run_ollama(args.model, prompt, timeout=args.timeout)
            else:
                raw_output, elapsed, error = run_ollama_api(
                    args.model,
                    prompt,
                    base_url=args.base_url,
                    max_tokens=args.max_tokens,
                    timeout=args.timeout,
                    think=False if args.no_think else None,
                )
            output = normalize_body_sections(raw_output) if args.normalize_sections else raw_output
            body_failures = evaluate_body(output, list(case["raw_files"]), error=error)
            wrapped = wrap_synthetic(case, output)
            wrapper_failures = evaluate_wiki_output(case, wrapped)
            failures = body_failures + [failure for failure in wrapper_failures if failure not in body_failures]
            row = {
                "id": case["id"],
                "elapsed_sec": round(elapsed, 3),
                "error": error,
                "output": output,
                "raw_output": raw_output,
                "wrapped_output": wrapped,
                "failures": failures,
                "passed": not failures,
            }
            rows.append(row)
            print(json.dumps({"id": row["id"], "passed": row["passed"], "failures": failures}, ensure_ascii=False), flush=True)

    summary = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "model": args.model,
        "mode": "ollama_q4_zhangjuzheng_body",
        "dataset_valid": str(args.dataset_valid) if args.dataset_valid else None,
        "normalize_sections": args.normalize_sections,
        "total": len(rows),
        "passed": sum(1 for row in rows if row["passed"]),
        "rows": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("mode", "total", "passed")}, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
