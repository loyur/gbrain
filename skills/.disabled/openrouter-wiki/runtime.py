#!/usr/bin/env python3
"""OpenRouter remote model module for wiki compilation and text tasks.

Migrated from skills/localmodel/runtime/openrouter.py on 2026-06-14.

Uses OpenRouter's OpenAI-compatible API to call nvidia/nemotron-3-super-120b-a12b:free.
This model is text-only — no image/VLM support.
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
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "nvidia/nemotron-3-super-120b-a12b:free"
DEFAULT_API_KEY = None  # loaded from OPENROUTER_API_KEY env var or model_info

PROMPTS: dict[str, str] = {
    "wiki-news": (
        "你是 Hermes 的 Wiki 预处理助手。只做候选提取，不写最终 wiki。"
        "只输出一个 JSON 对象，不要 markdown 围栏，不要注释，不要多余文本。"
        "必须恰好包含以下 8 个键，缺一不可，不得增减："
        "symbols, industries, themes, summary, evidence, routing_notes, risks, confidence。"
        "字段约束（严格遵守以节省输出 token）："
        "- symbols：股票代码列表，最多 10 个，每个格式 6位数字.SZ/.SH"
        "- industries：关联行业，最多 5 个，每个不超过 6 个汉字"
        "- themes：主题列表，最多 5 个，每个不超过 10 个汉字"
        "- summary：3 句话概要"
        "- evidence：关键证据，最多 5 条，每条不超过 40 字"
        "- routing_notes：路由建议，1-2 句"
        "- risks：风险提示，最多 3 条，每条不超过 30 字"
        "- confidence：置信度 0-1 的数值"
        "空信息用 [] 或空字符串，不得省略任何键。"
        "不得编造输入中没有的股票、行业或主题。"
    ),
    "wiki-health": (
        "你是 Hermes 的本地 Wiki 健康预扫助手。只输出候选问题，不改文件。"
        "顶层必须是 JSON 对象。输出严格 JSON：issues, stale_candidates, duplicate_candidates, "
        "orphan_candidates, evidence, confidence。"
    ),
    "wiki-simple-draft": (
        "你是 Hermes 的本地 Wiki 简单草稿助手。只做预编译草稿，不写最终 wiki，不替代玄武云端编译。"
        "只允许基于输入材料整理，不得补充未提供的事实、日期、数值、股票代码或来源。"
        "顶层必须是 JSON 对象。输出严格 JSON：title, source_anchors, current_findings, timeline, "
        "open_questions, draft_markdown, confidence。"
        "draft_markdown 必须包含标题、来源锚点、当前有效结论、时间线、冲突与待核实四段；"
        "每条事实尽量带 [S1]/[S2] 之类来源标记。"
    ),
    "log-summary": (
        "你是 Hermes 的日志压缩助手。只做摘要，不执行修复。"
        "顶层必须是 JSON 对象。输出严格 JSON：summary, key_findings, risk_points, open_questions, "
        "change_impact, suggested_next_actions, confidence。"
    ),
    "commit-summary": (
        "你是 Hermes 的 commit 摘要助手。只总结变更和缺失验证。"
        "顶层必须是 JSON 对象。输出严格 JSON：file_changes, impacted_domains, risk_level, regression_risk, "
        "verification_plan, suggested_blockers, confidence。"
    ),
    "generic": "你是 Hermes 的远程摘要助手。顶层必须是 JSON 对象。输出严格 JSON：summary, candidates, risks, evidence, confidence。",
}


def _read_input(args: argparse.Namespace) -> str:
    parts: list[str] = []
    if args.title:
        parts.append(f"TITLE:\n{args.title}")
    if args.text:
        parts.append(f"TEXT:\n{args.text}")
    if args.file:
        parts.append(f"FILE {args.file}:\n{Path(args.file).read_text(encoding='utf-8')}")
    return "\n\n".join(parts).strip()


def _call_chat(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_input: str,
    max_tokens: int,
    timeout: int = 120,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "HTTP-Referer": "https://hermes.local",
        "X-Title": "Hermes Wiki Compiler",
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

    content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
    try:
        parsed: Any = json.loads(content)
    except Exception:
        parsed = {"raw": content}
    if not isinstance(parsed, dict):
        parsed = {"raw": parsed}
    return {
        "ok": True,
        "model": model,
        "runtime": "openrouter",
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "parsed": parsed,
    }


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run OpenRouter remote model for wiki/text tasks")
    parser.add_argument("--mode", choices=sorted(PROMPTS), default="generic")
    parser.add_argument("--title", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--file")
    parser.add_argument("--input-json")
    parser.add_argument("--output")
    parser.add_argument("--max-tokens", type=int, default=int(model_info.get("max_tokens") or 2048))
    parser.add_argument("--timeout", type=int, default=int(model_info.get("request_timeout_seconds") or 120))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.input_json:
        payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        args.title = args.title or str(payload.get("title") or "")
        args.text = args.text or str(payload.get("text") or payload.get("content") or "")

    user_input = _read_input(args)
    if args.dry_run:
        result = {
            "ok": True,
            "model": model_info.get("alias", DEFAULT_MODEL),
            "mode": args.mode,
            "input": user_input,
        }
    else:
        base_url = str(model_info.get("endpoint") or DEFAULT_BASE_URL)
        api_key = str(model_info.get("api_key") or os.environ.get("OPENROUTER_API_KEY", "") or "")
        if not api_key:
            raise RuntimeError("OPENROUTER_API_KEY not set in env or model_info")
        model = str(model_info.get("alias") or DEFAULT_MODEL)
        result = _call_chat(base_url, api_key, model, PROMPTS[args.mode], user_input, args.max_tokens, args.timeout)
        result["mode"] = args.mode

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], {
        "alias": DEFAULT_MODEL,
        "endpoint": DEFAULT_BASE_URL,
        "api_key": DEFAULT_API_KEY,
        "max_tokens": 2048,
        "request_timeout_seconds": 120,
    }))
