#!/usr/bin/env python3
"""
zai Coding Plan 健康检查 — 对每个 GLM 模型发一次 ping,验证 endpoint + key + model 通。

用法:
  python3 zai_health_check.py                    # 测默认 2 个 GLM
  python3 zai_health_check.py --models glm-5.2   # 测指定模型
  python3 zai_health_check.py --env-file PATH    # 指定 .env 文件

退出码:
  0 — 全部模型健康
  1 — 至少一个模型不健康
  2 — 配置错误(endpoint/key 缺失)

依赖:仅 stdlib(urllib, json, os, time, argparse)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions"
DEFAULT_MODELS = ["glm-5.2", "glm-5-turbo"]


def _load_env(env_file: str | None) -> None:
    """Load .env into os.environ (idempotent, won't override existing vars)."""
    candidates = [
        env_file,
        os.path.expanduser("~/.hermes/.env"),
        os.path.expanduser("~/.env"),
    ]
    for path in candidates:
        if not path or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v


def check_model(model: str, url: str, api_key: str, timeout: int = 30) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 16,
        "temperature": 0,
    }
    # glm-5 / deepseek 是 reasoning 模型，ping 时关闭思考，避免 reasoning 延迟
    # 让健康检查误判为 degraded/timeout。复用 rainevo 统一配置。
    try:
        from skills.rainevo.core.llm_config import apply_reasoning_payload
        apply_reasoning_payload(payload, model)
    except ImportError:
        if "glm-5" in model.lower() or "deepseek" in model.lower():
            payload["thinking"] = {"type": "disabled"}
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
            elapsed = round(time.time() - t0, 2)
            msg = data.get("choices", [{}])[0].get("message", {})
            content = (msg.get("content") or "")[:60]
            reasoning = (msg.get("reasoning_content") or "")[:40]
            finish = data.get("choices", [{}])[0].get("finish_reason")
            usage = data.get("usage", {})
            return {
                "model": model, "http": r.status, "ok": True, "time_s": elapsed,
                "finish": finish, "content": content, "reasoning": reasoning,
                "tokens": usage,
            }
    except urllib.error.HTTPError as e:
        elapsed = round(time.time() - t0, 2)
        try:
            err_body = json.loads(e.read().decode())
        except Exception:
            err_body = {}
        return {
            "model": model, "http": e.code, "ok": False, "time_s": elapsed,
            "error": err_body,
        }
    except Exception as e:
        elapsed = round(time.time() - t0, 2)
        return {
            "model": model, "http": None, "ok": False, "time_s": elapsed,
            "error": f"{type(e).__name__}: {e}",
        }


def main() -> int:
    ap = argparse.ArgumentParser(description="zai Coding Plan 健康检查")
    ap.add_argument("--url", default=DEFAULT_URL,
                    help=f"chat completions endpoint (default: {DEFAULT_URL})")
    ap.add_argument("--models", nargs="+", default=DEFAULT_MODELS,
                    help="要测试的 model 列表")
    ap.add_argument("--env-file", default=None, help=".env 文件路径")
    ap.add_argument("--timeout", type=int, default=30, help="per-model 超时秒数")
    ap.add_argument("--key-env", default="GLM_API_KEY",
                    help="API key 的 env var 名(default: GLM_API_KEY)")
    args = ap.parse_args()

    _load_env(args.env_file)
    api_key = os.environ.get(args.key_env) or ""
    if not api_key:
        print(f"ERROR: API key not found in env var {args.key_env}",
              file=sys.stderr)
        return 2

    print(f"endpoint: {args.url}")
    print(f"key_env: {args.key_env} (prefix={api_key[:8]}, len={len(api_key)})")
    print("=" * 80)

    all_ok = True
    for m in args.models:
        r = check_model(m, args.url, api_key, args.timeout)
        print(f"\n[{m}]")
        if r["ok"]:
            print(f"  status: HTTP {r['http']}  |  time: {r['time_s']}s  |  finish: {r['finish']}")
            print(f"  content: {r['content']!r}")
            if r["reasoning"]:
                print(f"  reasoning: {r['reasoning']!r}...")
            t = r.get("tokens") or {}
            print(f"  tokens: prompt={t.get('prompt_tokens')} "
                  f"completion={t.get('completion_tokens')} total={t.get('total_tokens')}")
        else:
            print(f"  status: HTTP {r.get('http', 'N/A')}  |  time: {r['time_s']}s  |  FAIL")
            err = r.get("error", {})
            if isinstance(err, dict):
                print(f"  error: {err}")
            else:
                print(f"  error: {err}")
            all_ok = False

    print("\n" + "=" * 80)
    print("OVERALL:", "✅ ALL HEALTHY" if all_ok else "❌ SOME FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
