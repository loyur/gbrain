#!/usr/bin/env python3
"""Build a lightweight entity/relation manifest for Rainevo wiki pages."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager._shared import WIKI_ROOT, load_markdown, markdown_title
from skills.rainevo.wiki_manager.renderer import _wiki_relative

STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo"
DEFAULT_OUTPUT = STATE_DIR / "entity_manifest.json"
DOMAIN_CHOICES = ("ai", "finance", "reading")
SKIP_FILENAMES = {"index.md", "log.md", "README.md", "_index.md"}
WIKILINK_RE = re.compile(r"\[\[([^|\]#]+)(?:#[^|\]]*)?(?:\|[^\]]+)?\]\]")
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$", re.MULTILINE)
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.:/-]{2,}|[\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9_-]{1,15}")


@dataclass(frozen=True)
class PageRecord:
    path: Path
    rel_path: str
    domain: str
    layer: str
    title: str
    frontmatter: dict[str, Any]
    body: str


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, (tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("[") and text.endswith("]"):
        return [part.strip().strip("'\"") for part in text[1:-1].split(",") if part.strip()]
    return [text]


def entity_key(kind: str, name: str) -> str:
    return f"{kind}:{' '.join(name.split()).casefold()}"


def clean_entity_name(name: str, *, max_len: int = 80) -> str:
    text = " ".join(str(name or "").replace("\n", " ").split())
    text = text.strip(" `#*_-:：，。,.[]()（）")
    return text[:max_len].strip()


def relation_key(source: str, rel_type: str, target: str, evidence: str = "") -> str:
    return "|".join([source, rel_type, target, evidence[:120]])


def wiki_relative(path: Path, wiki_root: Path) -> str:
    try:
        return path.relative_to(wiki_root).as_posix()
    except ValueError:
        return _wiki_relative(path)


def iter_pages(
    *,
    wiki_root: Path = WIKI_ROOT,
    domains: Sequence[str] = DOMAIN_CHOICES,
    scope: str = "all",
    limit: int | None = None,
) -> list[PageRecord]:
    if limit is not None and limit <= 0:
        return []
    records: list[PageRecord] = []
    layers = ("raw", "compiled") if scope == "all" else (scope,)
    # raw 原料在 macraw/<domain>/raw/ (独立 vault 根); compiled 成品直接在
    # macwiki/<domain>/<板块>/ 下 (实际布局无 compiled/ 中间层)。
    macraw_root = wiki_root.parent / "macraw"
    for domain in domains:
        for layer in layers:
            if layer == "raw":
                root = macraw_root / domain / "raw"
            else:
                root = wiki_root / domain
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.md")):
                if path.name in SKIP_FILENAMES or not path.is_file():
                    continue
                # compiled 扫描时跳过残留的 raw/ 子目录, 避免原料混入成品层。
                if layer == "compiled" and Path(*path.relative_to(root).parts[:1]).name == "raw":
                    continue
                fm, body = load_markdown(path)
                # rel_path 相对各自 vault 根: raw 剥 macraw_root, compiled 剥 wiki_root。
                # 这样产出 ai/raw/ai_raw/source.md 形式的相对路径, 便于跨 vault 解析回溯。
                rel_root = macraw_root if layer == "raw" else wiki_root
                records.append(
                    PageRecord(
                        path=path,
                        rel_path=path.relative_to(rel_root).as_posix(),
                        domain=domain,
                        layer=layer,
                        title=markdown_title(fm, body, path.stem),
                        frontmatter=fm,
                        body=body,
                    )
                )
                if limit is not None and len(records) >= limit:
                    return records
    return records


def _add_entity(
    entities: dict[str, dict[str, Any]],
    *,
    name: str,
    kind: str,
    domain: str,
    source_path: str,
) -> str:
    cleaned = clean_entity_name(name)
    if not cleaned:
        return ""
    key = entity_key(kind, cleaned)
    record = entities.setdefault(
        key,
        {
            "id": key,
            "name": cleaned,
            "kind": kind,
            "domains": [],
            "mentions": 0,
            "sources": [],
        },
    )
    if domain not in record["domains"]:
        record["domains"].append(domain)
    if source_path not in record["sources"]:
        record["sources"].append(source_path)
    record["mentions"] = int(record.get("mentions") or 0) + 1
    return key


def _add_relation(
    relations: dict[str, dict[str, Any]],
    *,
    source: str,
    rel_type: str,
    target: str,
    evidence: str = "",
) -> None:
    if not source or not target:
        return
    key = relation_key(source, rel_type, target, evidence)
    relations.setdefault(
        key,
        {
            "source": source,
            "type": rel_type,
            "target": target,
            "evidence": evidence,
        },
    )


def extract_heading_entities(record: PageRecord) -> Iterable[tuple[str, str]]:
    for match in HEADING_RE.finditer(record.body):
        heading = clean_entity_name(match.group(2))
        if heading and heading != record.title:
            yield "section", heading


def extract_wikilink_entities(record: PageRecord) -> Iterable[tuple[str, str]]:
    for match in WIKILINK_RE.finditer(record.body):
        target = clean_entity_name(match.group(1))
        if target:
            yield "wiki_ref", target


def extract_body_terms(record: PageRecord, *, max_terms: int = 12) -> Iterable[tuple[str, str]]:
    seen: set[str] = set()
    for match in TOKEN_RE.finditer(record.body[:12000]):
        token = clean_entity_name(match.group(0), max_len=48)
        if not token or token.casefold() in seen:
            continue
        if len(token) < 3 and not re.search(r"[\u4e00-\u9fff]", token):
            continue
        seen.add(token.casefold())
        yield "term", token
        if len(seen) >= max_terms:
            return


def provenance_sources(frontmatter: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in ("sources", "source", "url", "sourcePath"):
        values.extend(coerce_list(frontmatter.get(key)))
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        values.extend(coerce_list(provenance.get("raw_file")))
        values.extend(coerce_list(provenance.get("raw_files")))
    return [item for item in values if item]


def build_manifest(
    *,
    wiki_root: Path = WIKI_ROOT,
    domains: Sequence[str] = DOMAIN_CHOICES,
    scope: str = "all",
    limit: int | None = None,
) -> dict[str, Any]:
    pages = iter_pages(wiki_root=wiki_root, domains=domains, scope=scope, limit=limit)
    entities: dict[str, dict[str, Any]] = {}
    relations: dict[str, dict[str, Any]] = {}
    documents: list[dict[str, Any]] = []

    for page in pages:
        page_entity = _add_entity(
            entities,
            name=page.title,
            kind="page",
            domain=page.domain,
            source_path=page.rel_path,
        )
        doc = {
            "path": page.rel_path,
            "domain": page.domain,
            "layer": page.layer,
            "title": page.title,
            "category": str(page.frontmatter.get("category") or ""),
            "status": str(page.frontmatter.get("status") or ""),
            "entity_id": page_entity,
        }
        documents.append(doc)

        category = clean_entity_name(page.frontmatter.get("category") or "")
        if category:
            category_entity = _add_entity(
                entities,
                name=category,
                kind="category",
                domain=page.domain,
                source_path=page.rel_path,
            )
            _add_relation(relations, source=page_entity, rel_type="in_category", target=category_entity)

        for tag in coerce_list(page.frontmatter.get("tags")):
            tag_entity = _add_entity(entities, name=tag, kind="tag", domain=page.domain, source_path=page.rel_path)
            _add_relation(relations, source=page_entity, rel_type="has_tag", target=tag_entity)

        for kind, name in extract_heading_entities(page):
            target = _add_entity(entities, name=name, kind=kind, domain=page.domain, source_path=page.rel_path)
            _add_relation(relations, source=page_entity, rel_type="has_section", target=target)

        for kind, name in extract_wikilink_entities(page):
            target = _add_entity(entities, name=name, kind=kind, domain=page.domain, source_path=page.rel_path)
            _add_relation(relations, source=page_entity, rel_type="links_to", target=target)

        for kind, name in extract_body_terms(page):
            target = _add_entity(entities, name=name, kind=kind, domain=page.domain, source_path=page.rel_path)
            _add_relation(relations, source=page_entity, rel_type="mentions", target=target)

        for source in provenance_sources(page.frontmatter):
            source_entity = _add_entity(
                entities,
                name=source,
                kind="source",
                domain=page.domain,
                source_path=page.rel_path,
            )
            _add_relation(relations, source=page_entity, rel_type="derived_from", target=source_entity)

    entity_items = sorted(entities.values(), key=lambda item: (item["kind"], item["name"]))
    relation_items = sorted(relations.values(), key=lambda item: (item["source"], item["type"], item["target"]))
    kind_counts = Counter(item["kind"] for item in entity_items)
    layer_counts = Counter(item["layer"] for item in documents)
    domain_counts = Counter(item["domain"] for item in documents)

    return {
        "version": 1,
        "generated_at": now_iso(),
        "wiki_root": str(wiki_root),
        "domains": list(domains),
        "scope": scope,
        "stats": {
            "documents": len(documents),
            "entities": len(entity_items),
            "relations": len(relation_items),
            "entity_kinds": dict(sorted(kind_counts.items())),
            "document_layers": dict(sorted(layer_counts.items())),
            "document_domains": dict(sorted(domain_counts.items())),
        },
        "documents": documents,
        "entities": entity_items,
        "relations": relation_items,
    }


def write_manifest(manifest: dict[str, Any], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return output


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a lightweight Rainevo entity/relation manifest")
    parser.add_argument("--domain", choices=[*DOMAIN_CHOICES, "all"], default="all")
    parser.add_argument("--scope", choices=["raw", "compiled", "all"], default="all")
    parser.add_argument("--limit", type=int, help="maximum markdown pages to scan")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--dry-run", action="store_true", help="do not write the manifest file")
    parser.add_argument("--json", action="store_true", help="print full manifest instead of a compact summary")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    domains = DOMAIN_CHOICES if args.domain == "all" else (args.domain,)
    manifest = build_manifest(domains=domains, scope=args.scope, limit=args.limit)
    output = args.output.expanduser()
    if not output.is_absolute():
        output = WORKSPACE_ROOT / output
    if not args.dry_run:
        write_manifest(manifest, output)
    if args.json:
        print(json.dumps({**manifest, "output": "" if args.dry_run else str(output)}, ensure_ascii=False, indent=2))
    else:
        action = "DRY-RUN" if args.dry_run else "WROTE"
        stats = manifest["stats"]
        print(
            f"{action} documents={stats['documents']} entities={stats['entities']} "
            f"relations={stats['relations']} output={output}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
