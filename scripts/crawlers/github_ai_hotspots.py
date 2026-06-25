#!/usr/bin/env python3
"""Daily GitHub AI hotspot crawler for Rainevo Wiki.

原始 GitHub 搜索结果以 raw json 落盘到 macraw/ai/raw/AI热点与信息/。
铁律：源文档只进 macraw；进 macwiki 必须经 wiki compile 主流程的 LLM 编译。
脚本模板拼出的 compiled md 已停发（不经 LLM 编译不得进 macwiki）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
# raw 落 macraw（源文档仓）；compiled 不再由本脚本生成，须经 wiki compile 主流程编译进 macwiki。
RAW_ROOT = WORKSPACE_ROOT / "skills/rainevo/memory/macraw/ai/raw/AI热点与信息"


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


def main() -> int:
    args = parse_args()
    target = resolve_date(args.target_date)
    repos, raw = collect_repos(target, args.limit_per_query)
    raw_text = json.dumps(raw, ensure_ascii=False, indent=2)

    if args.dry_run:
        print(json.dumps({"date": target.isoformat(), "items": len(repos)}, ensure_ascii=False))
        return 0

    RAW_ROOT.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_ROOT / f"{target.isoformat()}.json"
    raw_path.write_text(raw_text + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "raw_path": str(raw_path), "items": len(repos)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
