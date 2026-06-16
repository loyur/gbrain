#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[2]
for _path in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from paths import WORKSPACE_ROOT
from skills.rainevo.scripts.memory_consolidation.fusion_write import _build_rainevo_page_content, _rainevo_slug_for_memory
from skills.rainevo.scripts.engine import engine_bin
from skills.rainevo.wiki_manager.core import load_markdown, markdown_title
from skills.rainevo.wiki_manager.compiled_finality import scan_compiled_finality

WIKI_COMPILED_DIRS = {
    "ai": WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "ai" / "compiled",
    "finance": WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled",
    "reading": WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "reading" / "compiled",
}
SECTION_ALIASES = {
    "summary": {"摘要", "summary"},
    "key_info": {"关键信息", "key insights", "key information"},
    "related": {"关联知识", "所属板块", "关联个股", "related", "related knowledge"},
}
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
BATCH_SIZE = 50
BATCH_PAUSE_SECONDS = 3
MAX_INDEX_CONTENT_CHARS = int(os.environ.get("RAINEVO_WIKI_INDEX_MAX_CONTENT_CHARS", "250000"))

CONTENT_HASH_MANIFEST_PATH = WORKSPACE_ROOT / "state" / "index_memory_content_hashes.json"

# Cron timeout guidance:
# - Full indexing for 1600+ compiled wiki files: use at least 1200s.
# - Incremental indexing (--incremental, default 24h window): 300s is usually enough.

parser = argparse.ArgumentParser(description="Index compiled wiki pages into rainevo")
parser.add_argument("--domain", choices=["ai", "finance", "reading", "all"], default="all")
parser.add_argument("--user-id", default="shared")
parser.add_argument("--dry-run", action="store_true", help="Only count and inspect, do not write rainevo")
parser.add_argument("--incremental", action="store_true", help="增量模式：只处理最近24h修改的文件")
parser.add_argument("--since-hours", type=float, default=24, help="增量模式处理最近 N 小时修改的文件，默认 24")
parser.add_argument("--force-reindex", action="store_true", help="忽略 content hash 缓存，强制全部重新索引")
parser.add_argument("--skip-finality-gate", action="store_true", help="跳过 LLM finality 检查（仅供手动修复）")


@dataclass
class WikiDoc:
    domain: str
    path: Path
    relative_path: str
    slug: str
    title: str
    frontmatter: Dict[str, Any]
    summary: str
    key_info: str
    content: str
    source_memory_id: str
    content_hash: str
    original_content_chars: int
    truncated_for_index: bool = False


@dataclass
class WikiIndexStats:
    domain: str
    scanned: int = 0
    eligible: int = 0
    existing_same: int = 0
    existing_changed: int = 0
    to_write: int = 0
    written: int = 0
    failed: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "domain": self.domain,
            "scanned": self.scanned,
            "eligible": self.eligible,
            "existing_same": self.existing_same,
            "existing_changed": self.existing_changed,
            "to_write": self.to_write,
            "written": self.written,
            "failed": self.failed,
        }


def _normalize_heading(text: str) -> str:
    lowered = str(text or "").strip().lower()
    lowered = re.sub(r"[`*_:#]+", "", lowered)
    lowered = re.sub(r"\s+", " ", lowered)
    return lowered.strip()


def _split_sections(body: str) -> List[Dict[str, Any]]:
    lines = body.splitlines()
    sections: List[Dict[str, Any]] = []
    levels: List[Dict[str, Any]] = []

    def close_section(section: Dict[str, Any], end: int) -> None:
        section["end"] = end
        section["content"] = "\n".join(lines[section["start"]:end]).strip()
        sections.append(section)

    for idx, line in enumerate(lines):
        match = HEADING_RE.match(line.strip())
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            while levels and levels[-1]["level"] >= level:
                close_section(levels.pop(), idx)
            levels.append(
                {
                    "level": level,
                    "title": title,
                    "normalized_title": _normalize_heading(title),
                    "start": idx + 1,
                }
            )

    while levels:
        close_section(levels.pop(), len(lines))

    sections.sort(key=lambda section: section["start"])
    return sections


def _extract_section(body: str, aliases: Iterable[str]) -> str:
    normalized_aliases = {_normalize_heading(alias) for alias in aliases}
    sections = _split_sections(body)
    for index, section in enumerate(sections):
        if section["normalized_title"] not in normalized_aliases:
            continue
        start_line = section["start"]
        end_line = section["end"]
        for next_section in sections[index + 1 :]:
            if next_section["level"] <= section["level"]:
                end_line = min(end_line, next_section["start"] - 1)
                break
        lines = body.splitlines()[start_line:end_line]
        cleaned = "\n".join(lines).strip()
        if cleaned:
            return cleaned
    return ""


def _clean_text(text: str) -> str:
    cleaned = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _build_doc_content(title: str, summary: str, key_info: str, related: str = "") -> str:
    parts = [f"# {title}"]
    if summary:
        parts.append("## 摘要\n" + summary)
    if key_info:
        parts.append("## 关键信息\n" + key_info)
    if related:
        parts.append("## 关联知识\n" + related)
    return "\n\n".join(part.strip() for part in parts if part and part.strip()).strip()


def _truncate_index_content(content: str, source_file: str) -> Tuple[str, bool, int]:
    original_chars = len(content)
    if MAX_INDEX_CONTENT_CHARS <= 0 or original_chars <= MAX_INDEX_CONTENT_CHARS:
        return content, False, original_chars
    suffix = (
        "\n\n## 索引截断说明\n"
        f"该页面原始索引内容约 {original_chars} 字符，超过 Rainevo 导入安全上限；"
        f"本索引副本保留前 {MAX_INDEX_CONTENT_CHARS} 字符。完整内容见源文件：{source_file}\n"
    )
    budget = max(0, MAX_INDEX_CONTENT_CHARS - len(suffix))
    return content[:budget].rstrip() + suffix, True, original_chars


def _source_memory_id_for_doc(*, domain: str, slug: str, frontmatter: Dict[str, Any]) -> str:
    page_kind = str(frontmatter.get("page_kind") or "").strip()
    stock_code = str(frontmatter.get("stock_code") or "").strip().upper()
    provenance = frontmatter.get("provenance")
    workflow = ""
    if isinstance(provenance, dict):
        workflow = str(provenance.get("workflow") or "").strip()
    if domain == "finance" and stock_code and (
        page_kind == "canonical_stock" or workflow == "wiki_manager.compile_stock_merge"
    ):
        return f"wiki-finance-stock-{stock_code}"
    return f"wiki-{domain}-{slug}"


def _load_content_hash_manifest() -> Dict[str, str]:
    """Load previously indexed file → content_hash mapping."""
    if not CONTENT_HASH_MANIFEST_PATH.exists():
        return {}
    try:
        data = json.loads(CONTENT_HASH_MANIFEST_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _save_content_hash_manifest(manifest: Dict[str, str]) -> None:
    CONTENT_HASH_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONTENT_HASH_MANIFEST_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, CONTENT_HASH_MANIFEST_PATH)


@dataclass
class CompiledDocResult:
    docs: List[WikiDoc]
    skipped_by_hash: int = 0


def _iter_compiled_docs(
    domains: Sequence[str],
    *,
    incremental: bool = False,
    since_hours: float = 24,
    force_reindex: bool = False,
) -> CompiledDocResult:
    docs: List[WikiDoc] = []
    skipped_by_hash = 0
    cutoff_timestamp = time.time() - (since_hours * 3600) if incremental else None

    # Load content hash manifest for incremental skip
    hash_manifest = {} if force_reindex else _load_content_hash_manifest()
    updated_manifest: Dict[str, str] = {}

    for domain in domains:
        root = WIKI_COMPILED_DIRS[domain]
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.md")):
            if not path.is_file() or path.name in {"index.md", "log.md"}:
                continue
            if cutoff_timestamp is not None and path.stat().st_mtime < cutoff_timestamp:
                continue
            frontmatter, body = load_markdown(path)
            title = markdown_title(frontmatter, body, path.stem)
            summary = _clean_text(_extract_section(body, SECTION_ALIASES["summary"]))
            key_info = _clean_text(_extract_section(body, SECTION_ALIASES["key_info"]))
            related = _clean_text(_extract_section(body, SECTION_ALIASES["related"]))
            if not summary and not key_info:
                # Fallback: use body excerpt as key_info so non-standard pages
                # (e.g. weekly compilations without 摘要/关键信息 sections) are
                # still indexed and recallable.
                body_excerpt = _clean_text(body[:20000])
                if not body_excerpt:
                    continue
                key_info = body_excerpt
            content = _build_doc_content(title, summary, key_info, related)
            relative_path = path.relative_to(WORKSPACE_ROOT).as_posix()
            content, truncated_for_index, original_content_chars = _truncate_index_content(content, relative_path)
            slug = path.stem
            source_memory_id = _source_memory_id_for_doc(
                domain=domain,
                slug=slug,
                frontmatter=frontmatter,
            )
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

            # Incremental skip: content hash unchanged → already indexed
            if incremental and not force_reindex:
                cached_hash = hash_manifest.get(relative_path)
                if cached_hash == content_hash:
                    updated_manifest[relative_path] = content_hash
                    skipped_by_hash += 1
                    continue

            docs.append(
                WikiDoc(
                    domain=domain,
                    path=path,
                    relative_path=relative_path,
                    slug=slug,
                    title=title,
                    frontmatter=frontmatter,
                    summary=summary,
                    key_info=key_info,
                    content=content,
                    source_memory_id=source_memory_id,
                    content_hash=content_hash,
                    original_content_chars=original_content_chars,
                    truncated_for_index=truncated_for_index,
                )
            )
            updated_manifest[relative_path] = content_hash

    # Merge unchanged entries from hash_manifest that were not touched
    if incremental and not force_reindex:
        for rel_path, cached_hash in hash_manifest.items():
            if rel_path not in updated_manifest:
                updated_manifest[rel_path] = cached_hash

    if not force_reindex:
        _save_content_hash_manifest(updated_manifest)

    return CompiledDocResult(docs=docs, skipped_by_hash=skipped_by_hash)


def _rainevo_page_content(doc: WikiDoc, user_id: str) -> str:
    return _build_rainevo_page_content(
        text=doc.content,
        source_memory_id=doc.source_memory_id,
        source_file=doc.relative_path,
        source_type="wiki_compiled",
        user_id=user_id,
        routing_tags={
            "domain": doc.domain,
            "topic": ["wiki"],
            "type": "fact",
            "is_core": True,
        },
        extra_metadata={
            "source_kind": "wiki",
            "domain": doc.domain,
            "slug": doc.slug,
            "title": doc.title,
            "content_hash": doc.content_hash,
        },
    )


def _rainevo_page_slug(doc: WikiDoc) -> str:
    return _rainevo_slug_for_memory(doc.source_memory_id, doc.content)


def _stage_docs_for_import(docs: Sequence[WikiDoc], user_id: str) -> Path:
    stage_dir = Path(tempfile.mkdtemp(prefix="wiki-rainevo-import-"))
    for doc in docs:
        output_path = stage_dir / f"{_rainevo_page_slug(doc)}.md"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_rainevo_page_content(doc, user_id), encoding="utf-8")
    return stage_dir


def _run_rainevo_import(stage_dir: Path) -> Dict[str, Any]:
    cmd = [engine_bin(), "import", str(stage_dir), "--no-embed", "--json", "--fresh"]
    try:
        result = subprocess.run(
            cmd,
            cwd=str(WORKSPACE_ROOT),
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "returncode": None,
            "command": " ".join(cmd),
            "stdout": (exc.stdout or "").strip() if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "").strip() if isinstance(exc.stderr, str) else "rainevo import timed out after 600s",
            "error": "timeout",
        }
    payload: Dict[str, Any] = {
        "ok": result.returncode == 0,
        "returncode": result.returncode,
        "command": " ".join(cmd),
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }
    for line in reversed(result.stdout.splitlines()):
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            payload["result"] = json.loads(line)
            break
        except Exception:
            continue
    return payload


def _chunks(items: Sequence[WikiDoc], size: int) -> Iterable[List[WikiDoc]]:
    for index in range(0, len(items), size):
        yield list(items[index : index + size])


def _import_doc_batch_with_split(
    docs: Sequence[WikiDoc],
    user_id: str,
    stats_by_domain: Dict[str, WikiIndexStats],
    writes: List[Dict[str, Any]],
    failures: List[Dict[str, Any]],
    import_results: List[Dict[str, Any]],
    batch_index: list[int],
) -> None:
    if not docs:
        return

    batch_index[0] += 1
    current_batch_index = batch_index[0]

    import_result = _import_doc_batch(docs, user_id)
    import_result["batch_index"] = current_batch_index
    import_result["batch_size"] = len(docs)
    import_results.append(import_result)

    if import_result.get("ok"):
        for doc in docs:
            stats_by_domain[doc.domain].written += 1
            writes.append({
                "domain": doc.domain,
                "slug": doc.slug,
                "source_memory_id": doc.source_memory_id,
                "action": "import",
            })
        return

    if len(docs) <= 1:
        doc = docs[0]
        stats_by_domain[doc.domain].failed += 1
        error = import_result.get("stderr") or import_result.get("stdout") or "rainevo import failed"
        failures.append({
            "domain": doc.domain,
            "slug": doc.slug,
            "source_memory_id": doc.source_memory_id,
            "error": str(error)[:500],
        })
        return

    half = max(1, len(docs) // 2)
    _import_doc_batch_with_split(
        docs[:half],
        user_id=user_id,
        stats_by_domain=stats_by_domain,
        writes=writes,
        failures=failures,
        import_results=import_results,
        batch_index=batch_index,
    )
    _import_doc_batch_with_split(
        docs[half:],
        user_id=user_id,
        stats_by_domain=stats_by_domain,
        writes=writes,
        failures=failures,
        import_results=import_results,
        batch_index=batch_index,
    )


def _import_doc_batch(docs: Sequence[WikiDoc], user_id: str) -> Dict[str, Any]:
    stage_dir = _stage_docs_for_import(docs, user_id)
    try:
        _write_import_manifest(stage_dir, docs, user_id)
        return _run_rainevo_import(stage_dir)
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def _import_docs_resilient(
    docs: Sequence[WikiDoc],
    user_id: str,
    stats_by_domain: Dict[str, WikiIndexStats],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    writes: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    import_results: List[Dict[str, Any]] = []
    batch_counter = [0]

    for chunk_no, batch in enumerate(_chunks(docs, BATCH_SIZE), start=1):
        _import_doc_batch_with_split(
            batch,
            user_id=user_id,
            stats_by_domain=stats_by_domain,
            writes=writes,
            failures=failures,
            import_results=import_results,
            batch_index=batch_counter,
        )

        if chunk_no * BATCH_SIZE < len(docs):
            time.sleep(BATCH_PAUSE_SECONDS)

    return writes, failures, import_results


def _submit_embed_job() -> Dict[str, Any]:
    cmd = [engine_bin(), "jobs", "submit", "embed", "--params", json.dumps({"stale": True})]
    result = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    payload: Dict[str, Any] = {
        "ok": result.returncode == 0,
        "returncode": result.returncode,
        "command": " ".join(cmd),
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }
    if result.stdout.strip():
        try:
            payload["job"] = json.loads(result.stdout)
        except Exception:
            pass
    return payload


def _write_import_manifest(stage_dir: Path, docs: Sequence[WikiDoc], user_id: str) -> None:
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id,
        "count": len(docs),
        "docs": [
            {
                "domain": doc.domain,
                "slug": doc.slug,
                "rainevo_slug": _rainevo_page_slug(doc),
                "source_memory_id": doc.source_memory_id,
                "content_hash": doc.content_hash,
                "source_file": doc.relative_path,
            }
            for doc in docs
        ],
    }
    (stage_dir / "_wiki_import_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _existing_memories(source_memory_ids: List[str], user_id: str) -> Dict[str, Any]:
    """Check existing rainevo pages by source_memory_id."""
    from skills.rainevo.scripts.memory_consolidation.fusion_recall import gbrain_search as rainevo_search
    existing: Dict[str, Any] = {}
    for smid in source_memory_ids:
        try:
            hits = rainevo_search(smid, limit=3, command="query")
            for hit in hits:
                if str(hit.get("source_memory_id") or hit.get("id") or "").strip() == smid:
                    existing[smid] = hit
                    break
        except Exception:
            pass
    return existing


def _run_gbrain_call(tool: str, payload: Dict[str, Any], *, timeout: int = 60) -> Dict[str, Any]:
    cmd = [engine_bin(), "call", tool, json.dumps(payload, ensure_ascii=False)]
    result = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    response: Dict[str, Any] = {
        "ok": result.returncode == 0,
        "returncode": result.returncode,
        "command": " ".join(cmd),
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }
    if result.stdout.strip():
        try:
            response["result"] = json.loads(result.stdout)
        except Exception:
            pass
    return response


def _iter_gbrain_items(value: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(value, list):
        for item in value:
            yield from _iter_gbrain_items(item)
        return
    if not isinstance(value, dict):
        return
    yield value
    for key in ("results", "items", "hits", "pages", "data"):
        child = value.get(key)
        if isinstance(child, (dict, list)):
            yield from _iter_gbrain_items(child)


def _item_text_matches_source_memory_id(item: Dict[str, Any], source_memory_id: str) -> bool:
    needles = (
        f"source_memory_id: {source_memory_id}",
        f"source_memory_id: '{source_memory_id}'",
        f'source_memory_id: "{source_memory_id}"',
        source_memory_id,
    )
    for key in ("text", "content", "body", "markdown"):
        value = item.get(key)
        if isinstance(value, str) and any(needle in value for needle in needles):
            return True
    return False


def _item_source_memory_id(item: Dict[str, Any]) -> str:
    direct = str(item.get("source_memory_id") or item.get("memory_id") or "").strip()
    if direct:
        return direct
    for key in ("metadata", "frontmatter"):
        value = item.get(key)
        if isinstance(value, dict):
            nested = str(value.get("source_memory_id") or value.get("memory_id") or "").strip()
            if nested:
                return nested
    return ""


def _item_slug_candidates(item: Dict[str, Any]) -> List[str]:
    slugs: List[str] = []
    for key in ("slug", "page_slug", "id"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            slugs.append(value.strip())
    metadata = item.get("metadata")
    if isinstance(metadata, dict):
        value = metadata.get("slug") or metadata.get("page_slug")
        if isinstance(value, str) and value.strip():
            slugs.append(value.strip())
    seen: set[str] = set()
    unique: List[str] = []
    for slug in slugs:
        if slug not in seen:
            seen.add(slug)
            unique.append(slug)
    return unique


def find_wiki_index_slugs(source_memory_id: str) -> Dict[str, Any]:
    """Find indexed gbrain page slugs for a wiki source_memory_id."""
    source_memory_id = str(source_memory_id or "").strip()
    if not source_memory_id:
        return {"ok": True, "source_memory_id": source_memory_id, "slugs": []}

    responses = [
        _run_gbrain_call(
            "query",
            {"query": source_memory_id, "limit": 10, "detail": "high"},
        )
    ]
    if not responses[0].get("ok"):
        responses.append(_run_gbrain_call("search", {"query": source_memory_id, "limit": 10}))

    errors = [item for item in responses if not item.get("ok")]
    slugs: List[str] = []
    for response in responses:
        if not response.get("ok"):
            continue
        for item in _iter_gbrain_items(response.get("result")):
            if _item_source_memory_id(item) != source_memory_id and not _item_text_matches_source_memory_id(item, source_memory_id):
                continue
            slugs.extend(_item_slug_candidates(item))

    seen: set[str] = set()
    unique = [slug for slug in slugs if not (slug in seen or seen.add(slug))]
    if not unique and errors and len(errors) == len(responses):
        return {
            "ok": False,
            "source_memory_id": source_memory_id,
            "slugs": [],
            "errors": errors,
        }
    return {
        "ok": True,
        "source_memory_id": source_memory_id,
        "slugs": unique,
        "responses": responses,
    }


def delete_wiki_index_entries(
    source_memory_ids: Sequence[str],
    *,
    user_id: str = "shared",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Soft-delete gbrain pages created from compiled wiki source_memory_ids."""
    seen: set[str] = set()
    requested = [item for item in (str(value or "").strip() for value in source_memory_ids) if item and not (item in seen or seen.add(item))]
    planned: List[Dict[str, str]] = []
    deleted: List[Dict[str, str]] = []
    not_found: List[str] = []
    errors: List[Dict[str, Any]] = []

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "user_id": user_id,
            "requested": requested,
            "planned_source_memory_ids": requested,
            "planned_count": len(requested),
            "deleted_count": 0,
            "deleted": deleted,
            "not_found": not_found,
            "errors": errors,
        }

    for source_memory_id in requested:
        lookup = find_wiki_index_slugs(source_memory_id)
        if not lookup.get("ok"):
            errors.append({"source_memory_id": source_memory_id, "lookup": lookup})
            continue
        slugs = list(lookup.get("slugs") or [])
        if not slugs:
            not_found.append(source_memory_id)
            continue
        for slug in slugs:
            planned.append({"source_memory_id": source_memory_id, "slug": slug})
            result = subprocess.run(
                [engine_bin(), "delete", slug],
                cwd=str(WORKSPACE_ROOT),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if result.returncode == 0:
                deleted.append({"source_memory_id": source_memory_id, "slug": slug})
            else:
                errors.append(
                    {
                        "source_memory_id": source_memory_id,
                        "slug": slug,
                        "returncode": result.returncode,
                        "stdout": result.stdout.strip(),
                        "stderr": result.stderr.strip(),
                    }
                )

    return {
        "ok": not errors,
        "dry_run": False,
        "user_id": user_id,
        "requested": requested,
        "planned": planned,
        "planned_count": len(planned),
        "deleted": deleted,
        "deleted_count": len(deleted),
        "not_found": not_found,
        "errors": errors,
    }


def index_wiki_domains(
    domains: Sequence[str],
    *,
    user_id: str = "shared",
    dry_run: bool = False,
    incremental: bool = False,
    since_hours: float = 24,
    force_reindex: bool = False,
    skip_finality_gate: bool = False,
) -> Dict[str, Any]:
    result = _iter_compiled_docs(domains, incremental=incremental, since_hours=since_hours, force_reindex=force_reindex)
    docs = result.docs
    skipped_due_to_hash = result.skipped_by_hash
    stats_by_domain = {domain: WikiIndexStats(domain=domain) for domain in domains}
    for doc in docs:
        stats_by_domain[doc.domain].scanned += 1
        stats_by_domain[doc.domain].eligible += 1

    write_queue: List[WikiDoc] = []
    skipped: List[Dict[str, Any]] = []
    truncated: List[Dict[str, Any]] = []

    # ── Finality gate: filter out compiled pages without LLM provenance ──
    blocked_files: List[Dict[str, Any]] = []
    if not skip_finality_gate and docs:
        # Build a set of paths that fail finality for this incremental window
        finality_roots: dict[str, Path] = {}
        for doc in docs:
            root = WIKI_COMPILED_DIRS.get(doc.domain)
            if root and root not in finality_roots.values():
                finality_roots[doc.domain] = root
        if finality_roots:
            import time as _time
            _since_ns = int((_time.time() - (since_hours if incremental else 72) * 3600) * 1_000_000_000) if (incremental and since_hours) else None
            fr = scan_compiled_finality(finality_roots, since_ns=_since_ns)
            blocked_paths: set[str] = set()
            for finding in fr.get("findings", []):
                blocked_paths.add(finding.get("path", ""))
            if blocked_paths:
                filtered_docs: List[WikiDoc] = []
                for doc in docs:
                    if str(doc.path) in blocked_paths:
                        blocked_files.append({
                            "domain": doc.domain,
                            "slug": doc.slug,
                            "source_file": doc.relative_path,
                            "reason": "missing_llm_finality",
                        })
                        stats_by_domain[doc.domain].failed += 1
                    else:
                        filtered_docs.append(doc)
                docs = filtered_docs

    for doc in docs:
        stats = stats_by_domain[doc.domain]
        stats.to_write += 1
        if doc.truncated_for_index:
            truncated.append({
                "domain": doc.domain,
                "slug": doc.slug,
                "source_file": doc.relative_path,
                "original_content_chars": doc.original_content_chars,
                "indexed_content_chars": len(doc.content),
            })
        write_queue.append(doc)

    writes: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    import_results: List[Dict[str, Any]] = []
    embed_job: Optional[Dict[str, Any]] = None
    if not dry_run:
        staged_docs = list(write_queue)
        if staged_docs:
            writes, failures, import_results = _import_docs_resilient(staged_docs, user_id, stats_by_domain)
            if writes:
                embed_job = _submit_embed_job()
                if not embed_job.get("ok"):
                    failures.append({
                        "domain": "all",
                        "slug": "embed",
                        "source_memory_id": "rainevo-embed-job",
                        "error": embed_job.get("stderr") or embed_job.get("stdout") or "embed job submit failed",
                    })

    result_payload: Dict[str, Any] = {
        "ok": not failures,
        "dry_run": dry_run,
        "incremental": incremental,
        "force_reindex": force_reindex,
        "since_hours": since_hours if incremental else None,
        "domains": list(domains),
        "planned_writes": sum(item.to_write for item in stats_by_domain.values()),
        "actual_writes": sum(item.written for item in stats_by_domain.values()),
        "skipped_due_to_hash_manifest": skipped_due_to_hash,
        "finality_blocked_files": blocked_files if not skip_finality_gate else [],
        "stats": {domain: stats.to_dict() for domain, stats in stats_by_domain.items()},
        "skipped": skipped,
        "truncated_for_index": truncated,
        "writes": writes,
        "failures": failures,
    }
    if dry_run:
        result_payload["planned_files"] = [
            {
                "domain": doc.domain,
                "slug": doc.slug,
                "title": doc.title,
                "source_file": doc.relative_path,
            }
            for doc in write_queue
        ]
    if import_results:
        result_payload["rainevo_import_batches"] = import_results
    if embed_job is not None:
        result_payload["embed_job"] = embed_job
    return result_payload


def index_wiki_domain(
    domain: str,
    *,
    user_id: str = "shared",
    dry_run: bool = False,
    incremental: bool = False,
    since_hours: float = 24,
    force_reindex: bool = False,
    skip_finality_gate: bool = False,
) -> Dict[str, Any]:
    return index_wiki_domains(
        [domain],
        user_id=user_id,
        dry_run=dry_run,
        incremental=incremental,
        since_hours=since_hours,
        force_reindex=force_reindex,
        skip_finality_gate=skip_finality_gate,
    )


def parse_args() -> argparse.Namespace:
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    domains = ["ai", "finance", "reading"] if args.domain == "all" else [args.domain]
    result = index_wiki_domains(
        domains,
        user_id=args.user_id,
        dry_run=args.dry_run,
        incremental=args.incremental,
        since_hours=args.since_hours,
        force_reindex=args.force_reindex,
        skip_finality_gate=getattr(args, 'skip_finality_gate', False),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"\n预计写入数: {result['planned_writes']}")
    if result.get("failures"):
        return 1
    # Fail-closed: finality-blocked files indicate unhealthy compiled pages
    if result.get("finality_blocked_files"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
