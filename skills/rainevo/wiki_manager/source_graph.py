"""source_graph.py — Build target→raw mapping for finance recompile.

Scans raw/, compiled/, and state to produce a target job manifest.
Each target page maps to one or more raw source files.

Usage:
    from .source_graph import build_source_graph
    graph = build_source_graph(raw_root, compiled_root, domain="finance")
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from ._shared import DomainConfig, get_domain_config, load_markdown, markdown_title, normalize_frontmatter, now_iso, today_str, ensure_dir
from .renderer import _wiki_relative
from .stock_merge import (
    STOCK_MERGE_CATEGORY,
    STOCK_FILENAME_RE,
    _normalize_stock_ref,
    _stock_identity_from_raw_content,
    _stock_identity_from_raw_path,
    _stock_merged_compiled_path,
)
from .normalizers import (
    _finance_concept_candidate,
    _finance_frontmatter_hint,
    _finance_raw_parent_category,
    _infer_subcategory,
    _resolve_category,
    _compiled_target_path,
)

FINANCE_STOCK_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|"
    r"(?P<us_code>[A-Z]{1,6})\.(?P<us_exchange>US)|"
    r"(?P<prefix>sz|sh|bj|hk)(?P<code2>\d{5,6}))(?![A-Za-z0-9])",
    re.IGNORECASE,
)

DATE_RE = re.compile(r"(\d{4}[-/]\d{2}[-/]\d{2})")


@dataclass
class TargetJob:
    """A single recompile target."""
    target_path: str           # relative path under compiled/
    target_kind: str           # stock | concept | policy | event | rule | method | recap | macro | other
    target_category: str       # e.g. "个股分析", "AI算力"
    target_title: str
    raw_files: list[str]       # relative paths under raw/
    old_compiled_path: str     # existing compiled path (if any)
    confidence: str            # high | medium | low
    pending_reason: str        # empty if resolved
    rename_from: str           # old name if rename needed
    conflict_candidates: list[str] = field(default_factory=list)
    stock_code: str = ""
    stock_name: str = ""
    subcategory: str = ""
    has_manual_notes: bool = False
    source_marker_count: int = 0
    expired_marker_count: int = 0
    conflict_marker_count: int = 0


@dataclass
class SourceGraph:
    """Full source graph for a recompile run."""
    run_id: str
    generated_at: str
    raw_root: str
    compiled_root: str
    domain: str
    targets: list[TargetJob] = field(default_factory=list)
    orphan_raws: list[str] = field(default_factory=list)      # raws not mapped to any target
    orphan_compiled: list[str] = field(default_factory=list)   # compiled pages not in any target
    stats: dict[str, Any] = field(default_factory=dict)

    def save(self, path: Path) -> None:
        ensure_dir(path.parent)
        data = asdict(self)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.rename(path)

    def summary(self) -> dict[str, Any]:
        kind_counts: dict[str, int] = {}
        for t in self.targets:
            kind_counts[t.target_kind] = kind_counts.get(t.target_kind, 0) + 1
        return {
            "run_id": self.run_id,
            "total_targets": len(self.targets),
            "total_raws_mapped": sum(len(t.raw_files) for t in self.targets),
            "orphan_raws": len(self.orphan_raws),
            "orphan_compiled": len(self.orphan_compiled),
            "kind_counts": kind_counts,
        }


def _detect_target_kind(
    raw_path: Path,
    title: str,
    body: str,
    fm: dict[str, Any],
    category: str,
    target_root: Path,
    config: DomainConfig,
) -> tuple[str, str, str, str, str]:
    """Detect target kind and resolved category/subcategory.

    Returns (kind, resolved_category, subcategory, stock_code, stock_name).
    See also _detect_all_targets() for multi-target support.
    """
    # Stock detection
    identity = _stock_identity_from_raw_path(raw_path)
    if identity:
        code, name = identity
        return "stock", STOCK_MERGE_CATEGORY, "", code, name

    # Check if it has a stock code in frontmatter
    for key in ("stock_code", "security_code", "ticker", "code"):
        stock_code = _normalize_stock_ref(fm.get(key))
        if stock_code:
            stock_name = str(fm.get("stock_name") or fm.get("security_name") or "").strip()
            return "stock", STOCK_MERGE_CATEGORY, "", stock_code, stock_name or stock_code

    # Concept/industry
    concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
    if concept_candidate:
        concept_category, concept_subcategory = concept_candidate
        return "concept", concept_category, concept_subcategory, "", ""

    # Category-based routing
    cat_lower = category.lower() if category else ""
    if any(kw in cat_lower for kw in ("复盘", "recap")):
        return "recap", category, "", "", ""
    if any(kw in cat_lower for kw in ("政策", "policy")):
        return "policy", category, "", "", ""
    if any(kw in cat_lower for kw in ("事件", "event")):
        return "event", category, "", "", ""
    if any(kw in cat_lower for kw in ("规则", "rule")):
        return "rule", category, "", "", ""
    if any(kw in cat_lower for kw in ("方法", "method")):
        return "method", category, "", "", ""
    if any(kw in cat_lower for kw in ("宏观", "macro")):
        return "macro", category, "", "", ""

    # Fallback: use category
    return "other", category, "", "", ""


def _detect_all_targets(
    raw_path: Path,
    title: str,
    body: str,
    fm: dict[str, Any],
    category: str,
    target_root: Path,
    config: DomainConfig,
) -> list[tuple[str, str, str, str, str]]:
    """Detect ALL possible targets for a raw file.

    Like _detect_target_kind() but returns multiple (kind, resolved_category,
    subcategory, stock_code, stock_name) tuples for multi-target scenarios.

    Detects:
    - Stock targets from filename/MD frontmatter/body content
    - Concept targets from body content
    - Category-based targets (recap, policy, etc.)
    - Fallback to the primary detected kind

    Returns at least 1 tuple (the fallback).
    """
    targets: list[tuple[str, str, str, str, str]] = []

    # ── 1. Stock targets from filename ──────────────────────────────────────
    identity = _stock_identity_from_raw_path(raw_path)
    if identity:
        code, name = identity
        targets.append(("stock", STOCK_MERGE_CATEGORY, "", code, name))

    # ── 2. Stock targets from frontmatter ────────────────────────────────────
    for key in ("stock_code", "security_code", "ticker", "code"):
        stock_code = _normalize_stock_ref(fm.get(key))
        if stock_code:
            stock_name = str(fm.get("stock_name") or fm.get("security_name") or "").strip()
            target = ("stock", STOCK_MERGE_CATEGORY, "", stock_code, stock_name or stock_code)
            if target not in targets:
                targets.append(target)
            break  # only first matching key

    # ── 3. Stock targets from body content ──────────────────────────────────
    # Only when body has substantial content (>200 chars)
    if len(body) > 200:
        try:
            body_identity = _stock_identity_from_raw_content(
                raw_path, target_root=None,
                frontmatter=fm, title=title, body=body,
            )
        except Exception:
            body_identity = None
        if body_identity:
            sc, sn = body_identity
            target = ("stock", STOCK_MERGE_CATEGORY, "", sc, sn or sc)
            if target not in targets:
                targets.append(target)

    # ── 4. Concept/industry targets ─────────────────────────────────────────
    try:
        concept_candidate = _finance_concept_candidate(raw_path, title, body, config=config)
    except Exception:
        concept_candidate = None
    if concept_candidate:
        concept_category, concept_subcategory = concept_candidate
        target = ("concept", concept_category, concept_subcategory, "", "")
        if target not in targets:
            targets.append(target)

    # ── 5. Category-based targets ───────────────────────────────────────────
    cat_lower = category.lower() if category else ""
    if any(kw in cat_lower for kw in ("复盘", "recap")):
        target = ("recap", category, "", "", "")
        if target not in targets:
            targets.append(target)
    if any(kw in cat_lower for kw in ("政策", "policy")):
        target = ("policy", category, "", "", "")
        if target not in targets:
            targets.append(target)
    if any(kw in cat_lower for kw in ("事件", "event")):
        target = ("event", category, "", "", "")
        if target not in targets:
            targets.append(target)
    if any(kw in cat_lower for kw in ("规则", "rule")):
        target = ("rule", category, "", "", "")
        if target not in targets:
            targets.append(target)
    if any(kw in cat_lower for kw in ("方法", "method")):
        target = ("method", category, "", "", "")
        if target not in targets:
            targets.append(target)
    if any(kw in cat_lower for kw in ("宏观", "macro")):
        target = ("macro", category, "", "", "")
        if target not in targets:
            targets.append(target)

    # ── 6. Fallback: if nothing matched, use 'other' ─────────────────────────
    if not targets:
        targets.append(("other", category, "", "", ""))

    return targets


def _detect_target_path(
    target_kind: str,
    target_category: str,
    target_title: str,
    raw_path: Path,
    subcategory: str,
    target_root: Path,
    config: DomainConfig,
    stock_code: str = "",
    stock_name: str = "",
) -> str:
    """Compute the compiled target path for a target."""
    if target_kind == "stock" and stock_code:
        normalized = _normalize_stock_ref(stock_code)
        if normalized:
            return f"{STOCK_MERGE_CATEGORY}/{normalized}-{stock_name}.md"
        return f"{STOCK_MERGE_CATEGORY}/{target_title}.md"

    if target_kind == "concept" and subcategory:
        stem = subcategory.replace("\\", "/").strip("/").split("/")[-1]
        return f"{target_category}/{stem}.md"

    if target_kind == "recap":
        # Try to extract date from title or raw path
        date_match = DATE_RE.search(target_title) or DATE_RE.search(raw_path.stem)
        if date_match:
            date_str = date_match.group(1)
            effect = target_title.replace(date_str, "").strip(" -_").strip() or target_category
            return f"{target_category}/{date_str}-{effect}.md"
        return f"{target_category}/{target_title}.md"

    # For policy/event/rule/method/macro: use title as filename
    safe_title = re.sub(r"[\\/]+", "_", target_title).strip(".-_")
    if not safe_title:
        safe_title = raw_path.stem
    return f"{target_category}/{safe_title}.md"


def _count_markers(body: str) -> tuple[int, int, int]:
    """Count SOURCE, EXPIRED, CONFLICT markers in body."""
    source_count = len(re.findall(r"<!-- SOURCE:", body))
    expired_count = len(re.findall(r"<!-- EXPIRED:", body))
    conflict_count = len(re.findall(r"<!-- CONFLICT:", body))
    return source_count, expired_count, conflict_count


def _has_manual_notes(body: str) -> bool:
    return "## Manual Notes" in body and body.split("## Manual Notes", 1)[-1].strip() not in ("",)


def _target_category_from_path(target_path: str) -> str:
    """Extract category from a target path like '个股分析/xxx.md'."""
    parts = target_path.split("/")
    if len(parts) >= 2:
        return parts[0]
    return "other"


def build_source_graph(
    raw_root: Path,
    compiled_root: Path,
    domain: str = "finance",
    *,
    run_id: str | None = None,
) -> SourceGraph:
    """Scan raw and compiled to build a target→raw mapping manifest.

    1. For each raw file, determine its target compiled page.
    2. Group raws by target.
    3. For each target, record metadata (kind, category, etc.).
    4. Identify orphan raws and orphan compiled pages.
    """
    config = get_domain_config(domain)
    from datetime import datetime, timezone
    run_id = run_id or f"recompile-{domain}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    graph = SourceGraph(
        run_id=run_id,
        generated_at=now_iso(),
        raw_root=str(raw_root),
        compiled_root=str(compiled_root),
        domain=domain,
    )

    # Step 1: Scan all raw files and determine targets
    target_map: dict[str, TargetJob] = {}  # target_path -> TargetJob
    all_raw_paths: list[Path] = []

    if raw_root.exists():
        all_raw_paths = sorted(raw_root.rglob("*.md"))

    for raw_path in all_raw_paths:
        if raw_path.name == "index.md":
            continue
        try:
            fm, body = load_markdown(raw_path)
        except Exception:
            continue

        title = markdown_title(fm, body, raw_path.stem)
        category = _resolve_category(config, raw_path, raw_root, title, fm, body, None)

        kind, resolved_cat, subcategory, stock_code, stock_name = _detect_target_kind(
            raw_path, title, body, fm, category, compiled_root, config,
        )

        target_rel = _detect_target_path(
            kind, resolved_cat, title, raw_path, subcategory, compiled_root, config,
            stock_code=stock_code, stock_name=stock_name,
        )

        raw_ref = _wiki_relative(raw_path)

        if target_rel in target_map:
            target_map[target_rel].raw_files.append(raw_ref)
        else:
            # Check if old compiled exists
            old_compiled = compiled_root / target_rel
            old_compiled_str = ""
            has_manual = False
            src_count = exp_count = con_count = 0
            if old_compiled.exists():
                old_compiled_str = _wiki_relative(old_compiled)
                try:
                    _, old_body = load_markdown(old_compiled)
                    has_manual = _has_manual_notes(old_body)
                    src_count, exp_count, con_count = _count_markers(old_body)
                except Exception:
                    pass

            # Determine confidence
            confidence = "high"
            pending_reason = ""
            if kind == "other" and not resolved_cat:
                confidence = "low"
                pending_reason = "category_unresolved"
            elif kind == "concept" and not subcategory:
                confidence = "medium"
                pending_reason = "subcategory_inferred"

            target_map[target_rel] = TargetJob(
                target_path=target_rel,
                target_kind=kind,
                target_category=resolved_cat or _target_category_from_path(target_rel),
                target_title=title,
                raw_files=[raw_ref],
                old_compiled_path=old_compiled_str,
                confidence=confidence,
                pending_reason=pending_reason,
                rename_from="",
                stock_code=stock_code,
                stock_name=stock_name,
                subcategory=subcategory,
                has_manual_notes=has_manual,
                source_marker_count=src_count,
                expired_marker_count=exp_count,
                conflict_marker_count=con_count,
            )

    # Step 2: Identify orphan compiled pages (compiled pages not in any target)
    all_compiled_paths: list[Path] = []
    if compiled_root.exists():
        all_compiled_paths = sorted(compiled_root.rglob("*.md"))

    target_paths = set(target_map.keys())
    for compiled_path in all_compiled_paths:
        if compiled_path.name == "index.md" or compiled_path.name == "README.md":
            continue
        try:
            rel = _wiki_relative(compiled_path)
        except ValueError:
            continue
        # Normalize: strip the domain prefix if present
        normalized = rel
        if normalized.startswith("finance/compiled/"):
            normalized = normalized[len("finance/compiled/"):]
        if normalized not in target_paths:
            graph.orphan_compiled.append(rel)

    # Step 3: Identify orphan raws
    all_mapped_raws: set[str] = set()
    for job in target_map.values():
        all_mapped_raws.update(job.raw_files)

    for raw_path in all_raw_paths:
        try:
            raw_ref = _wiki_relative(raw_path)
        except ValueError:
            continue
        if raw_ref not in all_mapped_raws:
            graph.orphan_raws.append(raw_ref)

    # Step 4: Assemble
    graph.targets = sorted(target_map.values(), key=lambda t: (t.target_kind, t.target_path))

    # Stats
    graph.stats = {
        "total_raw_files": len(all_raw_paths),
        "total_compiled_files": len(all_compiled_paths),
        "total_targets": len(graph.targets),
        "targets_by_kind": {},
    }
    for job in graph.targets:
        kind = job.target_kind
        graph.stats["targets_by_kind"][kind] = graph.stats["targets_by_kind"].get(kind, 0) + 1

    return graph
