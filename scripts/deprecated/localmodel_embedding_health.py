#!/usr/bin/env python3
"""Health check for the local llama.cpp embedding endpoint."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE_URL = "http://127.0.0.1:18086/v1"
DEFAULT_MODEL = "hermes-embedding-gte-qwen2-1.5b-1536"


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer local",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"error": body}
        return exc.code, parsed


def _embedding_summary(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    if not isinstance(data, list):
        return {"count": 0, "dimensions": [], "usage": payload.get("usage")}
    dimensions = []
    for item in data:
        embedding = item.get("embedding") if isinstance(item, dict) else None
        dimensions.append(len(embedding) if isinstance(embedding, list) else 0)
    return {
        "count": len(data),
        "dimensions": dimensions,
        "usage": payload.get("usage"),
    }


def _run_case(base_url: str, model: str, name: str, input_value: Any, timeout: float) -> dict[str, Any]:
    started = time.perf_counter()
    status, payload = _post_json(
        f"{base_url.rstrip('/')}/embeddings",
        {
            "model": model,
            "input": input_value,
            "encoding_format": "float",
        },
        timeout,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    summary = _embedding_summary(payload)
    expected_count = 1 if isinstance(input_value, str) else len(input_value)
    ok = status == 200 and summary["count"] == expected_count and all(dim > 0 for dim in summary["dimensions"])
    return {
        "name": name,
        "ok": ok,
        "status": status,
        "elapsed_ms": elapsed_ms,
        **summary,
        **({} if ok else {"payload": payload}),
    }


def _ensure_started() -> None:
    subprocess.run(
        [str(WORKSPACE_ROOT / "scripts/localmodel_start_llama.sh"), "embedding"],
        cwd=WORKSPACE_ROOT,
        check=True,
        stdout=sys.stderr,
        stderr=sys.stderr,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check local llama.cpp embedding endpoint health.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--start", action="store_true", help="Start llama.cpp embedding first if needed.")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.start:
        _ensure_started()

    cases = [
        _run_case(args.base_url, args.model, "single", "Hermes embedding health single", args.timeout),
        _run_case(
            args.base_url,
            args.model,
            "batch",
            ["Hermes embedding health batch A", "Hermes embedding health batch B"],
            args.timeout,
        ),
    ]
    result = {
        "ok": all(case["ok"] for case in cases),
        "base_url": args.base_url,
        "model": args.model,
        "cases": cases,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "OK" if result["ok"] else "FAIL"
        dims = [case["dimensions"] for case in cases]
        print(f"{status} localmodel embedding health model={args.model} dimensions={dims}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
