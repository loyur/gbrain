from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ._shared import (
    WORKSPACE_ROOT,
    DomainConfig,
    append_markdown_log,
    backup_directory,
    dump_markdown,
    ensure_dir,
    FINANCE_CATEGORIES,
    get_domain_config,
    infer_category,
    load_markdown,
    markdown_title,
    normalize_frontmatter,
    slugify,
    today_str,
)
from .compiler import rebuild_cross_references



def _iter_flat_compiled_files(compiled_root: Path) -> list[Path]:
    """Return only legacy flat compiled pages at the compiled root.

    Category subdirectories are handled by ``_iter_category_files``; this
    helper intentionally excludes nested pages so migration logic can detect
    pre-category root-level files without reprocessing category content.
    """
    return sorted(path for path in compiled_root.glob("*.md") if path.is_file())



def _iter_category_files(compiled_root: Path) -> list[Path]:
    return sorted(path for path in compiled_root.rglob("*.md") if path.is_file())


def _standard_category(config: DomainConfig, category: str) -> str | None:
    if category in config.categories:
        return category
    if config.domain == "finance":
        if category == "tushare":
            return None
    return None


def _compiled_source_category(config: DomainConfig, path: Path, title: str, body: str) -> str:
    rel_parts = path.relative_to(config.compiled_dir).parts
    current_category = rel_parts[0] if rel_parts else ""
    mapped = _standard_category(config, current_category)
    if mapped:
        return mapped
    return infer_category(config.domain, path, title, body)


def _dedup_target_path(target_path: Path, source_path: Path) -> Path:
    if not target_path.exists() or target_path == source_path:
        return target_path
    source_hint = slugify(source_path.parent.name)
    candidate = target_path.with_name(f"{target_path.stem}__from-{source_hint}{target_path.suffix}")
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = target_path.with_name(f"{target_path.stem}__from-{source_hint}-{idx}{target_path.suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def _remove_empty_nonstandard_dirs(config: DomainConfig, dry_run: bool) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for top_dir in sorted(path for path in config.compiled_dir.iterdir() if path.is_dir()):
        if top_dir.name in config.categories:
            continue
        for directory in sorted((p for p in top_dir.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            try:
                is_empty = not any(directory.iterdir())
            except FileNotFoundError:
                continue
            if is_empty and not dry_run:
                directory.rmdir()
        try:
            is_empty = not any(top_dir.iterdir())
        except FileNotFoundError:
            continue
        if is_empty:
            actions.append({"action": "remove_empty_dir", "path": top_dir.relative_to(config.root_dir).as_posix()})
            if not dry_run:
                top_dir.rmdir()
    return actions



def _category_index_content(config: DomainConfig, category: str, entries: list[tuple[str, str]]) -> str:
    lines = [f"# {category}", "", f"> {config.domain.upper()} Wiki 板块：{category}", "", "## 页面目录", ""]
    if not entries:
        lines.append("- 暂无页面")
    else:
        for title, rel_path in entries:
            lines.append(f"- [[{rel_path}|{title}]]")
    lines.append("")
    return "\n".join(lines)


def _category_index_name(config: DomainConfig) -> str:
    return "README.md" if config.domain == "finance" else "index.md"


def build_indexes(config: DomainConfig) -> dict[str, Any]:
    ensure_dir(config.compiled_dir)
    top_entries: list[str] = []
    created: list[str] = []

    for category in config.categories:
        category_dir = ensure_dir(config.compiled_dir / category)
        page_entries: list[tuple[str, str]] = []
        for page in sorted(category_dir.rglob("*.md")):
            if page.name in {"index.md", "README.md"}:
                continue
            fm, body = load_markdown(page)
            title = markdown_title(fm, body, page.stem)
            page_entries.append((title, page.relative_to(config.root_dir).as_posix()))
        category_index = category_dir / _category_index_name(config)
        fm = normalize_frontmatter(
            frontmatter={},
            title=f"{category}索引",
            domain=config.domain,
            category=category,
            doc_type="index",
            generated_by="wiki_manager",
        )
        fm["updated"] = today_str()
        category_index.write_text(dump_markdown(fm, _category_index_content(config, category, page_entries)), encoding="utf-8")
        created.append(category_index.relative_to(config.root_dir).as_posix())
        top_entries.append(f"- [[compiled/{category}/{category_index.name}|{category}]]（{len(page_entries)}篇）")

    compiled_index = config.compiled_dir / "index.md"
    compiled_fm = normalize_frontmatter(
        frontmatter={},
        title=f"{config.domain.upper()} Compiled 索引",
        domain=config.domain,
        category=None,
        doc_type="index",
        generated_by="wiki_manager",
    )
    compiled_fm["updated"] = today_str()
    compiled_body = "\n".join([f"# {config.domain.upper()} Compiled 索引", "", "## 板块导航", "", *top_entries, ""])
    compiled_index.write_text(dump_markdown(compiled_fm, compiled_body), encoding="utf-8")
    created.append(compiled_index.relative_to(config.root_dir).as_posix())

    compiled_log = config.compiled_dir / "log.md"
    compiled_log_fm = normalize_frontmatter(
        frontmatter={},
        title=f"{config.domain.upper()} Compiled 日志",
        domain=config.domain,
        category=None,
        doc_type="log",
        generated_by="wiki_manager",
    )
    compiled_log_fm["updated"] = today_str()
    compiled_log_body = "\n".join([
        f"# {config.domain.upper()} Compiled 日志",
        "",
        f"- 最近重建日期：{today_str()}",
        f"- 板块数量：{len(config.categories)}",
        "",
    ])
    compiled_log.write_text(dump_markdown(compiled_log_fm, compiled_log_body), encoding="utf-8")
    created.append(compiled_log.relative_to(config.root_dir).as_posix())

    root_index_body = "\n".join([
        f"# {config.domain.upper()} 知识库索引",
        "",
        "## 编译板块",
        "",
        *top_entries,
        "",
        "## 原始素材",
        "",
        f"- [[raw/|{config.domain.upper()} raw 目录]]",
        "",
    ])
    root_index_fm = normalize_frontmatter(
        frontmatter={},
        title=f"{config.domain.upper()} 知识库索引",
        domain=config.domain,
        category=None,
        doc_type="index",
        generated_by="wiki_manager",
    )
    root_index_fm["updated"] = today_str()
    config.root_index.write_text(dump_markdown(root_index_fm, root_index_body), encoding="utf-8")
    created.append(config.root_index.relative_to(config.root_dir).as_posix())
    return {"domain": config.domain, "updated_indexes": created}



def _update_compiled_page(config: DomainConfig, path: Path, category: str, dry_run: bool) -> tuple[Path, dict[str, Any]]:
    frontmatter, body = load_markdown(path)
    title = markdown_title(frontmatter, body, path.stem)
    new_fm = normalize_frontmatter(
        frontmatter=frontmatter,
        title=title,
        domain=config.domain,
        category=category,
        doc_type=str(frontmatter.get("type") or "compiled"),
        generated_by="wiki_manager",
    )
    new_fm["updated"] = today_str()
    target_dir = ensure_dir(config.compiled_dir / category)
    target_path = target_dir / path.name
    if not dry_run:
        if target_path != path:
            if target_path.exists():
                target_path = _dedup_target_path(target_path, path)
            target_path.write_text(dump_markdown(new_fm, body), encoding="utf-8")
            if path.exists():
                path.unlink()
        else:
            path.write_text(dump_markdown(new_fm, body), encoding="utf-8")
    else:
        # dry-run: also resolve dedup so the returned path reflects the actual target
        if target_path != path and target_path.exists():
            target_path = _dedup_target_path(target_path, path)
    return target_path, new_fm



def maintain_domain(config: DomainConfig, *, dry_run: bool = False, migrate_compiled: bool = True) -> dict[str, Any]:
    ensure_dir(config.compiled_dir)
    actions: list[dict[str, Any]] = []
    backup_path = None
    flat_files = [path for path in _iter_flat_compiled_files(config.compiled_dir) if path.name not in {"index.md", "log.md"}]
    if migrate_compiled and flat_files and not dry_run:
        backup_path = backup_directory(config.compiled_dir)

    # Track planned target paths for dry-run dedup (files not on disk yet)
    _planned_targets: set[Path] = set()

    for path in flat_files:
        frontmatter, body = load_markdown(path)
        title = markdown_title(frontmatter, body, path.stem)
        category = _compiled_source_category(config, path, title, body)
        target_path, _ = _update_compiled_page(config, path, category, dry_run)
        _planned_targets.add(target_path)
        actions.append(
            {
                "action": "migrate_compiled",
                "from": path.relative_to(config.root_dir).as_posix(),
                "to": target_path.relative_to(config.root_dir).as_posix(),
                "category": category,
            }
        )

    for path in list(_iter_category_files(config.compiled_dir)):
        rel_parts = path.relative_to(config.compiled_dir).parts
        if path.name in {"index.md", "log.md"}:
            continue
        if len(rel_parts) < 2:
            continue
        current_category = rel_parts[0]
        frontmatter, body = load_markdown(path)
        title = markdown_title(frontmatter, body, path.stem)
        desired_category = _compiled_source_category(config, path, title, body)
        target_path, new_fm = _update_compiled_page(config, path, desired_category, dry_run)
        # Dry-run dedup: if another action already planned the same target, rename
        if dry_run and target_path in _planned_targets:
            source_hint = slugify(path.parent.name)
            candidate = target_path.with_name(f"{target_path.stem}__from-{source_hint}{target_path.suffix}")
            idx = 2
            while candidate in _planned_targets:
                candidate = target_path.with_name(f"{target_path.stem}__from-{source_hint}-{idx}{target_path.suffix}")
                idx += 1
            target_path = candidate
        _planned_targets.add(target_path)
        if desired_category != current_category:
            actions.append(
                {
                    "action": "reclassify_compiled",
                    "from": path.relative_to(config.root_dir).as_posix(),
                    "to": target_path.relative_to(config.root_dir).as_posix(),
                    "category": desired_category,
                }
            )
        elif not dry_run:
            path.write_text(dump_markdown(new_fm, body), encoding="utf-8")

    index_result = build_indexes(config)
    cross_refs_result = rebuild_cross_references(config.compiled_dir, config.domain, dry_run=dry_run)
    if not dry_run:
        log_items = [f"重构 compiled 目录为板块子目录，更新页面 category/frontmatter（{len(actions)} 个文件）"]
        if backup_path:
            log_items.append(f"迁移备份：{backup_path.relative_to(config.root_dir).as_posix()}")
        append_markdown_log(config.root_log, today_str(), log_items)
        append_markdown_log(config.compiled_dir / "log.md", today_str(), log_items)
    return {
        "domain": config.domain,
        "dry_run": dry_run,
        "backup": backup_path.relative_to(config.root_dir).as_posix() if backup_path else None,
        "actions": actions,
        "index": index_result,
        "cross_refs": cross_refs_result,
    }



def notify_review(config: DomainConfig, *, days: int = 14, limit: int = 20) -> dict[str, Any]:
    cutoff = datetime.now() - timedelta(days=days)
    stale: list[dict[str, Any]] = []
    for path in sorted(config.compiled_dir.rglob("*.md")):
        if path.name in {"index.md", "log.md"}:
            continue
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        if mtime <= cutoff:
            stale.append(
                {
                    "path": path.relative_to(config.root_dir).as_posix(),
                    "updated": mtime.strftime("%Y-%m-%d %H:%M"),
                    "stale_days": (datetime.now() - mtime).days,
                }
            )
    stale.sort(key=lambda item: item["stale_days"], reverse=True)
    report = {
        "domain": config.domain,
        "date": today_str().replace("-", ""),
        "days_threshold": days,
        "total_stale": len(stale),
        "top_stale": stale[:limit],
    }
    out_dir = ensure_dir(WORKSPACE_ROOT / "run" / "wiki")
    out_file = out_dir / f"review_notify_{config.domain}_{report['date']}.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report



def notify_review_all(*, days: int = 14, limit: int = 20) -> dict[str, Any]:
    reports = {domain: notify_review(get_domain_config(domain), days=days, limit=limit) for domain in ("ai", "finance")}
    merged = {
        "date": today_str().replace("-", ""),
        "days_threshold": days,
        "total_stale": sum(item["total_stale"] for item in reports.values()),
        "top_stale": sorted(
            [
                {"domain": domain, **entry}
                for domain, report in reports.items()
                for entry in report["top_stale"]
            ],
            key=lambda item: item["stale_days"],
            reverse=True,
        )[:limit],
        "domains": reports,
    }
    out_dir = ensure_dir(WORKSPACE_ROOT / "run" / "wiki")
    out_file = out_dir / f"review_notify_{merged['date']}.json"
    out_file.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged



def maintain_all(*, dry_run: bool = False, migrate_compiled: bool = True) -> dict[str, Any]:
    results = {
        domain: maintain_domain(get_domain_config(domain), dry_run=dry_run, migrate_compiled=migrate_compiled)
        for domain in ("ai", "finance")
    }
    return {"ok": True, "results": results}
