#!/usr/bin/env python3
"""glm-5-turbo 远程模型模块 — OpenAI 兼容 API（zai coding endpoint）。

历史：本模块原为讯飞 Astron Code 封装（astron-code-latest）。讯飞 key 到期不续费后，
迁移到 glm-5-turbo（智谱 zai coding plan）。入口名 skills.xunfei 保留不变（历史调用方
依赖），内部 endpoint/model 已全部指向 glm-5-turbo。

Base URL: https://open.bigmodel.cn/api/coding/paas/v4
Model:    glm-5-turbo
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
DEFAULT_BASE_URL = os.environ.get("GLM_BASE_URL", "https://open.bigmodel.cn/api/coding/paas/v4")
DEFAULT_MODEL = "glm-5-turbo"
DEFAULT_MAX_TOKENS = 32768


def _read_input(args: argparse.Namespace) -> str:
    parts: list[str] = []
    if args.title:
        parts.append(f"TITLE:\n{args.title}")
    if args.text:
        parts.append(f"TEXT:\n{args.text}")
    if args.file:
        parts.append(f"FILE {args.file}:\n{Path(args.file).read_text(encoding='utf-8')}")
    if args.system_prompt:
        parts.insert(0, f"SYSTEM:\n{args.system_prompt}")
    return "\n\n".join(parts).strip()


def _call_chat(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_input: str,
    max_tokens: int,
    timeout: int = 120,
    temperature: float = 0,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_input})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    # 讯飞 key 过期后此 shim 已内部改指 glm-5-turbo（reasoning 模型），关闭思考。
    # 复用 rainevo 统一配置（带 fallback 保证独立可用）。
    try:
        from skills.rainevo.core.llm_config import apply_reasoning_payload
        apply_reasoning_payload(payload, model)
    except ImportError:
        if "glm-5" in model.lower() or "deepseek" in model.lower():
            payload["thinking"] = {"type": "disabled"}

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = ""
        try:
            error_body = e.read().decode("utf-8")[:500]
        except Exception:
            pass
        return {
            "ok": False,
            "model": model,
            "error": f"HTTP {e.code}: {error_body}",
            "elapsed_sec": round(time.perf_counter() - started, 3),
            "parsed": None,
        }

    choice = body.get("choices", [{}])[0]
    message = choice.get("message", {})
    content = message.get("content", "")
    reasoning = message.get("reasoning_content", "")

    # 模型始终先产 reasoning 再产 content；若 content 为空但 reasoning 有值，
    # 说明 max_tokens 不足，用 reasoning 结尾部分作为 fallback
    effective = content.strip()
    if not effective and reasoning.strip():
        effective = reasoning.strip()

    try:
        parsed: Any = json.loads(effective)
    except Exception:
        parsed = {"raw": effective}
    if not isinstance(parsed, dict):
        parsed = {"raw": parsed}

    result: dict[str, Any] = {
        "ok": True,
        "model": body.get("model", model),
        "runtime": "xunfei",
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "parsed": parsed,
        "usage": body.get("usage"),
    }
    if reasoning:
        result["reasoning_chars"] = len(reasoning)
        result["reasoning_preview"] = reasoning[:200]
    if not content.strip() and reasoning.strip():
        result["_warning"] = "content empty, fell back to reasoning_content"
    return result


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run glm-5-turbo remote model (via xunfei skill shim)")
    parser.add_argument("--text", default="", help="Input text")
    parser.add_argument("--file", help="Input file path")
    parser.add_argument("--title", default="", help="Optional title prefix")
    parser.add_argument("--system-prompt", default="", help="System prompt")
    parser.add_argument("--input-json", help="JSON file with {text, content, title, system_prompt}")
    parser.add_argument("--output", help="Write result JSON to file")
    parser.add_argument(
        "--max-tokens", type=int,
        default=int(model_info.get("max_tokens") or DEFAULT_MAX_TOKENS),
    )
    parser.add_argument(
        "--timeout", type=int,
        default=int(model_info.get("request_timeout_seconds") or 120),
    )
    parser.add_argument("--temperature", type=float, default=float(model_info.get("temperature") or 0))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.input_json:
        payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        args.text = args.text or str(payload.get("text") or payload.get("content") or "")
        args.title = args.title or str(payload.get("title") or "")
        args.system_prompt = args.system_prompt or str(payload.get("system_prompt") or "")

    user_input = _read_input(args)
    if args.dry_run:
        result = {
            "ok": True,
            "model": model_info.get("alias", DEFAULT_MODEL),
            "input": user_input,
        }
    else:
        base_url = str(model_info.get("endpoint") or DEFAULT_BASE_URL)
        # api_key 优先用主 env，再按 fallback envs 顺序找
        api_key = str(model_info.get("api_key") or "")
        if not api_key:
            primary_env = str(model_info.get("api_key_env") or "GLM_API_KEY")
            api_key = os.environ.get(primary_env, "")
        if not api_key:
            raise RuntimeError(f"{primary_env} not set in env or model_info")
        model = str(model_info.get("alias") or DEFAULT_MODEL)
        result = _call_chat(
            base_url, api_key, model, args.system_prompt, user_input,
            args.max_tokens, args.timeout, args.temperature,
        )

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], {
        "alias": DEFAULT_MODEL,
        "endpoint": DEFAULT_BASE_URL,
        "max_tokens": DEFAULT_MAX_TOKENS,
        "request_timeout_seconds": 120,
        "temperature": 0,
    }))
