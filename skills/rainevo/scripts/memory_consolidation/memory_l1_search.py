#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
memory_l1_search.py — L1/L2/L3 渐进式记忆检索

渐进式披露（Progressive Disclosure）：
  L1（默认）: 紧凑 ID + 标题列表，token 消耗 < 200
  L2（按需）: 时间上下文 + 实体关联 + 一句话总结
  L3（按需）: 完整内容（等价 memory_get）

由于 Hermes 原生 memory_search 是编译后的工具，无法直接修改其实现。
本脚本作为 wrapper 层，读取 MEMORY.md + memory/*.md 构建本地索引，
提供分层检索接口供 agent 调用。

Usage:
  # L1: 紧凑列表（默认）
  python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py "持仓规则"

  # L2: 带摘要的详情
  python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py "持仓规则" --level 2

  # L3: 完整内容
  python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py "MEMORY.md" --level 3

  # 重建索引
  python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py --reindex

  # 查看索引状态
  python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py --status
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]
_MEMORY_DIR = _WORKSPACE_ROOT / "memory"
_MEMORY_MD = _WORKSPACE_ROOT / "MEMORY.md"
_INDEX_CACHE = _WORKSPACE_ROOT / "state" / "rainevo" / "memory_l1_index.json"

# ── Token estimation (Chinese: ~1.5 chars per token, English: ~4 chars per token) ──

def _estimate_tokens(text: str) -> int:
    """Rough token count estimation."""
    cn_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    en_chars = len(text) - cn_chars
    return int(cn_chars / 1.5 + en_chars / 4)


# ── Simple keyword scoring (no embedding dependency) ─────────────────────────

def _tokenize(text: str) -> List[str]:
    """Simple tokenizer for Chinese + English text."""
    tokens: List[str] = []
    # Extract Chinese bigrams
    cn_text = re.findall(r'[\u4e00-\u9fff]+', text)
    for segment in cn_text:
        tokens.append(segment)
        if len(segment) > 1:
            for i in range(len(segment) - 1):
                tokens.append(segment[i:i+2])
    # Extract English words
    en_words = re.findall(r'[A-Za-z0-9_]+', text.lower())
    tokens.extend(en_words)
    return tokens


def _score_match(query_tokens: List[str], doc_tokens: List[str]) -> float:
    """Simple overlap-based relevance score."""
    if not query_tokens or not doc_tokens:
        return 0.0
    query_set = set(query_tokens)
    doc_set = set(doc_tokens)
    overlap = query_set & doc_set
    if not overlap:
        return 0.0
    return len(overlap) / len(query_set)


# ── File parsing ─────────────────────────────────────────────────────────────

def _extract_sections(text: str) -> List[Dict[str, Any]]:
    """Extract markdown sections with their headings."""
    sections: List[Dict[str, Any]] = []
    current_heading = ""
    current_lines: List[str] = []

    for line in text.splitlines():
        if line.startswith("#"):
            if current_heading or current_lines:
                sections.append({
                    "heading": current_heading,
                    "content": "\n".join(current_lines).strip(),
                })
            current_heading = line.lstrip("#").strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_heading or current_lines:
        sections.append({
            "heading": current_heading,
            "content": "\n".join(current_lines).strip(),
        })

    return sections


def _extract_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Extract YAML frontmatter from markdown."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("---", 3)
    if end < 0:
        return {}, text
    fm_text = text[3:end].strip()
    body = text[end+3:].strip()
    fm: Dict[str, str] = {}
    for line in fm_text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            fm[key.strip()] = value.strip().strip("\"'")
    return fm, body


def _extract_tags(text: str) -> List[str]:
    """Extract tags from markdown content."""
    tags: List[str] = []
    # From frontmatter tags
    fm, body = _extract_frontmatter(text)
    if "tags" in fm:
        tags.extend(t.strip() for t in fm["tags"].split(",") if t.strip())
    # From #tag patterns
    tags.extend(re.findall(r'(?:^|\s)#([\w\u4e00-\u9fff]+)', body))
    return list(set(tags))


def _generate_title(text: str, max_len: int = 60) -> str:
    """Generate a one-line title from the first meaningful line of content."""
    lines = text.strip().splitlines()
    for line in lines:
        stripped = line.strip().lstrip("#").lstrip("-").lstrip("*").strip()
        if stripped and len(stripped) > 5:
            return stripped[:max_len] + ("..." if len(stripped) > max_len else "")
    return text[:max_len] + "..."


def _generate_summary(text: str, max_len: int = 120) -> str:
    """Generate a one-sentence summary from the first paragraph."""
    # Skip frontmatter
    _, body = _extract_frontmatter(text)
    paragraphs = re.split(r'\n\s*\n', body.strip())
    for para in paragraphs:
        stripped = para.strip()
        if stripped and len(stripped) > 10:
            # Take first sentence or first line
            first_line = stripped.split("\n")[0].strip()
            if first_line:
                return first_line[:max_len] + ("..." if len(first_line) > max_len else "")
    return body[:max_len] + "..."


def _extract_date_from_path(path: Path) -> str:
    """Extract date from filename like 2026-04-18.md."""
    name = path.stem
    match = re.match(r'(\d{4}-\d{2}-\d{2})', name)
    return match.group(1) if match else ""


def _extract_entities(text: str) -> List[str]:
    """Extract entity-like terms (proper nouns, technical terms)."""
    entities: List[str] = []
    # Chinese entity patterns (2-4 chars preceded by context)
    cn_entities = re.findall(r'(?:关于|涉及|相关|包括|使用|配置|系统|模块|工具)[\s:：]*([\u4e00-\u9fff]{2,8})', text)
    entities.extend(cn_entities)
    # English/code patterns
    en_entities = re.findall(r'\b([A-Z][a-zA-Z0-9_]{2,})\b', text)
    entities.extend(en_entities)
    # File path patterns
    file_refs = re.findall(r'(?:`?[\w./-]+\.(?:py|json|md|yaml|yml|toml|sh)`?)', text)
    entities.extend(file_refs)
    return list(set(entities))[:10]


# ── Index building ───────────────────────────────────────────────────────────

def _scan_memory_files() -> List[Dict[str, Any]]:
    """Scan all memory files and build index entries."""
    entries: List[Dict[str, Any]] = []

    # MEMORY.md (core rules)
    if _MEMORY_MD.exists():
        text = _MEMORY_MD.read_text(encoding="utf-8")
        sections = _extract_sections(text)
        for i, section in enumerate(sections):
            if not section["content"]:
                continue
            entry_id = f"mem_core_{i}"
            entries.append({
                "id": entry_id,
                "path": "MEMORY.md",
                "heading": section["heading"],
                "title": _generate_title(section["content"]),
                "date": "",
                "tags": ["core", "铁律"] + _extract_tags(section["content"]),
                "summary": _generate_summary(section["content"]),
                "entities": _extract_entities(section["content"]),
                "tokens": _estimate_tokens(section["content"]),
                "content": section["content"],
                "level": "core",
            })

    # memory/*.md (daily memories, topic files, etc.)
    for md_file in _MEMORY_DIR.glob("*.md"):
        if md_file.name.startswith(".") or md_file.name.startswith("_"):
            continue
        text = md_file.read_text(encoding="utf-8")
        if not text.strip():
            continue
        entry_id = f"mem_{md_file.stem}"
        entries.append({
            "id": entry_id,
            "path": f"memory/{md_file.name}",
            "heading": md_file.stem,
            "title": _generate_title(text),
            "date": _extract_date_from_path(md_file),
            "tags": _extract_tags(text),
            "summary": _generate_summary(text),
            "entities": _extract_entities(text),
            "tokens": _estimate_tokens(text),
            "content": text,
            "level": "memory",
        })

    # memory/daily/*.md
    daily_dir = _MEMORY_DIR / "daily"
    if daily_dir.exists():
        for md_file in sorted(daily_dir.glob("*.md"), reverse=True):
            text = md_file.read_text(encoding="utf-8")
            if not text.strip():
                continue
            date = _extract_date_from_path(md_file)
            sections = _extract_sections(text)
            for i, section in enumerate(sections[:20]):  # Limit sections per file
                if not section["content"]:
                    continue
                entry_id = f"mem_daily_{md_file.stem}_{i}"
                entries.append({
                    "id": entry_id,
                    "path": f"memory/daily/{md_file.name}",
                    "heading": section["heading"],
                    "title": _generate_title(section["content"]),
                    "date": date,
                    "tags": ["daily", f"date:{date}"] + _extract_tags(section["content"]),
                    "summary": _generate_summary(section["content"]),
                    "entities": _extract_entities(section["content"]),
                    "tokens": _estimate_tokens(section["content"]),
                    "content": section["content"],
                    "level": "daily",
                })

    # memory/topic/*.md
    topic_dir = _MEMORY_DIR / "topic"
    if topic_dir.exists():
        for md_file in topic_dir.glob("*.md"):
            text = md_file.read_text(encoding="utf-8")
            if not text.strip():
                continue
            entry_id = f"mem_topic_{md_file.stem}"
            entries.append({
                "id": entry_id,
                "path": f"memory/topic/{md_file.name}",
                "heading": md_file.stem,
                "title": _generate_title(text),
                "date": _extract_date_from_path(md_file),
                "tags": ["topic"] + _extract_tags(text),
                "summary": _generate_summary(text),
                "entities": _extract_entities(text),
                "tokens": _estimate_tokens(text),
                "content": text,
                "level": "topic",
            })

    return entries


def build_index() -> List[Dict[str, Any]]:
    """Build or load the memory index."""
    # Try loading cache first
    if _INDEX_CACHE.exists():
        try:
            cache_data = json.loads(_INDEX_CACHE.read_text(encoding="utf-8"))
            cache_mtime = datetime.fromtimestamp(_INDEX_CACHE.stat().st_mtime)

            # Check if any memory file is newer than the cache
            cache_valid = True
            for entry in cache_data.get("entries", []):
                fpath = _WORKSPACE_ROOT / entry["path"]
                if fpath.exists():
                    if datetime.fromtimestamp(fpath.stat().st_mtime) > cache_mtime:
                        cache_valid = False
                        break

            if cache_valid:
                return cache_data.get("entries", [])
        except (json.JSONDecodeError, KeyError, OSError):
            pass

    # Build fresh index
    entries = _scan_memory_files()
    _INDEX_CACHE.parent.mkdir(parents=True, exist_ok=True)
    cache_payload = {
        "built_at": datetime.now().isoformat(),
        "entry_count": len(entries),
        "entries": entries,
    }
    _INDEX_CACHE.write_text(json.dumps(cache_payload, ensure_ascii=False), encoding="utf-8")
    return entries


def search_l1(query: str, index: List[Dict[str, Any]], limit: int = 5) -> Dict[str, Any]:
    """L1: Return compact ID + title list only. Token budget < 200."""
    query_tokens = _tokenize(query)
    scored: List[Tuple[float, Dict[str, Any]]] = []

    for entry in index:
        doc_tokens = _tokenize(entry.get("title", "") + " " + entry.get("heading", "") + " " + " ".join(entry.get("tags", [])))
        score = _score_match(query_tokens, doc_tokens)
        if score > 0:
            scored.append((score, entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:limit]

    results = []
    for score, entry in top:
        results.append({
            "id": entry["id"],
            "title": entry["title"][:40],
            "date": entry.get("date", ""),
            "tags": entry.get("tags", [])[:3],
        })

    output = {"results": results}
    return output


def search_l2(query: str, index: List[Dict[str, Any]], limit: int = 10) -> Dict[str, Any]:
    """L2: Return with time context + entity associations + summary."""
    query_tokens = _tokenize(query)
    scored: List[Tuple[float, Dict[str, Any]]] = []

    for entry in index:
        doc_text = " ".join([
            entry.get("title", ""),
            entry.get("heading", ""),
            " ".join(entry.get("tags", [])),
            entry.get("summary", ""),
        ])
        doc_tokens = _tokenize(doc_text)
        score = _score_match(query_tokens, doc_tokens)
        if score > 0:
            scored.append((score, entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:limit]

    results = []
    for score, entry in top:
        results.append({
            "id": entry["id"],
            "title": entry["title"],
            "date": entry.get("date", ""),
            "tags": entry.get("tags", [])[:5],
            "score": round(score, 3),
            "path": entry.get("path", ""),
            "heading": entry.get("heading", ""),
            "summary": entry.get("summary", ""),
            "entities": entry.get("entities", [])[:5],
            "token_estimate": entry.get("tokens", 0),
        })

    output = {"level": 2, "query": query, "count": len(results), "results": results}
    return output


def search_l3(query: str, index: List[Dict[str, Any]], limit: int = 5) -> Dict[str, Any]:
    """L3: Return full content (equivalent to memory_get)."""
    query_tokens = _tokenize(query)
    scored: List[Tuple[float, Dict[str, Any]]] = []

    for entry in index:
        doc_text = entry.get("title", "") + " " + entry.get("content", "") + " " + " ".join(entry.get("tags", []))
        doc_tokens = _tokenize(doc_text)
        score = _score_match(query_tokens, doc_tokens)
        if score > 0:
            scored.append((score, entry))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:limit]

    results = []
    total_tokens = 0
    for score, entry in top:
        results.append({
            "id": entry["id"],
            "title": entry["title"],
            "date": entry.get("date", ""),
            "tags": entry.get("tags", []),
            "score": round(score, 3),
            "path": entry.get("path", ""),
            "content": entry.get("content", ""),
        })
        total_tokens += entry.get("tokens", 0)

    output = {
        "level": 3, "query": query, "count": len(results),
        "total_token_estimate": total_tokens,
        "results": results,
    }
    return output


def get_by_ids(ids: List[str], index: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Get full content by specific IDs (L3 equivalent)."""
    id_set = set(ids)
    entries = [e for e in index if e["id"] in id_set]
    results = []
    for entry in entries:
        results.append({
            "id": entry["id"],
            "title": entry["title"],
            "date": entry.get("date", ""),
            "tags": entry.get("tags", []),
            "path": entry.get("path", ""),
            "content": entry.get("content", ""),
        })
    return {"level": 3, "mode": "by_ids", "count": len(results), "results": results}


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="L1/L2/L3 渐进式记忆检索")
    parser.add_argument("query", nargs="?", default="", help="Search query")
    parser.add_argument("--level", type=int, default=1, choices=[1, 2, 3], help="Disclosure level (default: 1)")
    parser.add_argument("--ids", help="Comma-separated IDs for L3 content retrieval")
    parser.add_argument("--limit", type=int, default=5, help="Max results (L1 default: 5)")
    parser.add_argument("--reindex", action="store_true", help="Force rebuild index")
    parser.add_argument("--status", action="store_true", help="Show index status")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")

    args = parser.parse_args()

    if args.reindex:
        if _INDEX_CACHE.exists():
            _INDEX_CACHE.unlink()
        index = build_index()
        print(f"✅ Index rebuilt: {len(index)} entries")
        return

    if args.status:
        if _INDEX_CACHE.exists():
            cache_data = json.loads(_INDEX_CACHE.read_text(encoding="utf-8"))
            print(f"Index cache: {_INDEX_CACHE}")
            print(f"Built at: {cache_data.get('built_at', 'unknown')}")
            print(f"Entry count: {cache_data.get('entry_count', 0)}")
            # Count by level
            by_level: Dict[str, int] = {}
            for entry in cache_data.get("entries", []):
                lv = entry.get("level", "unknown")
                by_level[lv] = by_level.get(lv, 0) + 1
            for lv, count in sorted(by_level.items()):
                print(f"  {lv}: {count}")
        else:
            print("No index cache. Run with --reindex to build.")
        return

    if args.ids:
        index = build_index()
        result = get_by_ids([i.strip() for i in args.ids.split(",")], index)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if not args.query:
        parser.print_help()
        sys.exit(1)

    index = build_index()

    if args.level == 1:
        result = search_l1(args.query, index, args.limit)
    elif args.level == 2:
        result = search_l2(args.query, index, args.limit)
    else:
        result = search_l3(args.query, index, min(args.limit, 5))

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))

        # Token estimate for L1
        if args.level == 1:
            output_text = json.dumps(result, ensure_ascii=False)
            tokens = _estimate_tokens(output_text)
            status = "✅ PASS" if tokens < 200 else "⚠️ OVER"
            print(f"\n📊 L1 token estimate: ~{tokens} tokens {status}")


if __name__ == "__main__":
    main()
