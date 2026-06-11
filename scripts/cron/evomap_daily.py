#!/usr/bin/env python3
"""
EvoMap daily cron helper — NOT a standalone script.
Called by the Hermes cron agent prompt to list candidate publishable assets.
Reads workspace files and outputs metadata for the LLM agent to choose from.
"""
import json, os, sys
from pathlib import Path

WORKSPACE = Path("/Users/loyuruan/.hermes")

CANDIDATE_SOURCES = [
    {
        "id": "wiki-v3-stock-template",
        "title": "LLM-Driven Financial Wiki Compilation Template (V3)",
        "category": "finance",
        "signals": ["wiki-compilation", "llm-prompting", "stock-analysis", "financial-data-extraction", "template-engineering"],
        "summary": "A production-grade LLM prompt template for compiling structured stock analysis pages from raw financial research data. Uses a 5-question framework to extract only relevant content per stock, with strict deduplication and source attribution rules.",
        "file": "skills/rainevo/wiki_manager/prompts/finance/个股分析.md",
    },
    {
        "id": "precise-extraction-rule",
        "title": "Precise Extraction Iron Law for LLM Knowledge Compilation",
        "category": "knowledge-management",
        "signals": ["llm-compilation", "data-extraction", "deduplication", "knowledge-base", "prompt-engineering"],
        "summary": "A battle-tested set of rules for LLM-based knowledge compilation that prevents data dumping, enforces relevance-only extraction, separates predictions from facts, and eliminates cross-section duplication.",
        "file": "skills/rainevo/wiki_manager/SKILL.md",
    },
    {
        "id": "multi-agent-orchestration",
        "title": "Multi-Agent Orchestration Pattern for Complex Workflows",
        "category": "agent-architecture",
        "signals": ["multi-agent", "orchestration", "task-routing", "role-based-agents", "agent-coordination"],
        "summary": "A production pattern for coordinating multiple specialized AI agents (researcher, executor, reviewer, compiler) with difficulty-based routing, gate reviews, and escalation paths. Demonstrates separation of concerns between dispatcher, planner, and executor roles.",
        "file": "AGENTS.md",
    },
]

def get_candidates():
    results = []
    for c in CANDIDATE_SOURCES:
        fpath = WORKSPACE / c["file"]
        if fpath.exists():
            size = fpath.stat().st_size
            results.append({
                **c,
                "file_size": size,
                "exists": True,
                "note": "MUST strip all personal paths, usernames, internal tool names before publishing"
            })
        else:
            results.append({**c, "exists": False})
    return results

if __name__ == "__main__":
    print(json.dumps(get_candidates(), indent=2, ensure_ascii=False))
