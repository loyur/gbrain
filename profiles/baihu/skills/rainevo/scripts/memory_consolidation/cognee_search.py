#!/usr/bin/env python3
"""
cognee_search.py — cognee 知识图谱检索 CLI

封装 cognee.recall() 为标准化命令行接口，供 OpenClaw exec / cron 调用。

Usage:
  # 基本检索（默认 L1，top 5）
  python3 skills/rainevo/scripts/memory_consolidation/cognee_search.py "持仓 科技股 2026"

  # 指定层级
  python3 skills/rainevo/scripts/memory_consolidation/cognee_search.py "持仓规则" --level 2
  python3 skills/rainevo/scripts/memory_consolidation/cognee_search.py "MEMORY.md" --level 3

  # 指定 top_k
  python3 skills/rainevo/scripts/memory_consolidation/cognee_search.py "AI agent" --top-k 10

  # JSON 输出（适合程序化消费）
  python3 skills/rainevo/scripts/memory_consolidation/cognee_search.py "趋势评分" --json

Level 映射:
  L1 (默认): top_k=5，只返回标题 + 摘要（各 80 字截断）
  L2:        top_k=10，返回标题 + 完整摘要
  L3:        top_k=20，返回全部内容

路径:
  /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/cognee_search.py
依赖:
  cognee: dxwx/.venv-cognee/bin/python
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
_DXWX_ENV = _WORKSPACE_ROOT / "dxwx" / ".env"
_OPENCLAW_ENV = _WORKSPACE_ROOT.parent / ".env"

# Load dxwx .env before any cognee imports (needed for LLM API keys)
if _DXWX_ENV.exists():
    from dotenv import load_dotenv
    load_dotenv(_DXWX_ENV, override=True)
if _OPENCLAW_ENV.exists():
    from dotenv import load_dotenv
    load_dotenv(_OPENCLAW_ENV, override=False)

# Suppress cognee verbose logs by default
logging.basicConfig(level=logging.WARNING)
# But keep our own logs
_logger = logging.getLogger("cognee_search")
_logger.setLevel(logging.INFO)

# Level configs
_LEVEL_CONFIG = {
    1: {"top_k": 5, "max_text": 80, "label": "L1"},
    2: {"top_k": 10, "max_text": 300, "label": "L2"},
    3: {"top_k": 20, "max_text": -1, "label": "L3"},
}


def _extract_text(result: Any) -> str:
    """Extract text from a cognee recall result."""
    # cognee results can be dicts or objects
    if isinstance(result, dict):
        return result.get("text", result.get("content", str(result)))
    # Try common attributes
    for attr in ("text", "content", "value", "description"):
        val = getattr(result, attr, None)
        if val and isinstance(val, str):
            return val
    return str(result)


def _extract_score(result: Any) -> float | None:
    """Extract relevance score from a cognee recall result."""
    if isinstance(result, dict):
        return result.get("score", result.get("relevance_score"))
    return getattr(result, "score", getattr(result, "relevance_score", None))


def _extract_metadata(result: Any) -> Dict[str, Any]:
    """Extract metadata from a cognee recall result."""
    if isinstance(result, dict):
        return {k: v for k, v in result.items() if k not in ("text", "content")}
    meta = {}
    for attr in ("id", "type", "dataset_name", "created_at", "metadata"):
        val = getattr(result, attr, None)
        if val is not None:
            meta[attr] = val
    return meta


def _truncate(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[:max_chars] + "…"


async def _search(query: str, top_k: int = 5) -> List[Any]:
    """Run cognee recall and return results."""
    from cognee import recall
    from cognee.infrastructure.llm.config import get_llm_config

    # Configure cognee LLM to use MiniMax first, OpenCode as fallback.
    # cognee reads llm_api_key/llm_endpoint from dynaconf, set via env vars
    cfg = get_llm_config()
    if cfg.llm_api_key is None:
        minimax_key = os.environ.get("MINIMAX_API_KEY", "")
        opencode_key = os.environ.get("OPENCODE_API_KEY", "")
        if minimax_key:
            api_key = minimax_key
            base_url = os.environ.get("MINIMAX_OPENAI_BASE_URL", "https://api.minimaxi.com/v1")
            model = os.environ.get("MINIMAX_MODEL", "MiniMax-M2.7")
        elif opencode_key:
            api_key = opencode_key
            base_url = os.environ.get("OPENCODE_BASE_URL", "https://opencode.ai/zen/go/v1")
            model = os.environ.get("OPENCODE_MODEL", "deepseek-v4-flash")
        else:
            api_key = os.environ.get("OPENAI_API_KEY", "")
            base_url = os.environ.get("OPENAI_BASE_URL", "")
            model = os.environ.get("OPENAI_MODEL", "MiniMax-M2.7")
        if api_key:
            cfg.llm_api_key = api_key
            os.environ["COGNEE_LLM_API_KEY"] = api_key
        if base_url:
            cfg.llm_endpoint = base_url
            os.environ["COGNEE_LLM_ENDPOINT"] = base_url
            cfg.llm_model = model

    results = await recall(query_text=query, top_k=top_k)
    return results


def format_results(results: List[Any], level: int, max_text: int) -> str:
    """Format search results as human-readable text."""
    if not results:
        return f"[{_LEVEL_CONFIG[level]['label']}] No results found."

    lines = [f"[{_LEVEL_CONFIG[level]['label']}] {len(results)} result(s) for query:"]
    lines.append("")

    for i, r in enumerate(results, 1):
        text = _extract_text(r)
        score = _extract_score(r)
        score_str = f" (score={score:.3f})" if score is not None else ""
        truncated = _truncate(text, max_text)
        lines.append(f"  {i}.{score_str}")
        lines.append(f"    {truncated}")
        lines.append("")

    return "\n".join(lines)


def format_results_json(results: List[Any], level: int) -> str:
    """Format search results as JSON."""
    output = {
        "level": _LEVEL_CONFIG[level]["label"],
        "count": len(results),
        "results": [],
    }
    for r in results:
        entry: Dict[str, Any] = {
            "text": _extract_text(r),
            "score": _extract_score(r),
        }
        meta = _extract_metadata(r)
        if meta:
            entry["metadata"] = meta
        output["results"].append(entry)

    return json.dumps(output, ensure_ascii=False, indent=2, default=str)


def main():
    parser = argparse.ArgumentParser(
        description="cognee 知识图谱检索 CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Level mapping:\n  L1 (default): top 5,  truncated summaries\n  L2:        top 10, full summaries\n  L3:        top 20, full content",
    )
    parser.add_argument("query", nargs="?", default="", help="Search query text")
    parser.add_argument(
        "--level", "-l",
        type=int, choices=[1, 2, 3], default=1,
        help="Recall level (1=compact, 2=summary, 3=full). Default: 1",
    )
    parser.add_argument(
        "--top-k", "-k",
        type=int, default=None,
        help="Override top_k (default per level: 5/10/20)",
    )
    parser.add_argument(
        "--json", "-j",
        action="store_true", dest="json_output",
        help="Output as JSON",
    )

    args = parser.parse_args()

    if not args.query:
        parser.print_help()
        sys.exit(1)

    cfg = _LEVEL_CONFIG[args.level]
    top_k = args.top_k if args.top_k is not None else cfg["top_k"]
    max_text = cfg["max_text"]

    _logger.info("Searching cognee: query=%r level=%s top_k=%d", args.query, cfg["label"], top_k)

    try:
        results = asyncio.run(_search(args.query, top_k=top_k))
    except Exception as e:
        _logger.error("cognee recall failed: %s", e)
        print(f"ERROR: cognee recall failed: {e}", file=sys.stderr)
        sys.exit(1)

    if args.json_output:
        print(format_results_json(results, args.level))
    else:
        print(format_results(results, args.level, max_text))


if __name__ == "__main__":
    main()
