from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    from .core import WIKI_ROOT, dump_markdown, get_domain_config, load_markdown, markdown_title, slugify, today_str
except ImportError:  # pragma: no cover - direct script execution
    WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
    if str(WORKSPACE_ROOT) not in sys.path:
        sys.path.insert(0, str(WORKSPACE_ROOT))
    from skills.rainevo.wiki_manager.core import (  # type: ignore
        WIKI_ROOT,
        dump_markdown,
        get_domain_config,
        load_markdown,
        markdown_title,
        slugify,
        today_str,
    )


SUPPORTED_DOMAINS = ("ai", "finance", "reading")


def _compiled_files(domain: str) -> list[Path]:
    domains = SUPPORTED_DOMAINS if domain == "all" else (domain,)
    files: list[Path] = []
    for item in domains:
        config = get_domain_config(item)
        if config.compiled_dir.exists():
            files.extend(
                path
                for path in config.compiled_dir.rglob("*.md")
                if path.is_file() and path.name not in {"index.md", "log.md"}
            )
    return sorted(files)


def _wiki_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(WIKI_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _plain_excerpt(body: str, topic: str, limit: int = 260) -> str:
    text = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    text = re.sub(r"^#+\s+", "", text, flags=re.M)
    text = re.sub(r"\s+", " ", text).strip()
    idx = text.lower().find(topic.lower())
    if idx < 0:
        return text[:limit]
    start = max(0, idx - 80)
    return text[start:start + limit].strip()


def _score(topic: str, path: Path, frontmatter: dict[str, Any], body: str) -> int:
    needle = topic.lower()
    title = markdown_title(frontmatter, body, path.stem)
    score = 0
    if needle in path.stem.lower():
        score += 20
    if needle in title.lower():
        score += 30
    if needle in json.dumps(frontmatter, ensure_ascii=False).lower():
        score += 10
    score += min(body.lower().count(needle), 10)
    return score


def _search_compiled(topic: str, domain: str, limit: int = 6) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for path in _compiled_files(domain):
        try:
            frontmatter, body = load_markdown(path)
        except Exception:
            continue
        score = _score(topic, path, frontmatter, body)
        if score <= 0:
            continue
        hits.append({
            "path": _wiki_relative(path),
            "title": markdown_title(frontmatter, body, path.stem),
            "category": frontmatter.get("category", ""),
            "score": score,
            "excerpt": _plain_excerpt(body, topic),
            "frontmatter": frontmatter,
        })
    return sorted(hits, key=lambda item: (-int(item["score"]), item["path"]))[:limit]


def _gbrain_search(topic: str, limit: int = 5) -> list[dict[str, Any]]:
    try:
        hermes_cli = os.environ.get("HERMES_CLI", "/opt/homebrew/bin/hermes")
        completed = subprocess.run(
            [hermes_cli, "gbrain", "query", topic, "--json", "--limit", str(limit)],
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:
        return []
    if completed.returncode != 0 or not completed.stdout.strip():
        return []
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return []
    items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)][:limit]


def _answer_from_hits(topic: str, hits: list[dict[str, Any]]) -> str:
    if not hits:
        return f"未在 compiled Wiki 中找到与「{topic}」直接相关的页面。"
    primary = hits[0]
    fm = primary.get("frontmatter") if isinstance(primary.get("frontmatter"), dict) else {}
    lines = [
        f"「{topic}」最相关页面是《{primary['title']}》。",
        f"基础信息：domain={fm.get('domain', '') or 'unknown'}，category={primary.get('category', '') or '未分类'}，updated={fm.get('updated', '') or 'unknown'}。",
    ]
    if fm.get("stock_code") or fm.get("stock_name"):
        lines.append(f"个股信息：{fm.get('stock_code', '')} {fm.get('stock_name', '')}".strip())
    if primary.get("excerpt"):
        lines.append(f"摘要：{primary['excerpt']}")
    if len(hits) > 1:
        related = "、".join(hit["title"] for hit in hits[1:4])
        lines.append(f"相关页面：{related}")
    return "\n".join(lines)


def wiki_query(topic: str, domain: str = "all") -> dict[str, Any]:
    """Search compiled Wiki pages and return a concise answer with citations."""
    if domain != "all" and domain not in SUPPORTED_DOMAINS:
        raise ValueError(f"unsupported domain: {domain}")
    hits = _search_compiled(topic, domain)
    gbrain_hits = _gbrain_search(topic)
    citations = [
        {"title": hit["title"], "path": hit["path"], "score": hit["score"]}
        for hit in hits
    ]
    return {
        "topic": topic,
        "domain": domain,
        "answer": _answer_from_hits(topic, hits),
        "citations": citations,
        "gbrain": gbrain_hits,
    }


def record_query_answer(topic: str, answer: str | dict[str, Any], domain: str = "ai") -> Path:
    """Manually record a useful query answer as raw material for later compilation."""
    if domain not in SUPPORTED_DOMAINS:
        raise ValueError(f"unsupported domain: {domain}")
    raw_dir = WIKI_ROOT / domain / "raw" / "query_results"
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{today_str()}-{slugify(topic)}.md"
    answer_text = json.dumps(answer, ensure_ascii=False, indent=2) if isinstance(answer, dict) else str(answer)
    frontmatter = {
        "title": f"Query Result - {topic}",
        "type": "source-summary",
        "domain": domain,
        "category": "记忆系统" if domain == "ai" else None,
        "sources": [],
        "provenance": {"workflow": "wiki_query.record_query_answer", "topic": topic},
        "created": today_str(),
        "updated": today_str(),
        "status": "draft",
        "confidence": "medium",
        "generated_by": "wiki_query",
    }
    path.write_text(dump_markdown(frontmatter, f"# Query Result - {topic}\n\n{answer_text}\n"), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query compiled rainevo Wiki pages")
    parser.add_argument("topic")
    parser.add_argument("--domain", choices=[*SUPPORTED_DOMAINS, "all"], default="all")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = wiki_query(args.topic, domain=args.domain)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(result["answer"])
        print("\n引用来源:")
        for citation in result["citations"]:
            print(f"- {citation['title']} — {citation['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
