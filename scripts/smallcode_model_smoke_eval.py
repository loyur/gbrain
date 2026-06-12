#!/usr/bin/env python3
"""Run repeatable SmallCode smoke tasks against local oMLX model aliases."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import smallcode_local_exec


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODELS = (smallcode_local_exec.SMALLCODE_12B_MODEL,)


@dataclass(frozen=True)
class SmokeTask:
    name: str
    prompt: str
    files: dict[str, str]
    validate_command: list[str]


TASKS = (
    SmokeTask(
        name="python_clamp_fix",
        prompt=(
            "Fix calc.py so clamp(value, low, high) returns low when value is below low, "
            "high when value is above high, and value otherwise. Keep the change minimal."
        ),
        files={
            "calc.py": "def clamp(value, low, high):\n    return value\n",
            "validate.py": (
                "from calc import clamp\n"
                "assert clamp(-2, 0, 5) == 0\n"
                "assert clamp(9, 0, 5) == 5\n"
                "assert clamp(3, 0, 5) == 3\n"
            ),
        },
        validate_command=["python3", "validate.py"],
    ),
    SmokeTask(
        name="json_config_fix",
        prompt=(
            "Update config.json only: set retries to 3, enable dry_run, and add "
            'mode set to "local". Preserve valid JSON.'
        ),
        files={
            "config.json": '{\n  "retries": 0,\n  "dry_run": false\n}\n',
            "validate.py": (
                "import json\n"
                "data = json.load(open('config.json', encoding='utf-8'))\n"
                "assert data == {'retries': 3, 'dry_run': True, 'mode': 'local'}\n"
            ),
        },
        validate_command=["python3", "validate.py"],
    ),
)


def run_cmd(
    command: list[str],
    *,
    cwd: Path,
    timeout: int | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def init_task_repo(root: Path, task: SmokeTask) -> None:
    run_cmd(["git", "init"], cwd=root)
    run_cmd(["git", "config", "user.name", "Hermes Smoke"], cwd=root)
    run_cmd(["git", "config", "user.email", "hermes-smoke@example.invalid"], cwd=root)
    for rel, content in task.files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    run_cmd(["git", "add", "."], cwd=root)
    run_cmd(["git", "commit", "-m", "seed smoke task"], cwd=root)


def cleanup_validation_state(root: Path) -> None:
    for path in root.rglob("__pycache__"):
        if path.is_dir():
            shutil.rmtree(path)


def run_task(model: str, task: SmokeTask, endpoint: str, timeout: int) -> dict[str, Any]:
    smallcode = smallcode_local_exec.require_smallcode()
    temp_root = Path(tempfile.mkdtemp(prefix=f"smallcode-smoke-{task.name}-"))
    started = time.monotonic()
    try:
        init_task_repo(temp_root, task)
        env = smallcode_local_exec.make_smallcode_env(endpoint, model)
        command = [
            smallcode,
            "--provider",
            "openai",
            "--endpoint",
            endpoint,
            "--model",
            model,
            "--non-interactive",
            "--prompt",
            task.prompt,
        ]
        completed = run_cmd(command, cwd=temp_root, timeout=timeout, env=env)
        smallcode_local_exec.cleanup_generated_state(temp_root)
        validation = run_cmd(task.validate_command, cwd=temp_root, timeout=30)
        cleanup_validation_state(temp_root)
        diff = run_cmd(["git", "diff", "--", "."], cwd=temp_root)
        status = run_cmd(["git", "status", "--porcelain"], cwd=temp_root)
        return {
            "task": task.name,
            "model": model,
            "ok": completed.returncode == 0 and validation.returncode == 0,
            "duration_seconds": round(time.monotonic() - started, 2),
            "smallcode_exit_code": completed.returncode,
            "validation_exit_code": validation.returncode,
            "changed_files": [line[3:].strip() for line in status.stdout.splitlines() if line.strip()],
            "diff": diff.stdout,
            "stdout_tail": completed.stdout[-2000:],
            "stderr_tail": completed.stderr[-2000:],
            "validation_stdout": validation.stdout,
            "validation_stderr": validation.stderr,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "task": task.name,
            "model": model,
            "ok": False,
            "duration_seconds": round(time.monotonic() - started, 2),
            "error": f"timed out after {exc.timeout}s",
        }
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def ensure_endpoint(endpoint: str, timeout: int) -> None:
    if smallcode_local_exec.endpoint_healthy(endpoint):
        return
    if endpoint.rstrip("/") != smallcode_local_exec.DEFAULT_12B_MTP_ENDPOINT.rstrip("/"):
        raise RuntimeError(f"SmallCode smoke endpoint is unavailable: {endpoint}")
    command = [
        sys.executable,
        "-m",
        "skills.localmodel.cli",
        "run",
        "gemma4-12b-sidecar",
        "--mode",
        "chat-smoke",
        "--text",
        "ping",
        "--max-tokens",
        "8",
        "--keep-server",
    ]
    run_cmd(command, cwd=WORKSPACE_ROOT, timeout=timeout)
    if not smallcode_local_exec.endpoint_healthy(endpoint):
        raise RuntimeError(f"SmallCode smoke endpoint did not become healthy: {endpoint}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default=smallcode_local_exec.DEFAULT_12B_MTP_ENDPOINT)
    parser.add_argument("--model", action="append", dest="models")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--output-dir", default=str(WORKSPACE_ROOT / "reports" / "model-tests"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    models = tuple(args.models or DEFAULT_MODELS)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    ensure_endpoint(args.endpoint, min(args.timeout, 300))
    results = [run_task(model, task, args.endpoint, args.timeout) for model in models for task in TASKS]
    payload = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "endpoint": args.endpoint,
        "results": results,
        "summary": {
            model: {
                "passed": sum(1 for result in results if result["model"] == model and result["ok"]),
                "total": sum(1 for result in results if result["model"] == model),
            }
            for model in models
        },
    }
    output_path = output_dir / f"smallcode-smoke-{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output_path)
    print(json.dumps(payload["summary"], ensure_ascii=False, sort_keys=True))
    return 0 if all(result["ok"] for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
