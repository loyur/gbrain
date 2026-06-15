#!/usr/bin/env python3
"""Read-only localmodel helper for repetitive preflight tasks."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()
LOCALMODEL_SERIAL_LOCK = WORKSPACE_ROOT / "run" / "locks" / "localmodel-xuanwu-qingshe.lock"

DAILY_TASK_MODES = {
    "log": "log-summary",
    "log-summary": "log-summary",
    "commit": "commit-summary",
    "commit-summary": "commit-summary",
    "simple": "simple-exec",
    "simple-exec": "simple-exec",
    "wiki-news": "wiki-news",
    "wiki-draft": "wiki-simple-draft",
    "wiki-simple-draft": "wiki-simple-draft",
    "generic": "generic",
}

XUANWU_TASK_MODES = {
    "review": "review-prescan",
    "review-prescan": "review-prescan",
    "plan": "qinglong-plan",
    "qinglong-plan": "qinglong-plan",
    "wiki-health": "wiki-health",
}

SIDECAR_TASK_MODES = {
    "sidecar-classify": "json-classify",
    "sidecar-generic": "generic",
    "sidecar-log": "log-summary",
    "sidecar-simple": "simple-exec-candidate",
    "sidecar-smoke": "chat-smoke",
}

CRAWLER_TASKS = {"crawler-news", "news-preprocess"}


@contextlib.contextmanager
def localmodel_serial_lock(enabled: bool):
    if not enabled:
        yield
        return
    LOCALMODEL_SERIAL_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCALMODEL_SERIAL_LOCK.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _read_stdin_if_needed(args: argparse.Namespace) -> None:
    if args.text or args.file or args.input_json or sys.stdin.isatty():
        return
    args.text = sys.stdin.read()


def build_command(args: argparse.Namespace) -> list[str]:
    if args.task in SIDECAR_TASK_MODES:
        command = [
            sys.executable,
            "-m",
            "skills.gemma12b.cli",
            "--mode",
            SIDECAR_TASK_MODES[args.task],
        ]
        if args.input_json:
            command.extend(["--input-json", args.input_json])
        if args.title:
            command.extend(["--title", args.title])
        if args.file:
            command.extend(["--file", args.file])
        if args.text:
            command.extend(["--text", args.text])
        if args.output:
            command.extend(["--output", args.output])
        if args.max_tokens:
            command.extend(["--max-tokens", str(args.max_tokens)])
        if args.no_auto_start:
            command.append("--no-auto-start")
        if args.keep_server:
            command.append("--keep-server")
        else:
            command.append("--no-keep-alive")
        if args.dry_run:
            command.append("--dry-run")
        return command

    if args.task in CRAWLER_TASKS:
        # crawler-8b archived (2026-06-14); production uses gemma4-12b-sidecar
        command = [
            sys.executable,
            "-m",
            "skills.gemma12b.cli",
            "--mode",
            "generic",
        ]
        if args.input_json:
            command.extend(["--input-json", args.input_json])
        if args.title:
            command.extend(["--title", args.title])
        if args.text:
            command.extend(["--text", args.text])
        if args.output:
            command.extend(["--output", args.output])
        return command

    if args.task in DAILY_TASK_MODES:
        mode = DAILY_TASK_MODES[args.task]
    else:
        mode = XUANWU_TASK_MODES[args.task]
    # xunfei is a remote API: no local server, no --mode; pass mode as system-prompt context
    command = [
        sys.executable,
        "-m",
        "skills.xunfei.cli",
        "--system-prompt",
        f"Task mode: {mode}. Respond in structured JSON with mode-appropriate fields.",
    ]
    if args.input_json:
        command.extend(["--input-json", args.input_json])
    if args.title:
        command.extend(["--title", args.title])
    if args.file:
        command.extend(["--file", args.file])
    if args.text:
        command.extend(["--text", args.text])
    if args.output:
        command.extend(["--output", args.output])
    if args.max_tokens:
        command.extend(["--max-tokens", str(args.max_tokens)])
    # --no-auto-start / --keep-server: not applicable for remote xunfei API
    if args.dry_run:
        command.append("--dry-run")
    return command


def hermes_skill_env() -> dict[str, str]:
    env = os.environ.copy()
    pythonpath = [str(HERMES_HOME), str(WORKSPACE_ROOT)]
    if env.get("PYTHONPATH"):
        pythonpath.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = ":".join(pythonpath)
    env.setdefault("HERMES_WORKSPACE", str(WORKSPACE_ROOT))
    return env


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run localmodel as a read-only helper for repetitive tasks."
    )
    parser.add_argument(
        "--task",
        required=True,
        choices=sorted([*DAILY_TASK_MODES, *XUANWU_TASK_MODES, *SIDECAR_TASK_MODES, *CRAWLER_TASKS]),
        help="Task type to route to the appropriate localmodel mode.",
    )
    parser.add_argument("--title", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--file")
    parser.add_argument("--input-json")
    parser.add_argument("--output")
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--no-auto-start", action="store_true")
    parser.add_argument("--keep-server", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--print-command",
        action="store_true",
        help="Print the resolved command as JSON without executing it.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _read_stdin_if_needed(args)
    command = build_command(args)
    if args.print_command:
        print(json.dumps({"command": command}, ensure_ascii=False, indent=2))
        return 0
    with localmodel_serial_lock(args.task in XUANWU_TASK_MODES):
        completed = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            env=hermes_skill_env(),
            check=False,
            text=True,
            capture_output=True,
        )
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, end="", file=sys.stderr)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
