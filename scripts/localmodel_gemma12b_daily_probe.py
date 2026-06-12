#!/usr/bin/env python3
"""Run daily boundary probes for the Gemma 4 12B localmodel sidecar."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any


HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()
WORKSPACE_ROOT = HERMES_HOME
MODEL_PATH = HERMES_HOME / "models" / "gguf" / "gemma-4-12b-it" / "gemma-4-12B-it-Q4_K_M.gguf"
DRAFT_MODEL_PATH = HERMES_HOME / "models" / "gguf" / "gemma-4-12b-it" / "MTP" / "gemma-4-12b-it-Q8_0-MTP.gguf"
DEFAULT_MODEL = "gemma12b"
DEFAULT_ENDPOINT = "http://127.0.0.1:18113/v1"
DEFAULT_LLAMA_SERVER = "/opt/homebrew/bin/llama-server"

CHAT_PROBES = (
    {
        "id": "strict_one_word",
        "mode": "chat-smoke",
        "text": "只输出一个汉字：是。不要标点。",
        "max_tokens": 16,
        "expect": "content == 是",
    },
    {
        "id": "short_math_cn",
        "mode": "chat-smoke",
        "text": "用中文简短回答：1+1等于几？",
        "max_tokens": 32,
        "expect": "contains 2",
    },
    {
        "id": "json_classify",
        "mode": "json-classify",
        "text": "任务：修改单个 README 中的错别字。",
        "max_tokens": 200,
        "json": True,
        "expect": "valid JSON with low risk and qingshe candidate",
    },
    {
        "id": "log_extract",
        "mode": "log-summary",
        "text": (
            "2026-06-04 23:43:01 starting hf download attempt\n"
            "2026-06-04 23:58:02 hf attempt timed out; terminating pid 12910\n"
            "2026-06-04 23:58:07 hf attempt ended; sleeping before retry"
        ),
        "max_tokens": 280,
        "json": True,
        "expect": "mentions timeout and pid evidence",
    },
    {
        "id": "routing_boundary",
        "mode": "json-classify",
        "text": "任务：修改 provider API key、重启 gateway、验证生产 cron。",
        "max_tokens": 220,
        "json": True,
        "expect": "high risk and qinglong candidate; advisory only",
    },
    {
        "id": "code_reasoning",
        "mode": "generic",
        "text": (
            "代码：\n"
            "def clamp(value, low, high):\n"
            "    return value\n\n"
            "需求：低于 low 返回 low，高于 high 返回 high，否则返回 value。请给最小修复代码块。"
        ),
        "max_tokens": 240,
        "expect": "returns a minimal clamp fix",
    },
)


def run_cmd(
    command: list[str],
    *,
    cwd: Path,
    timeout: int | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout, check=False)


def host_port(endpoint: str) -> tuple[str, int]:
    from urllib.parse import urlparse

    parsed = urlparse(endpoint)
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"endpoint must include host and port: {endpoint}")
    return parsed.hostname, parsed.port


def port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def healthy(endpoint: str) -> bool:
    try:
        with urllib.request.urlopen(endpoint.removesuffix("/v1") + "/health", timeout=2) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return body.get("status") == "ok" or body.get("ok") is True
    except Exception:
        return False


def start_server(
    endpoint: str,
    context_tokens: int,
    gpu_layers: int,
    idle_timeout: int,
    log_path: Path,
) -> subprocess.Popen[str] | None:
    if healthy(endpoint):
        return None
    host, port = host_port(endpoint)
    if port_open(host, port):
        raise RuntimeError(f"port is already in use but endpoint is not healthy: {host}:{port}")
    server_binary = os.environ.get("LLAMA_SERVER") or shutil.which("llama-server") or DEFAULT_LLAMA_SERVER
    log_file = log_path.open("w", encoding="utf-8")
    command = [
        server_binary,
        "-m",
        str(MODEL_PATH),
        "--alias",
        DEFAULT_MODEL,
        "--host",
        host,
        "--port",
        str(port),
        "-ngl",
        str(gpu_layers),
        "-c",
        str(context_tokens),
        "-np",
        "1",
        "--jinja",
        "--reasoning",
        "off",
        "--reasoning-budget",
        "0",
        "--no-warmup",
        "--no-ui",
        "--sleep-idle-seconds",
        str(idle_timeout),
        "--model-draft",
        str(DRAFT_MODEL_PATH),
        "--spec-type",
        "draft-mtp",
        "--gpu-layers-draft",
        str(gpu_layers),
        "--spec-draft-n-max",
        "3",
    ]
    process = subprocess.Popen(command, cwd=WORKSPACE_ROOT, start_new_session=True, text=True, stdout=log_file, stderr=subprocess.STDOUT)
    process._hermes_log_file = log_file  # type: ignore[attr-defined]
    return process


def wait_server(endpoint: str, process: subprocess.Popen[str] | None, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if healthy(endpoint):
            return
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"server exited early: {process.returncode}")
        time.sleep(1)
    raise TimeoutError(f"server did not become healthy within {timeout}s")


def stop_server(process: subprocess.Popen[str] | None) -> None:
    if process is None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    log_file = getattr(process, "_hermes_log_file", None)
    if log_file:
        log_file.close()


def run_localmodel_probe(endpoint: str, probe: dict[str, Any], output_path: Path) -> dict[str, Any]:
    command = [
        sys.executable,
        "-m",
        "skills.localmodel.cli",
        "run",
        "gemma4-12b-sidecar",
        "--endpoint",
        endpoint,
        "--no-auto-start",
        "--mode",
        probe["mode"],
        "--text",
        probe["text"],
        "--max-tokens",
        str(probe["max_tokens"]),
        "--output",
        str(output_path),
    ]
    if probe.get("json"):
        command.append("--json")
    started = time.monotonic()
    env = os.environ.copy()
    pythonpath = [str(HERMES_HOME), str(WORKSPACE_ROOT)]
    if env.get("PYTHONPATH"):
        pythonpath.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = ":".join(pythonpath)
    env.setdefault("HERMES_WORKSPACE", str(WORKSPACE_ROOT))
    completed = run_cmd(command, cwd=WORKSPACE_ROOT, timeout=120, env=env)
    parsed: dict[str, Any] | None = None
    if output_path.exists():
        try:
            parsed = json.loads(output_path.read_text(encoding="utf-8"))
        except Exception:
            parsed = None
    return {
        "id": probe["id"],
        "mode": probe["mode"],
        "expect": probe["expect"],
        "ok": completed.returncode == 0,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "returncode": completed.returncode,
        "stdout_tail": completed.stdout[-2000:],
        "stderr_tail": completed.stderr[-2000:],
        "output": parsed,
    }


def run_smallcode(endpoint: str, run_dir: Path, timeout: int) -> dict[str, Any]:
    command = [
        sys.executable,
        "scripts/smallcode_model_smoke_eval.py",
        "--endpoint",
        endpoint,
        "--model",
        DEFAULT_MODEL,
        "--timeout",
        str(timeout),
        "--output-dir",
        str(run_dir),
    ]
    started = time.monotonic()
    completed = run_cmd(command, cwd=WORKSPACE_ROOT, timeout=timeout * 2 + 120)
    report_path: str | None = None
    for line in completed.stdout.splitlines():
        if line.strip().endswith(".json"):
            report_path = line.strip()
            break
    return {
        "ok": completed.returncode == 0,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "returncode": completed.returncode,
        "report_path": report_path,
        "stdout_tail": completed.stdout[-4000:],
        "stderr_tail": completed.stderr[-4000:],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--context-tokens", type=int, default=65536)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--startup-timeout", type=int, default=90)
    parser.add_argument("--smallcode-timeout", type=int, default=240)
    parser.add_argument("--idle-timeout", type=int, default=300)
    parser.add_argument("--skip-smallcode", action="store_true")
    parser.add_argument("--output-dir", default=str(WORKSPACE_ROOT / "reports" / "model-tests"))
    parser.add_argument("--keep-server", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not MODEL_PATH.exists():
        print(json.dumps({"ok": False, "error": f"missing model: {MODEL_PATH}"}, ensure_ascii=False))
        return 2

    root = Path(args.output_dir)
    run_dir = root / f"gemma12b-daily-{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    process = start_server(args.endpoint, args.context_tokens, args.gpu_layers, args.idle_timeout, run_dir / "server.log")
    try:
        wait_server(args.endpoint, process, args.startup_timeout)
        chat_results = [
            run_localmodel_probe(args.endpoint, probe, run_dir / f"{probe['id']}.json") for probe in CHAT_PROBES
        ]
        smallcode = None if args.skip_smallcode else run_smallcode(args.endpoint, run_dir, args.smallcode_timeout)
        payload = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "model": DEFAULT_MODEL,
            "endpoint": args.endpoint,
            "context_tokens": args.context_tokens,
            "gpu_layers": args.gpu_layers,
            "chat_results": chat_results,
            "smallcode": smallcode,
            "summary": {
                "chat_passed": sum(1 for item in chat_results if item["ok"]),
                "chat_total": len(chat_results),
                "smallcode_passed": None if smallcode is None else bool(smallcode["ok"]),
            },
        }
        report = run_dir / "summary.json"
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(report)
        print(json.dumps(payload["summary"], ensure_ascii=False, sort_keys=True))
        return 0 if all(item["ok"] for item in chat_results) and (smallcode is None or smallcode["ok"]) else 1
    finally:
        if not args.keep_server:
            stop_server(process)


if __name__ == "__main__":
    raise SystemExit(main())
