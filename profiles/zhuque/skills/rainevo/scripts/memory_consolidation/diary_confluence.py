#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
"""
Step 5: Multi-Agent Diary Confluence — aggregate per-agent diaries into unified memory.

Usage:
  # Confluence: merge all agent diaries into unified memory
  python3 skills/rainevo/scripts/memory_consolidation/diary_confluence.py merge --query "trading decision"

  # List all agent diaries
  python3 skills/rainevo/scripts/memory_consolidation/diary_confluence.py list

  # Show agent diary summary
  python3 skills/rainevo/scripts/memory_consolidation/diary_confluence.py summary --agent xiangyu

Canonical path: /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/diary_confluence.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
sys.path.insert(0, str(_WORKSPACE_ROOT))
sys.path.insert(0, str(_SCRIPT_DIR))

from paths import WORKSPACE_ROOT

LOGGER = logging.getLogger("diary_confluence")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

# Known agent IDs
KNOWN_AGENTS = {
    "xiangyu": "项羽 — 编程/代码/配置执行",
    "baiqi": "白起 — 复核/研究/验收",
    "main": "卧龙 — 主会话/调度中枢",
    "dxwx": "大象无形 — 情绪扫描/新闻分析",
    "dayinxisheng": "大音希声 — 持仓分析/风险提示",
    "rainevo": "rainevo — 记忆进化系统",
}

# Source types that represent diary entries
DIARY_SOURCE_TYPES = {
    "daily_memory",
    "memory_md",
    "event",
    "manual",
    "weekly_distill",
}


def _load_agent_memories(
    agent_id: Optional[str] = None,
    limit: int = 500,
    source_types: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Load recent agent memories through gbrain-backed fusion recall."""
    try:
        from skills.rainevo.scripts.memory_consolidation.fusion_recall import gbrain_search
    except Exception as exc:
        LOGGER.warning("gbrain recall unavailable for diary confluence: %s", exc)
        return []

    query = agent_id or "agent diary memory"
    raw_hits = gbrain_search(query, limit=limit, command="query")
    memories: List[Dict[str, Any]] = []
    for hit in raw_hits:
        metadata = dict(hit.get("metadata") or {})
        if agent_id and str(metadata.get("agent_id") or "") not in ("", agent_id):
            continue
        if source_types and str(metadata.get("source_type") or "") not in source_types:
            continue
        memories.append({
            "memory_id": hit.get("id") or hit.get("source_memory_id") or "",
            "text": hit.get("memory") or hit.get("text") or "",
            "metadata": metadata,
            "created_at": metadata.get("created_at") or "",
            "agent_id": metadata.get("agent_id", agent_id or "unknown"),
        })
    return memories


def list_agents() -> Dict[str, Dict[str, Any]]:
    """List known agents; counts are unavailable without a full gbrain scan."""
    return {
        "known": {
            aid: {"role": role, "memory_count": 0, "latest": ""}
            for aid, role in KNOWN_AGENTS.items()
        },
        "unknown": {"memory_count": 0, "latest": ""},
    }

def agent_summary(agent_id: str, limit: int = 50) -> Dict[str, Any]:
    """Get a summary of a specific agent's diary."""
    memories = _load_agent_memories(agent_id=agent_id, limit=limit)
    if not memories:
        return {"agent_id": agent_id, "count": 0, "memories": []}

    # Build summary stats
    source_types: Dict[str, int] = defaultdict(int)
    for mem in memories:
        src = mem["metadata"].get("source_type", "unknown")
        source_types[src] += 1

    # Recent entries
    recent = sorted(memories, key=lambda m: m.get("created_at") or "")[-10:]

    return {
        "agent_id": agent_id,
        "role": KNOWN_AGENTS.get(agent_id, "unknown"),
        "total_count": len(memories),
        "source_types": dict(source_types),
        "recent_entries": [
            {
                "memory_id": m["memory_id"],
                "text": m["text"][:150],
                "created_at": m["created_at"],
                "source_type": m["metadata"].get("source_type", ""),
            }
            for m in reversed(recent)
        ],
    }


def confluence_across_agents(
    query: str,
    agents: Optional[List[str]] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Merge memories across multiple agents into a unified confluence view.

    When multiple agents have recorded different perspectives on the same event,
    confluence reveals the full picture.
    """
    target_agents = agents or list(KNOWN_AGENTS.keys())

    # Load memories for all target agents
    all_memories_by_agent: Dict[str, List[Dict[str, Any]]] = {}
    for agent_id in target_agents:
        memories = _load_agent_memories(agent_id=agent_id, limit=limit)
        if memories:
            all_memories_by_agent[agent_id] = memories

    if not all_memories_by_agent:
        return []

    # Find memories that appear in multiple agents' diaries (shared events)
    # Group by source_memory_id or text similarity
    smid_to_memories: Dict[str, List[Dict[str, Any]]] = {}
    for agent_id, memories in all_memories_by_agent.items():
        for mem in memories:
            smid = mem["metadata"].get("source_memory_id") or ""
            if smid:
                smid_to_memories.setdefault(smid, []).append(mem)

    # Confluence = memories shared by multiple agents OR high-relevance per-agent entries
    confluence: List[Dict[str, Any]] = []

    # Add multi-agent shared memories (strong confluence signal)
    for smid, memories in smid_to_memories.items():
        if len(memories) >= 2:
            agent_ids = list({m["agent_id"] for m in memories})
            confluence.append({
                "type": "shared",
                "source_memory_id": smid,
                "agents": agent_ids,
                "text": memories[0]["text"][:200],
                "created_at": memories[0]["created_at"],
                "perspectives": [
                    {
                        "agent_id": m["agent_id"],
                        "text": m["text"][:200],
                    }
                    for m in memories
                ],
            })

    # Add top per-agent memories if confluence is thin
    if len(confluence) < limit:
        for agent_id, memories in all_memories_by_agent.items():
            for mem in memories[:5]:
                smid = mem["metadata"].get("source_memory_id") or ""
                already_shared = any(
                    c.get("source_memory_id") == smid and smid
                    for c in confluence
                )
                if not already_shared:
                    confluence.append({
                        "type": "agent_solo",
                        "source_memory_id": smid,
                        "agents": [agent_id],
                        "text": mem["text"][:200],
                        "created_at": mem["created_at"],
                        "perspectives": [
                            {
                                "agent_id": mem["agent_id"],
                                "text": mem["text"][:200],
                            }
                        ],
                    })
                    if len(confluence) >= limit:
                        break
            if len(confluence) >= limit:
                break

    # Sort: shared first, then by recency
    confluence.sort(key=lambda c: (c["type"] == "shared", c["created_at"]), reverse=True)
    return confluence[:limit]


# ── CLI commands ──────────────────────────────────────────────────────────────


def cmd_list(args) -> None:
    """List all agent diaries."""
    result = list_agents()
    print("📋 Multi-Agent Diary Overview\n")

    known = result.get("known", {})
    unknown = result.get("unknown", {})

    print(f"{'Agent':<20} {'Role':<35} {'Count':<8} {'Latest'}")
    print("-" * 80)
    for agent_id, info in known.items():
        print(f"{agent_id:<20} {info['role']:<35} {info['memory_count']:<8} {info['latest'][:10]}")
    if unknown.get("memory_count", 0) > 0:
        print(f"{'unknown':<20} {'unknown agent':<35} {unknown['memory_count']:<8} {unknown['latest'][:10]}")


def cmd_summary(args) -> None:
    """Show summary for a specific agent."""
    result = agent_summary(args.agent, limit=args.limit)
    print(f"📊 Agent Diary: {args.agent}")
    if result["role"]:
        print(f"   Role: {result['role']}")
    print(f"   Total memories: {result['total_count']}")
    print(f"   Source types: {result['source_types']}")
    print(f"\nRecent entries:")
    for entry in result.get("recent_entries", []):
        print(f"  [{entry['created_at'][:10]}] [{entry['source_type']}] {entry['text'][:100]}")


def cmd_merge(args) -> None:
    """Merge memories across agents."""
    agents = args.agents.split(",") if args.agents else None
    confluence = confluence_across_agents(
        query=args.query or "",
        agents=agents,
        limit=args.limit,
    )

    if not confluence:
        print(f"🔍 No confluence found for query: {args.query or '(all)'}")
        return

    print(f"🔍 Multi-Agent Confluence ({len(confluence)} results)\n")
    for i, item in enumerate(confluence, 1):
        agents_str = ", ".join(item["agents"])
        badge = "🔗" if item["type"] == "shared" else "📝"
        print(f"{i}. {badge} [{item['type']}] agents={agents_str}")
        print(f"   {item['text'][:120]}")
        if len(item.get("perspectives", [])) > 1:
            print(f"   Multi-perspective ({len(item['perspectives'])} agents):")
            for p in item["perspectives"]:
                print(f"     [{p['agent_id']}]: {p['text'][:80]}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Multi-Agent Diary Confluence — aggregate per-agent diaries (Step 5)"
    )
    subparsers = parser.add_subparsers(dest="command", help="命令")

    list_parser = subparsers.add_parser("list", help="列出所有 agent diaries")
    list_parser.set_defaults(func=cmd_list)

    summary_parser = subparsers.add_parser("summary", help="查看指定 agent diary")
    summary_parser.add_argument("--agent", required=True, help="Agent ID (e.g. xiangyu, baiqi)")
    summary_parser.add_argument("--limit", type=int, default=50, help="记忆条数上限")
    summary_parser.set_defaults(func=cmd_summary)

    merge_parser = subparsers.add_parser("merge", help="跨 agent 汇流合并")
    merge_parser.add_argument("--query", default="", help="查询字符串（可选）")
    merge_parser.add_argument("--agents", default="", help="Agent ID 列表，逗号分隔（默认全部）")
    merge_parser.add_argument("--limit", type=int, default=20, help="结果上限")
    merge_parser.set_defaults(func=cmd_merge)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)
    args.func(args)


if __name__ == "__main__":
    main()
