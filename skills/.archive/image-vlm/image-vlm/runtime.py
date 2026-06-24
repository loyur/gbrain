#!/usr/bin/env python3
"""llama.cpp image understanding helper for Gemma 4 VLM canaries.

Migrated from skills/localmodel/runtime/image_vlm.py on 2026-06-14.
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
import os
from typing import Any


WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
DEFAULT_BASE_URL = "http://127.0.0.1:18085/v1"
DEFAULT_PRIMARY_MODEL = "hermes-gemma4-e4b"
DEFAULT_FALLBACK_MODEL = "hermes-gemma4-e4b"

PROMPTS: dict[str, str] = {
    "describe": "请用中文客观描述图片内容，包含主要对象、文字、数字、颜色和可见关系。不要编造不可见信息。",
    "ocr": "请提取图片中可读文字和数字。无法确认的内容标为 uncertain，不要猜测。",
    "classify": "请用中文给图片做任务相关分类，输出主要类别、可见证据、风险点和置信度。",
    "video-frame": "这是视频抽帧图片。请描述这一帧发生了什么、可见主体、文字数字、异常点和置信度。",
}


def _healthy(base_url: str) -> bool:
    health_url = base_url.removesuffix("/v1") + "/health"
    try:
        with urllib.request.urlopen(health_url, timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_server(base_url: str, no_auto_start: bool) -> None:
    if _healthy(base_url):
        return
    if no_auto_start:
        raise RuntimeError(f"llama.cpp service is not healthy: {base_url}")
    subprocess.run(
        [str(WORKSPACE_ROOT / "scripts/localmodel_start_llama.sh"), "chat"],
        cwd=WORKSPACE_ROOT,
        check=True,
    )


def _image_data_url(path: Path) -> str:
    data = path.read_bytes()
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _call_image_chat(
    base_url: str,
    model: str,
    prompt: str,
    image_path: Path,
    max_tokens: int,
    timeout_seconds: int,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": _image_data_url(image_path)}},
                ],
            }
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
    if not content.strip():
        raise RuntimeError(f"empty image response from {model}")
    return {
        "ok": True,
        "runtime": "llama.cpp",
        "model": model,
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "content": content,
        "usage": body.get("usage") or {},
    }


def _model_order(args: argparse.Namespace, model_info: dict[str, Any]) -> list[str]:
    primary = str(model_info.get("primary_alias") or DEFAULT_PRIMARY_MODEL)
    fallback = str(model_info.get("fallback_alias") or DEFAULT_FALLBACK_MODEL)
    if args.model:
        return [args.model]
    if args.prefer_quality:
        return [fallback, primary]
    return [primary, fallback]


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run local llama.cpp image understanding")
    parser.add_argument("--image", required=True, help="Image file path")
    parser.add_argument("--mode", choices=sorted(PROMPTS), default="describe")
    parser.add_argument("--prompt", default="")
    parser.add_argument("--model", choices=["hermes-gemma4-e4b"])
    parser.add_argument("--prefer-quality", action="store_true", help="Kept for compatibility; E4B is always used")
    parser.add_argument("--max-tokens", type=int, default=int(model_info.get("max_tokens") or 700))
    parser.add_argument("--timeout-seconds", type=int, default=int(model_info.get("request_timeout_seconds") or 180))
    parser.add_argument("--no-auto-start", action="store_true")
    parser.add_argument("--output")
    args = parser.parse_args(argv)

    image_path = Path(args.image).expanduser()
    if not image_path.exists():
        raise FileNotFoundError(f"missing image file: {image_path}")
    if not image_path.is_file():
        raise ValueError(f"image path is not a file: {image_path}")

    base_url = str(model_info.get("endpoint") or DEFAULT_BASE_URL)
    _ensure_server(base_url, args.no_auto_start)
    prompt = args.prompt or PROMPTS[args.mode]

    errors: list[dict[str, str]] = []
    result: dict[str, Any] | None = None
    for model in _model_order(args, model_info):
        try:
            result = _call_image_chat(base_url, model, prompt, image_path, args.max_tokens, args.timeout_seconds)
            result.update({"mode": args.mode, "image": str(image_path), "fallback_used": bool(errors)})
            break
        except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            errors.append({"model": model, "error": str(exc)})

    if result is None:
        result = {"ok": False, "runtime": "llama.cpp", "mode": args.mode, "image": str(image_path), "errors": errors}
    else:
        result["errors"] = errors

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], {"primary_alias": DEFAULT_PRIMARY_MODEL, "fallback_alias": DEFAULT_FALLBACK_MODEL}))
