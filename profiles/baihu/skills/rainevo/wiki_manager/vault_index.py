#!/usr/bin/env python3
"""Generate structured index.md + hot.md for the Obsidian wiki vault.

Usage:
  python3 skills/rainevo/scripts/index_wiki.py              # full rebuild
  python3 skills/rainevo/scripts/index_wiki.py --hot-only   # only update hot.md
  python3 skills/rainevo/scripts/index_wiki.py --domain ai  # single domain
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import WIKI_ROOT, load_markdown

NOW = datetime.now(timezone.utc)
ICONS = {"finance": "📊", "ai": "🤖", "reading": "📚"}
TYPE_ICONS = {"concept": "💡", "entity": "🏢", "analysis": "🔍", "procedure": "📋", "source-summary": "📄", "risk-alert": "⚠️", "question": "❓"}


def _scan_compiled(domain: str) -> list[dict[str, Any]]:
    """Scan compiled pages for a domain, extract frontmatter + title."""
    compiled_dir = WIKI_ROOT / domain / "compiled"
    if not compiled_dir.exists():
        return []
    pages = []
    for fpath in sorted(compiled_dir.rglob("*.md")):
        if fpath.name in ("index.md", "_index.md", "hot.md", "log.md"):
            continue
        fm, body = load_markdown(fpath)
        rel = fpath.relative_to(WIKI_ROOT).as_posix()
        title = fm.get("title") or fpath.stem
        pages.append({
            "title": title,
            "path": rel,
            "type": fm.get("type", ""),
            "category": fm.get("category", ""),
            "domain": fm.get("domain", domain),
            "confidence": fm.get("confidence", "medium"),
            "status": fm.get("status", "published"),
            "updated": fm.get("updated", ""),
            "sources": fm.get("sources", []),
        })
    return pages


def _build_index(pages: list[dict], domain: str | None = None) -> str:
    """Build markdown index from page list."""
    scope = domain or "全局"
    icon = ICONS.get(domain, "") if domain else ""
    lines = [
        f"---",
        f"type: meta",
        f"title: \"{icon} {scope} Wiki 索引\"",
        f"domain: {domain or 'all'}",
        f"updated: {NOW.replace(microsecond=0).isoformat()}",
        f"generated_by: index_wiki",
        f"---",
        f"",
        f"# {icon} {scope} Wiki 索引",
        f"",
        f"> 自动生成于 {NOW.strftime('%Y-%m-%d %H:%M UTC')}  |  {len(pages)} 个页面",
        f"",
    ]

    if not pages:
        lines.append("暂无编译页面。运行 `wiki.py compile` 开始。")
        return "\n".join(lines)

    if domain is None:
        # Global index: group by domain first
        for dom in ["finance", "ai", "reading"]:
            dom_pages = [p for p in pages if p["domain"] == dom]
            if not dom_pages:
                continue
            dom_icon = ICONS.get(dom, "")
            lines.append(f"## {dom_icon} {dom}")
            lines.append("")
            lines.extend(_group_by_category(dom_pages))
    else:
        lines.extend(_group_by_category(pages))

    # Stats
    gaps = [p for p in pages if p["confidence"] == "low"]
    if gaps:
        lines.append("---")
        lines.append(f"## ⚠️ 低置信页面 ({len(gaps)})")
        for p in gaps:
            lines.append(f"- [[{p['path']}|{p['title']}]] `confidence:low`")

    return "\n".join(lines) + "\n"


def _group_by_category(pages: list[dict]) -> list[str]:
    """Group pages by category, then sub-group by type."""
    lines = []
    by_cat: dict[str, list[dict]] = {}
    for p in pages:
        cat = p["category"] or "未分类"
        by_cat.setdefault(cat, []).append(p)

    for cat in sorted(by_cat.keys()):
        cat_pages = by_cat[cat]
        lines.append(f"### {cat} ({len(cat_pages)})")
        lines.append("")
        # Sub-group by type
        by_type: dict[str, list[dict]] = {}
        for p in cat_pages:
            t = p["type"] or "page"
            by_type.setdefault(t, []).append(p)
        for t in sorted(by_type.keys()):
            t_icon = TYPE_ICONS.get(t, "")
            for p in by_type[t]:
                conf = f" `low`" if p["confidence"] == "low" else ""
                src_count = f" [{len(p['sources'])}]" if p["sources"] else ""
                lines.append(f"- {t_icon} [[{p['path']}|{p['title']}]]{src_count}{conf}")
        lines.append("")
    return lines


def _build_hot(pages: list[dict], domain: str | None = None) -> str:
    """Build hot.md — ~500 word cache of recent context."""
    now = NOW.replace(microsecond=0).isoformat()
    scope = domain or "全局"
    icon = ICONS.get(domain, "") if domain else ""

    # Sort by updated desc, take recent + high confidence first
    scored = sorted(pages, key=lambda p: (p["confidence"] == "low", p["updated"] or ""), reverse=False)
    recent = scored[:15]

    lines = [
        f"---",
        f"type: meta",
        f"title: \"{icon} Hot Cache — {scope}\"",
        f"updated: {now}",
        f"generated_by: index_wiki",
        f"---",
        f"",
        f"# {icon} Hot Cache",
        f"",
        f"> 更新于 {now}  |  {len(pages)} 个页面",
        f"",
        f"## 最近更新",
        f"",
    ]

    for p in recent:
        cat = f"`{p['category']}`" if p["category"] else ""
        lines.append(f"- [[{p['path']}|{p['title']}]] {cat}")

    # Gap markers
    gaps = [p for p in pages if p["confidence"] == "low"]
    if gaps:
        lines.append("")
        lines.append("## ⚠️ 待补全")
        for p in gaps:
            lines.append(f"- [[{p['path']}|{p['title']}]] `confidence:low`")

    # Top sources by reference count
    top_sources = sorted(pages, key=lambda p: len(p["sources"]), reverse=True)[:5]
    if top_sources and any(len(p["sources"]) > 2 for p in top_sources):
        lines.append("")
        lines.append("## 🔗 引用最多的页面")
        for p in top_sources:
            if len(p["sources"]) > 2:
                lines.append(f"- [[{p['path']}|{p['title']}]] ({len(p['sources'])} sources)")

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Generate wiki index and hot cache")
    parser.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
    parser.add_argument("--hot-only", action="store_true")
    args = parser.parse_args(argv)

    domains = ["finance", "ai", "reading"] if args.domain == "all" else [args.domain]
    all_pages = []

    for domain in domains:
        pages = _scan_compiled(domain)
        all_pages.extend(pages)

        if not args.hot_only:
            # Per-domain index
            index_path = WIKI_ROOT / domain / "compiled" / "_index.md"
            index_path.parent.mkdir(parents=True, exist_ok=True)
            index_path.write_text(_build_index(pages, domain), encoding="utf-8")
            print(f"  {domain}/compiled/_index.md ({len(pages)} pages)")

        # Per-domain hot.md
        hot_path = WIKI_ROOT / domain / "compiled" / "hot.md"
        hot_path.write_text(_build_hot(pages, domain), encoding="utf-8")
        print(f"  {domain}/compiled/hot.md")

    if not args.hot_only:
        # Global index
        root_index = WIKI_ROOT / "index.md"
        root_index.write_text(_build_index(all_pages), encoding="utf-8")
        print(f"  index.md ({len(all_pages)} pages total)")

    # Global hot.md
    root_hot = WIKI_ROOT / "hot.md"
    root_hot.write_text(_build_hot(all_pages), encoding="utf-8")
    print(f"  hot.md")

    print(f"\nDone. {len(all_pages)} pages indexed across {len(domains)} domains.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
