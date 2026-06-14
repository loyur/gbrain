#!/usr/bin/env python3
"""Daily GitHub AI hotspot crawler for Rainevo Wiki."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
WIKI_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/ai"
RAW_ROOT = WIKI_ROOT / "raw/09-AI热点与信息"
COMPILED_ROOT = WIKI_ROOT / "compiled/09-AI热点与信息"


@dataclass(frozen=True)
class RepoItem:
    full_name: str
    url: str
    description: str
    stars: int
    language: str
    updated_at: str
    query: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD，默认当天")
    parser.add_argument("--limit-per-query", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def resolve_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else date.today()


def run_gh_search(query: str, limit: int) -> list[dict[str, Any]]:
    cmd = [
        "gh",
        "search",
        "repos",
        query,
        "--sort",
        "stars",
        "--order",
        "desc",
        "--limit",
        str(limit),
        "--json",
        "fullName,description,stargazersCount,url,updatedAt,language",
    ]
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    proc = subprocess.run(
        cmd,
        cwd=WORKSPACE_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=90,
        check=False,
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh search failed for {query!r}: {proc.stderr.strip() or proc.stdout.strip()}")
    data = json.loads(proc.stdout or "[]")
    return data if isinstance(data, list) else []


def collect_repos(target_date: date, limit_per_query: int) -> tuple[list[RepoItem], dict[str, Any]]:
    day = target_date.isoformat()
    queries = [
        f"llm pushed:>={day}",
        f"agent pushed:>={day}",
        f"mcp pushed:>={day}",
        f"AI pushed:>={day}",
        f"artificial intelligence pushed:>={day}",
        f"large language model pushed:>={day}",
        f"AI created:>={day}",
        f"llm created:>={day}",
    ]
    raw: dict[str, Any] = {"date": day, "generated_at": datetime.now().isoformat(timespec="seconds"), "queries": {}}
    dedup: dict[str, RepoItem] = {}

    for query in queries:
        try:
            rows = run_gh_search(query, limit_per_query)
            raw["queries"][query] = {"ok": True, "items": rows}
        except Exception as exc:  # keep partial report useful
            raw["queries"][query] = {"ok": False, "error": str(exc), "items": []}
            continue
        for row in rows:
            full_name = str(row.get("fullName") or "").strip()
            if not full_name:
                continue
            item = RepoItem(
                full_name=full_name,
                url=str(row.get("url") or f"https://github.com/{full_name}"),
                description=str(row.get("description") or "").strip(),
                stars=int(row.get("stargazersCount") or 0),
                language=str(row.get("language") or "").strip() or "Unknown",
                updated_at=str(row.get("updatedAt") or ""),
                query=query,
            )
            prev = dedup.get(full_name)
            if prev is None or item.stars > prev.stars:
                dedup[full_name] = item

    repos = sorted(dedup.values(), key=lambda item: (item.stars, item.updated_at), reverse=True)
    raw["dedup_count"] = len(repos)
    raw["items"] = [item.__dict__ for item in repos]
    return repos, raw


def keyword_clusters(repos: list[RepoItem]) -> list[tuple[str, int]]:
    keywords = [
        "agent",
        "mcp",
        "llm",
        "rag",
        "inference",
        "model",
        "workflow",
        "evaluation",
        "coding",
        "multimodal",
        "voice",
        "robot",
    ]
    counts: Counter[str] = Counter()
    for repo in repos:
        haystack = f"{repo.full_name} {repo.description}".lower()
        for keyword in keywords:
            if keyword in haystack:
                counts[keyword] += 1
    return counts.most_common()


def render_markdown(target_date: date, repos: list[RepoItem], raw: dict[str, Any]) -> str:
    day = target_date.isoformat()
    generated_at = str(raw.get("generated_at") or "")
    language_counts = Counter(repo.language for repo in repos)
    clusters = keyword_clusters(repos)
    failed_queries = [q for q, payload in raw.get("queries", {}).items() if not payload.get("ok")]

    lines: list[str] = [
        f"# {day} AI 热点与信息",
        "",
        f"> 自动生成：{generated_at}；来源：GitHub CLI 搜索；范围：今日创建或今日更新的 AI/LLM/Agent/MCP 相关仓库。",
        "",
        "## 快速结论",
        "",
        f"- 去重后样本数：{len(repos)}。",
    ]
    if repos:
        lines.append(f"- 最高热度仓库：[{repos[0].full_name}]({repos[0].url})，stars={repos[0].stars}。")
    if clusters:
        lines.append("- 高频主题：" + "、".join(f"{name}({count})" for name, count in clusters[:8]) + "。")
    if language_counts:
        lines.append("- 主要语言：" + "、".join(f"{name}({count})" for name, count in language_counts.most_common(8)) + "。")
    if failed_queries:
        lines.append("- 部分查询失败：" + "；".join(failed_queries[:3]) + "。")

    lines.extend(["", "## 今日仓库样本", ""])
    if not repos:
        lines.append("- 未采集到可用仓库。")
    for idx, repo in enumerate(repos[:30], start=1):
        desc = repo.description or "无描述"
        lines.extend(
            [
                f"### {idx}. [{repo.full_name}]({repo.url})",
                "",
                f"- stars：{repo.stars}",
                f"- language：{repo.language}",
                f"- updated_at：{repo.updated_at}",
                f"- match_query：`{repo.query}`",
                f"- description：{desc}",
                "",
            ]
        )

    lines.extend(
        [
            "## 运行元信息",
            "",
            f"- raw_count：{sum(len(v.get('items', [])) for v in raw.get('queries', {}).values())}",
            f"- dedup_count：{len(repos)}",
            f"- raw_path：`{RAW_ROOT / f'{day}.json'}`",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    target = resolve_date(args.target_date)
    repos, raw = collect_repos(target, args.limit_per_query)
    raw_text = json.dumps(raw, ensure_ascii=False, indent=2)
    md_text = render_markdown(target, repos, raw)

    if args.dry_run:
        print(json.dumps({"date": target.isoformat(), "items": len(repos)}, ensure_ascii=False))
        return 0

    RAW_ROOT.mkdir(parents=True, exist_ok=True)
    COMPILED_ROOT.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_ROOT / f"{target.isoformat()}.json"
    compiled_path = COMPILED_ROOT / f"{target.isoformat()}.md"
    raw_path.write_text(raw_text + "\n", encoding="utf-8")
    compiled_path.write_text(md_text + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "raw_path": str(raw_path), "compiled_path": str(compiled_path), "items": len(repos)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
