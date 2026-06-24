#!/usr/bin/env python3
"""Read-only Ollama helper for local preflight and prescan tasks.

Migrated from skills/localmodel/runtime/llama_task_helper.py on 2026-06-14.
2026-06-24: underlying backend migrated from standalone llama-server (:18085)
to Ollama (:11434, alias qwen27b, GGUF-on-MLX).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
import os
from typing import Any


WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "qwen27b"

PROMPTS: dict[str, str] = {
    "log-summary": (
        "你是 Hermes 的日志压缩助手。只做摘要，不执行修复。"
        "顶层必须是 JSON 对象。输出严格 JSON：summary, key_findings, risk_points, open_questions, "
        "change_impact, suggested_next_actions, confidence。"
    ),
    "wiki-news": (
        "你是 Hermes 的本地 Wiki 预处理助手。只做候选提取，不写最终 wiki。"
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
        "symbols 和 industries 放在输出开头，不要在尾部展开消耗 token。"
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
    "qinglong-plan": (
        "你是 Hermes 的执行预案助手。只输出计划，不执行命令、不改文件。"
        "顶层必须是 JSON 对象。输出严格 JSON：plan, risk_points, verification, forbidden_actions, "
        "commit_scope, confidence。"
    ),
    "review-prescan": (
        "你是 Hermes 的 review 预扫助手。只找 bug/风险/回归/测试缺口。"
        "顶层必须是 JSON 对象。输出严格 JSON：findings, risk_level, evidence, suggested_checks, confidence。"
    ),
    "simple-exec": (
        "你是 Hermes 的简单任务边界判断助手。只判断是否适合执行，不执行。"
        "顶层必须是 JSON 对象。输出严格 JSON：eligible, tier, allowed_actions, forbidden_actions, "
        "target_files, max_files, max_diff_lines, verification, baihu_review_required, "
        "baihu_commit_allowed, qinglong_commit_required, rationale。"
    ),
    "commit-summary": (
        "你是 Hermes 的 commit 摘要助手。只总结变更和缺失验证。"
        "顶层必须是 JSON 对象。输出严格 JSON：file_changes, impacted_domains, risk_level, regression_risk, "
        "verification_plan, suggested_blockers, confidence。"
    ),
    "generic": "你是 Hermes 的本地摘要助手。顶层必须是 JSON 对象。输出严格 JSON：summary, candidates, risks, evidence, confidence。",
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


def _healthy(base_url: str) -> bool:
    # Ollama has no /health; probe /v1/models instead.
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/models", timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_server(base_url: str, no_auto_start: bool) -> None:
    if _healthy(base_url):
        return
    if no_auto_start:
        raise RuntimeError(f"Ollama service is not healthy: {base_url}")
    # Ollama.app is a resident service (auto-started at login); there is no script
    # to launch it. Attempt `ollama serve` as a best-effort fallback so callers in
    # a non-GUI/headless context can still recover, otherwise surface a clear hint.
    try:
        subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (FileNotFoundError, OSError):
        raise RuntimeError(
            f"Ollama service is not healthy: {base_url}. Start Ollama.app (or `ollama serve`)."
        )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if _healthy(base_url):
            return
        time.sleep(2)
    raise RuntimeError(f"Ollama service is not healthy: {base_url}. Start Ollama.app (or `ollama serve`).")


def _call_chat(base_url: str, model: str, system_prompt: str, user_input: str, max_tokens: int) -> dict[str, Any]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
        "response_format": {"type": "json_object"},
        # Qwen3.6 关思考：v1 接口靠 reasoning_effort:none（实测 2026-06-24，
        # Ollama 0.30.9 有效）。本 skill 全是只读预检/摘要，不需要思考，
        # 默认关掉以省 token 和时间（30s-4min → 数秒）。
        "reasoning_effort": "none",
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = json.loads(resp.read().decode("utf-8"))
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
        "runtime": "ollama",
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "parsed": parsed,
    }


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run Ollama read-only preflight helper")
    parser.add_argument("--mode", choices=sorted(PROMPTS), default="generic")
    parser.add_argument("--title", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--file")
    parser.add_argument("--input-json")
    parser.add_argument("--output")
    parser.add_argument("--max-tokens", type=int, default=int(model_info.get("max_tokens") or 700))
    parser.add_argument("--no-auto-start", action="store_true")
    parser.add_argument("--keep-server", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.input_json:
        payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        args.title = args.title or str(payload.get("title") or "")
        args.text = args.text or str(payload.get("text") or payload.get("content") or "")

    user_input = _read_input(args)
    if args.dry_run:
        result = {"ok": True, "model": model_info.get("alias", DEFAULT_MODEL), "mode": args.mode, "input": user_input}
    else:
        base_url = str(model_info.get("endpoint") or DEFAULT_BASE_URL)
        model = str(model_info.get("alias") or DEFAULT_MODEL)
        _ensure_server(base_url, args.no_auto_start)
        result = _call_chat(base_url, model, PROMPTS[args.mode], user_input, args.max_tokens)
        if model_info.get("runtime"):
            result["runtime"] = str(model_info["runtime"])
        result["mode"] = args.mode

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], {"alias": DEFAULT_MODEL, "endpoint": DEFAULT_BASE_URL}))
