#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
"""
Query Understanding - Parse user queries for fusion recall.
路径: /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/query_understanding.py
"""

import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from paths import WORKSPACE_ROOT, MEMORY_DIR

LOGGER = logging.getLogger(__name__)


def _load_dxwx_llm_defaults() -> dict:
    """Load dxwx LLM defaults from workspace env."""
    defaults = {}
    env_path = WORKSPACE_ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, _, val = line.partition("=")
                defaults[key.strip()] = val.strip().strip("'\"")
    return defaults


_DXWX_LLM_DEFAULTS = _load_dxwx_llm_defaults()

SYSTEM_PROMPT = """你是一个查询理解助手。分析用户的查询意图，返回结构化JSON。
只返回JSON，不要其他文字。"""

USER_PROMPT_TEMPLATE = """分析以下查询，返回JSON：
{query}

返回格式：
{{"intent": "hybrid|memory|graph", "entities": [...], "constraints": {{}}, "time_range": null, "reasoning": "..."}}"""


def call_llm(prompt: str, system_prompt: str = None) -> dict:
    """Call the shared Rainevo LLM route."""
    timeout_seconds = max(int(os.environ.get("LLM_TIMEOUT", "30")), 10)
    try:
        from skills.rainevo.core.llm_config import call_llm as call_shared_llm

        result = call_shared_llm(
            prompt,
            system_prompt=system_prompt or "",
            max_tokens=1024,
            temperature=0.1,
            timeout=timeout_seconds,
        )
    except Exception as exc:
        msg = str(exc)
        return {"ok": False, "type": "error", "message": msg, "error": {"type": "exception", "message": msg}}

    if result.get("ok") and result.get("content"):
        model = str(result.get("model") or "")
        provider = model.partition("/")[0] or "unknown"
        return {"ok": True, "type": "ok", "content": str(result["content"]), "provider": provider, "error": None}

    msg = str(result.get("error") or "LLM unavailable")
    return {"ok": False, "type": "error", "message": msg, "error": {"type": "llm_error", "message": msg}}


def parse_query(query: str) -> dict:
    """
    Parse a user query and return a structured FusionQuery dict.
    """
    rule_result = _fast_parse(query)

    llm_result = call_llm(USER_PROMPT_TEMPLATE.format(query=query), SYSTEM_PROMPT)
    if (llm_result.get("ok") is True or llm_result.get("type") == "ok") and llm_result.get("content"):
        raw = llm_result["content"].strip()
        if raw.startswith("```"):
            lines = raw.splitlines()
            cleaned = "\n".join(lines[1:])
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3].strip()
        else:
            cleaned = raw
        try:
            parsed = json.loads(cleaned)
            normalized = _normalize_result(parsed, query)
            return normalized
        except json.JSONDecodeError:
            LOGGER.warning("LLM returned invalid JSON for query parsing")
    else:
        LOGGER.warning("LLM unavailable for query parsing: %s", llm_result.get("message", ""))

    # Fallback to rule-based
    return rule_result


def _fast_parse(query: str) -> dict:
    """
    Fast rule-based query parsing.
    """
    result = {
        "raw_query": query,
        "entities": [],
        "constraints": {},
        "intent": "hybrid",
        "time_range": None,
        "reasoning": "",
    }

    # Known persons
    known_persons = {"白起", "张良", "项羽", "卧龙", "主公"}
    known_projects = {"大象无形", "大音希声", "rainevo", "dxwx", "dayinxisheng"}

    for person in known_persons:
        if person in query:
            result["entities"].append({"name": person, "type": "Person"})

    for proj in known_projects:
        if proj.lower() in query.lower():
            result["entities"].append({"name": proj, "type": "Project"})

    # Status patterns
    status_map = {"待[做办]": "pending", "进行中": "in_progress", "已完成": "done"}
    for pattern, status in status_map.items():
        if re.search(pattern, query):
            result["constraints"]["status"] = status

    # Time patterns
    time_map = {"今天": "today", "本周": "this_week", "上周": "last_week", "最近": "recent"}
    for tr in time_map:
        if tr in query:
            result["time_range"] = time_map[tr]

    if not query.islower() and not query:
        result["intent"] = "hybrid"

    return result


def _normalize_result(parsed: dict, raw_query: str) -> dict:
    """Normalize LLM output to a consistent structure."""
    return {
        "raw_query": raw_query,
        "entities": parsed.get("entities", []),
        "constraints": parsed.get("constraints", {}),
        "intent": parsed.get("intent", "hybrid"),
        "time_range": parsed.get("time_range"),
        "reasoning": parsed.get("reasoning", ""),
    }


def cmd_parse(args):
    """CLI entry for query parsing."""
    query = args.query if hasattr(args, "query") else str(args)
    result = parse_query(query)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Parse a query for fusion recall")
    parser.add_argument("query", help="Query to parse")
    args = parser.parse_args()
    cmd_parse(args)


if __name__ == "__main__":
    main()
