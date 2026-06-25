#!/usr/bin/env python3
"""Build a bounded active-recall packet for Rainevo task context."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.scripts.engine import engine_bin

# codebase-memory-mcp section — ARCH_GRAPH path removed, Understand-Anything
# has been replaced by codebase-memory-mcp (MCP server, static binary)
# Set to a path that doesn't exist so .exists() returns False rather than
# raising AttributeError (callers guard with .exists()).
ARCH_GRAPH = Path("/dev/null/ARCH_GRAPH_REMOVED")
DEFAULT_LIMIT = 5
DEFAULT_TIMEOUT = 12


@dataclass(frozen=True)
class RecallQuery:
    query: str
    reason: str


@dataclass
class RecallHit:
    query: str
    title: str
    excerpt: str
    source: str = ""
    score: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return self.source or self.title or self.excerpt[:80]


def extract_terms(task: str, max_terms: int = 8) -> list[str]:
    """Extract compact query terms without requiring an LLM."""
    seen: set[str] = set()
    terms: list[str] = []

    patterns = [
        r"[A-Za-z][A-Za-z0-9_.:/-]{2,}",
        r"[\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9_-]{1,12}",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, task or ""):
            term = match.group(0).strip(".,;:，。；：、()[]{}<>`'\"")
            if not term or term in seen:
                continue
            seen.add(term)
            terms.append(term)
            if len(terms) >= max_terms:
                return terms
    return terms


def build_query_plan(task: str, extra_queries: Sequence[str] | None = None) -> list[RecallQuery]:
    """Build a small, deterministic query bundle for active recall."""
    queries: list[RecallQuery] = []
    normalized_task = " ".join(str(task or "").split())
    if normalized_task:
        queries.append(RecallQuery(normalized_task[:240], "task"))

    terms = extract_terms(normalized_task)
    if terms:
        queries.append(RecallQuery(" ".join(terms[:6]), "terms"))
        for term in terms[:4]:
            if is_useful_term_query(term):
                queries.append(RecallQuery(term[:80], "term"))

    for query in extra_queries or []:
        cleaned = " ".join(str(query or "").split())
        if cleaned:
            queries.append(RecallQuery(cleaned[:240], "extra"))

    deduped: list[RecallQuery] = []
    seen: set[str] = set()
    for item in queries:
        if item.query in seen:
            continue
        seen.add(item.query)
        deduped.append(item)
    return deduped


def is_useful_term_query(term: str) -> bool:
    if len(term) >= 3:
        return True
    return len(term) >= 2 and bool(re.search(r"[\u4e00-\u9fff]", term))


def run_engine_query(query: str, *, limit: int, timeout: int) -> dict[str, Any]:
    cmd = [engine_bin(), "query", query, "--limit", str(limit), "--no-expand", "--detail", "low"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "query": query, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": proc.returncode == 0,
        "query": query,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip()[:1200],
        "returncode": proc.returncode,
    }


def _coerce_hit(query: str, item: Any) -> RecallHit | None:
    if isinstance(item, dict):
        title = str(item.get("title") or item.get("name") or item.get("slug") or item.get("id") or "").strip()
        excerpt = str(item.get("excerpt") or item.get("summary") or item.get("content") or item.get("text") or "").strip()
        source = str(item.get("source") or item.get("path") or item.get("source_memory_id") or item.get("id") or "").strip()
        score_value = item.get("score") or item.get("final_score")
        try:
            score = float(score_value) if score_value is not None else None
        except (TypeError, ValueError):
            score = None
        if title or excerpt or source:
            return RecallHit(query=query, title=title or source, excerpt=excerpt, source=source, score=score, raw=item)
        return None
    text = str(item or "").strip()
    if text:
        return RecallHit(query=query, title=text[:80], excerpt=text)
    return None


def parse_recall_output(query: str, payload: dict[str, Any]) -> list[RecallHit]:
    """Parse JSON engine output when available; fall back to compact text lines."""
    stdout = str(payload.get("stdout") or "").strip()
    if not stdout:
        return []
    try:
        parsed = json.loads(stdout)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        candidates = parsed.get("results") or parsed.get("hits") or parsed.get("data") or []
        if isinstance(candidates, list):
            return [hit for item in candidates if (hit := _coerce_hit(query, item))]
    elif isinstance(parsed, list):
        return [hit for item in parsed if (hit := _coerce_hit(query, item))]

    lines = [
        line.strip()
        for line in stdout.splitlines()
        if line.strip() and line.strip().lower() not in {"no results.", "no results"}
    ]
    return [RecallHit(query=query, title=line[:80], excerpt=line) for line in lines[:5]]


def build_active_recall(
    task: str,
    *,
    extra_queries: Sequence[str] | None = None,
    limit: int = DEFAULT_LIMIT,
    timeout: int = DEFAULT_TIMEOUT,
    runner: Callable[[str, int, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    query_plan = build_query_plan(task, extra_queries)
    runner = runner or (lambda query, limit, timeout: run_engine_query(query, limit=limit, timeout=timeout))

    results: list[dict[str, Any]] = []
    grouped_hits: list[list[RecallHit]] = []
    for item in query_plan:
        payload = runner(item.query, limit, timeout)
        hits = parse_recall_output(item.query, payload)
        grouped_hits.append(hits)
        results.append(
            {
                "query": item.query,
                "reason": item.reason,
                "ok": bool(payload.get("ok")),
                "hit_count": len(hits),
                "error": payload.get("error") or payload.get("stderr") or "",
            }
        )

    merged_hits: list[RecallHit] = []
    seen_keys: set[str] = set()
    max_group_len = max((len(group) for group in grouped_hits), default=0)
    for index in range(max_group_len):
        for group in grouped_hits:
            if index >= len(group):
                continue
            hit = group[index]
            if hit.key in seen_keys:
                continue
            seen_keys.add(hit.key)
            merged_hits.append(hit)
            if len(merged_hits) >= max(1, limit):
                break
        if len(merged_hits) >= max(1, limit):
            break

    return {
        "ok": True,
        "task": task,
        "query_plan": [item.__dict__ for item in query_plan],
        "queries": results,
        "hits": [hit.__dict__ for hit in merged_hits],
        "architecture_graph": str(ARCH_GRAPH) if ARCH_GRAPH.exists() else "",
    }


def format_seed(packet: dict[str, Any]) -> str:
    lines = ["## Rainevo 主动召回"]
    graph = packet.get("architecture_graph")
    if graph:
        lines.append(f"- 架构候选图：`{graph}`；关键结论仍需回源验证。")

    query_plan = packet.get("query_plan") or []
    if query_plan:
        lines.append("- 查询计划：" + "；".join(f"{item.get('reason')}={item.get('query')}" for item in query_plan))

    hits = packet.get("hits") or []
    if not hits:
        lines.append("- 未召回到稳定上下文；按 fail-open 继续。")
        return "\n".join(lines) + "\n"

    lines.append("\n### 召回命中")
    for index, hit in enumerate(hits, start=1):
        title = str(hit.get("title") or hit.get("source") or f"hit-{index}").strip()
        source = str(hit.get("source") or "").strip()
        excerpt = " ".join(str(hit.get("excerpt") or "").split())[:360]
        source_suffix = f" ({source})" if source and source != title else ""
        lines.append(f"{index}. {title}{source_suffix}")
        if excerpt:
            lines.append(f"   - {excerpt}")
    return "\n".join(lines) + "\n"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build bounded active recall context for a Rainevo task")
    parser.add_argument("--task", required=True)
    parser.add_argument("--query", action="append", default=[])
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    packet = build_active_recall(
        args.task,
        extra_queries=args.query,
        limit=max(1, args.limit),
        timeout=max(1, args.timeout),
    )
    if args.json:
        print(json.dumps(packet, ensure_ascii=False, indent=2))
    else:
        print(format_seed(packet), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
