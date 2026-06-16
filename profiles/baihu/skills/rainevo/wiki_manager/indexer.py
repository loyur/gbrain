from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._shared import WIKI_ROOT, WORKSPACE_ROOT, dump_markdown, load_markdown, markdown_title, normalize_frontmatter, today_str
from .crossrefs import CrossRefIndex
from .normalizers import _coerce_str_list
from .renderer import _compiled_ref, _obsidian_link_target, _strip_wikilink_ref, _wiki_relative
from .stock_merge import STOCK_MERGE_CATEGORY, _normalize_stock_ref, _stock_identity_from_compiled


CROSS_REF_INDEX_START = "<!-- AUTO-GENERATED:WIKI-MANAGER RECENT START -->"
CROSS_REF_INDEX_END = "<!-- AUTO-GENERATED:WIKI-MANAGER RECENT END -->"
CATEGORY_INDEX_START = "<!-- AUTO-GENERATED:WIKI-MANAGER CATEGORY START -->"
CATEGORY_INDEX_END = "<!-- AUTO-GENERATED:WIKI-MANAGER CATEGORY END -->"
STATS_INDEX_START = "<!-- AUTO-GENERATED:WIKI-MANAGER STATS START -->"
STATS_INDEX_END = "<!-- AUTO-GENERATED:WIKI-MANAGER STATS END -->"


def _page_updated_sort_key(path: Path, frontmatter: dict[str, Any]) -> tuple[str, float, str]:
    updated = str(frontmatter.get("updated") or frontmatter.get("created") or "").strip()
    return (updated, path.stat().st_mtime if path.exists() else 0.0, path.name)


def _theme_keys(frontmatter: dict[str, Any], body: str = "") -> set[str]:
    keys: set[str] = set()
    for key in ("theme", "themes", "topic", "topics", "tags", "related_topics", "concepts"):
        keys.update(_coerce_str_list(frontmatter.get(key)))
    for item in list(keys):
        keys.add(item.strip("#[] "))
    return {item for item in keys if item}


def _source_keys(frontmatter: dict[str, Any]) -> set[str]:
    keys = set(_coerce_str_list(frontmatter.get("sources")))
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        keys.update(_coerce_str_list(provenance.get("raw_file")))
        keys.update(_coerce_str_list(provenance.get("raw_files")))
        hashes = provenance.get("source_hashes")
        if isinstance(hashes, dict):
            keys.update(str(key) for key in hashes.keys())
    return {item for item in keys if item}


def _explicit_sector_keys(frontmatter: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for key in ("sector", "sectors", "industry", "industries", "board", "plate"):
        keys.update(_coerce_str_list(frontmatter.get(key)))
    category = str(frontmatter.get("category") or "").strip()
    if category and category != STOCK_MERGE_CATEGORY:
        keys.add(category)
    return {item for item in keys if item}


def _iter_compiled_pages(target_root: Path) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    if not target_root.exists():
        return pages
    excluded = {"index.md", "log.md", "README.md", "_index.md"}
    for path in sorted(target_root.rglob("*.md")):
        if path.name in excluded:
            continue
        try:
            frontmatter, body = load_markdown(path)
        except Exception:
            continue
        pages.append({
            "path": path,
            "frontmatter": frontmatter,
            "body": body,
            "title": markdown_title(frontmatter, body, path.stem),
            "ref": _compiled_ref(path),
            "stock_identity": _stock_identity_from_compiled(path, frontmatter),
            "sources": _source_keys(frontmatter),
            "themes": _theme_keys(frontmatter, body),
            "sectors": _explicit_sector_keys(frontmatter),
        })
    return pages


def _build_sector_membership(pages: list[dict[str, Any]]) -> dict[Path, set[str]]:
    sector_by_stock: dict[Path, set[str]] = {}
    stock_pages = [page for page in pages if page.get("stock_identity")]
    for page in stock_pages:
        sector_by_stock[page["path"]] = set(page.get("sectors") or set())

    for page in pages:
        if page.get("stock_identity"):
            continue
        related = {
            _normalize_stock_ref(item)
            for item in _coerce_str_list(page["frontmatter"].get("related_stocks"))
        }
        related.discard(None)
        if not related:
            continue
        sector_name = str(page["frontmatter"].get("category") or page["title"] or page["ref"]).strip()
        for stock in stock_pages:
            identity = stock.get("stock_identity")
            if identity and identity[0] in related:
                sector_by_stock.setdefault(stock["path"], set()).add(sector_name)
                sector_by_stock[stock["path"]].add(page["ref"])
    return sector_by_stock


def build_cross_references_for_pages(pages: list[dict[str, Any]]) -> dict[Path, dict[str, list[str]]]:
    """Build deterministic compiled-page cross references from local files only."""
    sector_by_stock = _build_sector_membership(pages)
    result: dict[Path, dict[str, list[str]]] = {}
    for page in pages:
        if not page.get("stock_identity"):
            continue
        path = page["path"]
        sectors = sector_by_stock.get(path, set())
        themes = set(page.get("themes") or set())
        sources = set(page.get("sources") or set())

        same_sector: list[str] = []
        same_theme: list[str] = []
        related_topics: list[str] = []

        for other in pages:
            other_path = other["path"]
            if other_path == path:
                continue
            other_ref = str(other["ref"])
            if other.get("stock_identity") and sectors and sectors.intersection(sector_by_stock.get(other_path, set())):
                same_sector.append(other_ref)
            if themes and themes.intersection(set(other.get("themes") or set())):
                same_theme.append(other_ref)
            if sources and sources.intersection(set(other.get("sources") or set())):
                related_topics.append(other_ref)
            if sectors and not other.get("stock_identity"):
                other_sector_names = {str(other.get("title") or ""), str(other.get("ref") or "")}
                other_sector_names.update(_explicit_sector_keys(other["frontmatter"]))
                if sectors.intersection({item for item in other_sector_names if item}):
                    related_topics.append(other_ref)

        result[path] = {
            "same_sector": sorted(dict.fromkeys(same_sector))[:24],
            "same_theme": sorted(dict.fromkeys(same_theme))[:24],
            "related_topics": sorted(dict.fromkeys(related_topics))[:24],
        }
    return result


def _provenance_raw_refs(provenance: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    refs.extend(_coerce_str_list(provenance.get("raw_file")))
    refs.extend(_coerce_str_list(provenance.get("raw_files")))
    return list(dict.fromkeys(ref for ref in refs if ref))


def _resolve_provenance_raw_ref(raw_ref: str, compiled_dir: Path) -> Path | None:
    text = _strip_wikilink_ref(raw_ref)
    if not text or re.match(r"^[a-z]+://", text):
        return None
    if "/" not in text and "\\" not in text and not text.endswith(".md"):
        return None

    path = Path(text).expanduser()
    candidates: list[Path] = []
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.extend([
            WIKI_ROOT / path,
            WORKSPACE_ROOT / path,
            compiled_dir.parent / path,
        ])
        if "memory/MacClaw/" in text:
            suffix = text.split("memory/MacClaw/", 1)[1]
            candidates.append(WIKI_ROOT / suffix)
        if text.startswith("raw/"):
            candidates.append(compiled_dir.parent / text)

    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return candidates[0] if candidates else None


def check_and_mark_stale_provenance(
    compiled_dir: Path, dry_run: bool = False
) -> dict[str, int]:
    """
    Traverse compiled pages and mark provenance entries whose raw sources vanished.

    The raw references are left intact; the provenance block only gains stale
    metadata so downstream quality checks can still report the original issue.
    """
    checked = 0
    marked = 0
    skipped = 0
    if not compiled_dir.exists():
        return {"checked": checked, "marked": marked, "skipped": skipped}

    excluded = {"index.md", "log.md", "README.md", "_index.md"}
    for path in sorted(compiled_dir.rglob("*.md")):
        if path.name in excluded:
            continue
        checked += 1
        try:
            frontmatter, body = load_markdown(path)
        except Exception:
            skipped += 1
            continue

        provenance = frontmatter.get("provenance")
        if not isinstance(provenance, dict):
            skipped += 1
            continue

        refs = _provenance_raw_refs(provenance)
        if not refs:
            skipped += 1
            continue

        missing = [
            raw_ref
            for raw_ref in refs
            if (resolved := _resolve_provenance_raw_ref(raw_ref, compiled_dir)) is not None
            and (not resolved.exists() or not resolved.is_file())
        ]
        if not missing:
            skipped += 1
            continue

        if (
            provenance.get("stale") is True
            and provenance.get("missing_raws") == missing
            and provenance.get("stale_since")
        ):
            skipped += 1
            continue

        marked += 1
        if dry_run:
            continue

        updated_provenance = dict(provenance)
        updated_provenance["stale"] = True
        updated_provenance.setdefault("stale_since", today_str())
        updated_provenance["missing_raws"] = missing
        frontmatter["provenance"] = updated_provenance
        path.write_text(dump_markdown(frontmatter, body), encoding="utf-8")

    return {"checked": checked, "marked": marked, "skipped": skipped}


def rebuild_cross_references(target_root: Path, domain: str, *, dry_run: bool = False) -> dict[str, Any]:
    """Refresh canonical stock cross_references and compiled recent index."""
    pages = _iter_compiled_pages(target_root)
    crossref_index = CrossRefIndex(WORKSPACE_ROOT / "state", domain=domain)
    result = crossref_index.rebuild_full(target_root, dry_run=dry_run)
    index_result = _update_recent_index(target_root, domain, pages, dry_run=dry_run)
    stale_result = check_and_mark_stale_provenance(target_root, dry_run=dry_run)
    result["index"] = index_result
    result["stale_provenance"] = stale_result
    return result


def update_cross_references_incremental(
    target_root: Path,
    domain: str,
    changed_pages: list[str],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Refresh cross_references for changed compiled pages and their indexed neighbors."""
    crossref_index = CrossRefIndex(WORKSPACE_ROOT / "state", domain=domain)
    return crossref_index.update_incremental(changed_pages, target_root, dry_run=dry_run)


def _replace_marked_section(body: str, start_marker: str, end_marker: str, content: str) -> str:
    block = f"{start_marker}\n{content.rstrip()}\n{end_marker}"
    if start_marker in body and end_marker in body:
        start = body.index(start_marker)
        end = body.index(end_marker, start) + len(end_marker)
        return body[:start].rstrip() + "\n\n" + block + "\n" + body[end:].lstrip()
    return body.rstrip() + "\n\n" + block + "\n"


def _index_page_category(item: dict[str, Any]) -> str:
    category = str(item["frontmatter"].get("category") or "").strip()
    if category:
        return category
    try:
        rel_parts = item["path"].relative_to(item["path"].parents[1]).parts
    except Exception:
        rel_parts = ()
    return str(rel_parts[0]).strip() if len(rel_parts) >= 2 else "未分类"


def _build_category_index_content(pages: list[dict[str, Any]]) -> str:
    lines = ["## 按分类聚合"]
    if not pages:
        lines.append("- 暂无 compiled 页面")
        return "\n".join(lines)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in pages:
        grouped.setdefault(_index_page_category(item), []).append(item)

    for category in sorted(grouped):
        items = sorted(grouped[category], key=lambda item: item["title"])
        lines.append(f"\n### {category}（{len(items)}）")
        for item in items:
            rel = _obsidian_link_target(_wiki_relative(item["path"]))
            updated = str(item["frontmatter"].get("updated") or "").strip() or "unknown"
            lines.append(f"- [[{rel}|{item['title']}]] — {updated}")
    return "\n".join(lines).strip()


def _updated_age_bucket(updated: Any) -> str:
    text = str(updated or "").strip()
    if not text:
        return "未知"
    try:
        parsed = datetime.fromisoformat(text[:10]).date()
    except ValueError:
        return "未知"

    age_days = (datetime.now(timezone.utc).date() - parsed).days
    if age_days <= 0:
        return "今日"
    if age_days <= 7:
        return "7天内"
    if age_days <= 30:
        return "30天内"
    if age_days <= 90:
        return "90天内"
    return "更早"


def _build_stats_index_content(pages: list[dict[str, Any]]) -> str:
    categories = {_index_page_category(item) for item in pages}
    buckets = {"今日": 0, "7天内": 0, "30天内": 0, "90天内": 0, "更早": 0, "未知": 0}
    for item in pages:
        buckets[_updated_age_bucket(item["frontmatter"].get("updated") or item["frontmatter"].get("created"))] += 1

    distribution = " / ".join(f"{label} {count}" for label, count in buckets.items())
    return "\n".join([
        "## 统计摘要",
        f"- 总文件数：{len(pages)}",
        f"- 分类数：{len(categories)}",
        f"- 最近更新时间分布：{distribution}",
    ])


def _update_recent_index(
    target_root: Path,
    domain: str,
    pages: list[dict[str, Any]],
    *,
    dry_run: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    index_path = target_root / "index.md"
    recent_pages = sorted(
        pages,
        key=lambda item: _page_updated_sort_key(item["path"], item["frontmatter"]),
        reverse=True,
    )[:limit]
    lines = ["## 最近更新"]
    for item in recent_pages:
        rel = _obsidian_link_target(_wiki_relative(item["path"]))
        updated = str(item["frontmatter"].get("updated") or "").strip() or "unknown"
        category = str(item["frontmatter"].get("category") or "").strip() or "未分类"
        lines.append(f"- [[{rel}|{item['title']}]] — {category} — {updated}")
    content = "\n".join(lines)
    category_content = _build_category_index_content(pages)
    stats_content = _build_stats_index_content(pages)

    if index_path.exists():
        frontmatter, body = load_markdown(index_path)
    else:
        frontmatter = normalize_frontmatter(
            frontmatter={},
            title=f"{domain.upper()} Compiled 索引",
            domain=domain,
            category=None,
            doc_type="index",
            generated_by="wiki_manager",
        )
        body = f"# {domain.upper()} Compiled 索引\n"
    new_body = _replace_marked_section(body, CROSS_REF_INDEX_START, CROSS_REF_INDEX_END, content)
    new_body = _replace_marked_section(new_body, CATEGORY_INDEX_START, CATEGORY_INDEX_END, category_content)
    new_body = _replace_marked_section(new_body, STATS_INDEX_START, STATS_INDEX_END, stats_content)
    if new_body == body:
        return {"updated": False, "path": _wiki_relative(index_path)}
    if not dry_run:
        frontmatter["updated"] = today_str()
        index_path.write_text(dump_markdown(frontmatter, new_body), encoding="utf-8")
    return {"updated": True, "path": _wiki_relative(index_path), "count": len(recent_pages)}
