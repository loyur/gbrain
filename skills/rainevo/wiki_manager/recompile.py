"""recompile.py — Finance compiled 二次编译 orchestrator."""
from __future__ import annotations
import argparse, json, os, shutil, sys, time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from ._shared import (WORKSPACE_ROOT, WIKI_ROOT, DomainConfig, dump_markdown, ensure_dir, get_domain_config, load_markdown, markdown_title, normalize_frontmatter, now_iso, today_str)
from .compiler import _content_hash, _load_compiled_state, _save_compiled_state, maybe_update_hot_index_after_compile
from .llm_adapter import call_with_fallback, fallback_stats
from .normalizers import (_apply_subcategory, _build_unified_prompt, _compiled_target_path, _enrich_compiled_body, _finance_category_is_pending, _finance_concept_candidate, _finance_frontmatter_hint, _infer_subcategory, _manual_notes, _normalize_generated, _render_generated, _resolve_category, render_source_block, render_source_marker, render_expired_marker, render_conflict_marker, render_expire_block, render_conflict_block, inject_source_markers)
from .renderer import _wiki_relative
from .source_graph import SourceGraph, TargetJob, build_source_graph, _target_category_from_path
from .stock_merge import (STOCK_MERGE_CATEGORY, _stock_identity_from_raw_content, _stock_identity_from_raw_path, _stock_merged_compiled_path, _stock_raw_groups, _group_compile_inputs, _stock_group_key)
from .batch import _format_attempt_errors
from .quality import quality_report_dict

RECOMPILE_RUNS_ROOT = WORKSPACE_ROOT / "run" / "finance_recompile"

def _timestamp_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

def _shadow_dir(run_id: str) -> Path:
    return RECOMPILE_RUNS_ROOT / run_id / "compiled_shadow"

def _promote_log_path(run_id: str) -> Path:
    return RECOMPILE_RUNS_ROOT / run_id / "promote_log.json"

def _backup_dir(run_id: str) -> Path:
    return RECOMPILE_RUNS_ROOT / run_id / "backup"

def _plan_path(run_id: str) -> Path:
    return RECOMPILE_RUNS_ROOT / run_id / "source_graph.json"

def _load_or_build_source_graph(raw_root: Path, compiled_root: Path, domain: str, run_id: str | None) -> SourceGraph:
    active_run_id = run_id or _timestamp_run_id()
    plan_path = _plan_path(active_run_id)
    if plan_path.exists():
        data = json.loads(plan_path.read_text(encoding="utf-8"))
        graph = SourceGraph(run_id=data["run_id"], generated_at=data["generated_at"], raw_root=data["raw_root"], compiled_root=data["compiled_root"], domain=data["domain"])
        for t in data.get("targets", []):
            graph.targets.append(TargetJob(**t))
        graph.orphan_raws = data.get("orphan_raws", [])
        graph.orphan_compiled = data.get("orphan_compiled", [])
        graph.stats = data.get("stats", {})
        return graph
    graph = build_source_graph(raw_root, compiled_root, domain, run_id=active_run_id)
    ensure_dir(plan_path.parent)
    graph.save(plan_path)
    return graph

def _compile_target_to_shadow(job: TargetJob, *, raw_root: Path, compiled_root: Path, shadow_root: Path, config: DomainConfig, system_context: str) -> dict[str, Any] | None:
    target_shadow = shadow_root / job.target_path
    ensure_dir(target_shadow.parent)
    if not job.raw_files:
        return None
    loaded_files: list[dict[str, Any]] = []
    for raw_ref in job.raw_files:
        raw_path = WIKI_ROOT / raw_ref
        if not raw_path.exists():
            continue
        try:
            fm, body = load_markdown(raw_path)
            title = markdown_title(fm, body, raw_path.stem)
            loaded_files.append({"raw_path": raw_path, "frontmatter": fm, "body": body, "title": title, "category": job.target_category, "subcategory": job.subcategory})
        except Exception:
            continue
    if not loaded_files:
        return None
    existing_fm: dict[str, Any] = {}
    existing_body = ""
    if job.old_compiled_path:
        old_path = WIKI_ROOT / job.old_compiled_path
        if old_path.exists():
            try:
                existing_fm, existing_body = load_markdown(old_path)
            except Exception:
                pass
    manual_notes = _manual_notes(existing_body)
    MAX_FULL_RAW = 5
    all_items = list(enumerate(loaded_files, start=1))
    if len(all_items) > MAX_FULL_RAW:
        historical_items = all_items[:-MAX_FULL_RAW]
        recent_items = all_items[-MAX_FULL_RAW:]
    else:
        historical_items = []
        recent_items = all_items
    parts = []
    if historical_items:
        hist_entries = []
        for idx, item in historical_items:
            full_text = (item["body"] or "").strip()
            preview = full_text[:300].replace("\n", " ") + ("..." if len(full_text) > 300 else "")
            hist_entries.append("### Raw S%d (历史来源): %s\n- 原始标题: %s\n- 内容预览: %s\n" % (idx, _wiki_relative(item["raw_path"]), item["title"], preview))
        parts.append("## 历史 raw 来源（摘要预览）\n\n" + "\n\n".join(hist_entries))
    recent_entries = []
    for idx, item in recent_items:
        recent_entries.append("## Raw 来源 S%d: %s\n- 原始标题: %s\n\n%s" % (idx, _wiki_relative(item["raw_path"]), item["title"], item["body"].strip()))
    parts.append("## 最新 raw 来源（完整内容）\n\n" + "\n\n---\n\n".join(recent_entries))
    # Full compilation path — inject existing compiled content (fix: existing body missing)
    if existing_body:
        existing_for_prompt = existing_body[:8000] if len(existing_body) > 8000 else existing_body
        merged_body = (
            "### 已有 compiled 页面内容（必须完整保留，不可丢弃任何 section）\n"
            f"{existing_for_prompt}\n\n"
            "### 新增 raw 素材（请整合到上方已有页面中，保留已有内容，追加/更新新信息）\n"
            + "\n\n---\n\n".join(parts)
        )
    else:
        merged_body = "\n\n---\n\n".join(parts)
    raw_sources = [_wiki_relative(item["raw_path"]) for item in loaded_files]
    if job.target_kind == "stock" and job.stock_code:
        title = f"{job.stock_name} ({job.stock_code})" if job.stock_name else job.stock_code
    else:
        title = job.target_title
    prompt = _build_unified_prompt(config.domain, title, job.target_category, merged_body, raw_sources, manual_notes, existing_body=existing_body)
    raw_stats_key = ",".join(raw_sources)
    generated, provider_used = call_with_fallback(prompt, max_tokens=8000, system_context=system_context, raw_path=raw_stats_key)
    attempts = fallback_stats.records_for_path(raw_stats_key)
    used_fallback = False
    if not generated.strip():
        raise RuntimeError(
            f"LLM produced empty output for {title} ({job.stock_code or 'no code'}). "
            "_heuristic_compile fallback is forbidden — all compilation must use LLM."
        )
    generated = _normalize_generated(title, generated)
    source_blocks: list[str] = []
    for idx, item in enumerate(loaded_files, start=1):
        source_name = item["title"] or _wiki_relative(item["raw_path"])
        raw_ref = _wiki_relative(item["raw_path"])
        fm = item.get("frontmatter", {})
        date_str = str(fm.get("published_at") or fm.get("publish_date") or fm.get("date") or "").strip()[:10]
        if not date_str:
            import re as _re
            date_match = _re.search(r"(\d{4}[-_]\d{2}[-_]\d{2})", item["raw_path"].stem)
            if date_match:
                date_str = date_match.group(1).replace("_", "-")
        if not date_str:
            date_str = today_str()
        body_preview = item["body"].strip()[:500]
        source_block = render_source_block(source_name, date_str, "### %s %s：%s\n\n- 来源：%s\n- 内容摘要：%s\n" % (date_str, source_name, item["title"], raw_ref, body_preview))
        source_blocks.append(source_block)
    if source_blocks:
        generated = generated.rstrip() + "\n\n" + "\n\n".join(source_blocks) + "\n"
    if job.target_kind == "stock":
        from .normalizers import _ensure_stock_canonical_sections
        generated = _ensure_stock_canonical_sections(generated, loaded_files)
    normalized_fm = normalize_frontmatter(frontmatter={**existing_fm, **(loaded_files[0]["frontmatter"] if loaded_files else {})}, title=title, domain=config.domain, category=job.target_category, doc_type="compiled", generated_by="wiki_manager.recompile")
    if job.subcategory:
        _apply_subcategory(normalized_fm, job.subcategory)
    if job.target_kind == "stock":
        normalized_fm["page_kind"] = "canonical_stock"
        normalized_fm["stock_code"] = job.stock_code
        normalized_fm["stock_name"] = job.stock_name
    normalized_fm["sources"] = raw_sources
    normalized_fm["updated"] = today_str()
    normalized_fm["recompile_run"] = {"run_id": job.target_path, "compiled_at": now_iso(), "source_count": len(raw_sources), "llm_provider": provider_used}
    generated = _enrich_compiled_body(generated, target_root=compiled_root, target_path=compiled_root / job.target_path, category=job.target_category, frontmatter=normalized_fm, source_infos=loaded_files, stock_code=job.stock_code or None)
    rendered_body = _render_generated(generated)
    if manual_notes.strip() and manual_notes.strip() != "## Manual Notes":
        rendered_body = rendered_body + "\n" + manual_notes
    else:
        rendered_body = rendered_body + "\n## Manual Notes\n\n"
    quality_report = quality_report_dict(normalized_fm, rendered_body)
    content = dump_markdown(normalized_fm, rendered_body)
    target_shadow.write_text(content, encoding="utf-8")
    return {"target": job.target_path, "shadow_path": _wiki_relative(target_shadow), "kind": job.target_kind, "category": job.target_category, "raw_count": len(raw_sources), "used_fallback": used_fallback, "llm_provider": provider_used, "quality": quality_report, "has_manual_notes": job.has_manual_notes}

def recompile_plan(raw_root: Path, compiled_root: Path, domain: str = "finance", *, target_kind: str | None = None, limit: int | None = None) -> dict[str, Any]:
    graph = _load_or_build_source_graph(raw_root, compiled_root, domain, run_id=None)
    targets = graph.targets
    if target_kind:
        targets = [t for t in targets if t.target_kind == target_kind]
    if limit:
        targets = targets[:limit]
    summary = graph.summary()
    summary["filtered_targets"] = len(targets)
    summary["by_kind"] = {}
    for t in targets:
        summary["by_kind"][t.target_kind] = summary["by_kind"].get(t.target_kind, 0) + 1
    print(f"[recompile-plan] run_id={graph.run_id}", flush=True)
    print(f"  total targets: {len(targets)} / {summary['total_targets']}", flush=True)
    print(f"  by kind: {json.dumps(summary['by_kind'], ensure_ascii=False)}", flush=True)
    print(f"  orphan raws: {summary['orphan_raws']}", flush=True)
    print(f"  orphan compiled: {summary['orphan_compiled']}", flush=True)
    return {"run_id": graph.run_id, "plan_path": str(_plan_path(graph.run_id)), "summary": summary, "plan_only": True}

def recompile_exec(raw_root: Path, compiled_root: Path, domain: str = "finance", *, run_id: str | None = None, target_kind: str | None = None, limit: int | None = None, dry_run: bool = False, batch_size: int = 20) -> dict[str, Any]:
    started_at = now_iso()
    started_mono = time.monotonic()
    graph = _load_or_build_source_graph(raw_root, compiled_root, domain, run_id)
    active_run_id = graph.run_id
    shadow_root = _shadow_dir(active_run_id)
    config = get_domain_config(domain)
    system_context = ""
    targets = graph.targets
    if target_kind:
        targets = [t for t in targets if t.target_kind == target_kind]
    if limit:
        targets = targets[:limit]
    print(f"[recompile] run_id={active_run_id} targets={len(targets)} shadow={shadow_root}", flush=True)
    results: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    skipped = 0
    for idx, job in enumerate(targets, start=1):
        print(f"[recompile] [{idx}/{len(targets)}] {job.target_kind}: {job.target_path}...", flush=True)
        try:
            result = _compile_target_to_shadow(job, raw_root=raw_root, compiled_root=compiled_root, shadow_root=shadow_root, config=config, system_context=system_context)
            if result is None:
                skipped += 1
                continue
            results.append(result)
        except Exception as exc:
            failed.append({"target": job.target_path, "error": f"{type(exc).__name__}: {exc}"})
    duration = round(time.monotonic() - started_mono, 3)
    fallback_summary = fallback_stats.summary()
    diff_results = _generate_diff_summary(active_run_id, compiled_root)
    summary = {"run_id": active_run_id, "started_at": started_at, "finished_at": now_iso(), "duration_seconds": duration, "total_targets": len(targets), "compiled": len(results), "failed": len(failed), "skipped": skipped, "shadow_dir": str(shadow_root), "diff_summary": diff_results, "fallback_stats": fallback_summary}
    summary_path = shadow_root.parent / "run_summary.json"
    ensure_dir(summary_path.parent)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[recompile] DONE: compiled={len(results)} failed={len(failed)} skipped={skipped} duration={duration}s", flush=True)
    return summary

def _generate_diff_summary(run_id: str, compiled_root: Path) -> dict[str, Any]:
    shadow_root = _shadow_dir(run_id)
    if not shadow_root.exists():
        return {"error": "shadow dir not found"}
    shadow_files = sorted(shadow_root.rglob("*.md"))
    stats = {"total_shadow": len(shadow_files), "new_files": 0, "modified_files": 0, "unchanged_files": 0, "details": []}
    for shadow_path in shadow_files:
        try:
            rel = _wiki_relative(shadow_path)
        except ValueError:
            rel = str(shadow_path.relative_to(shadow_root))
        existing_path = compiled_root / rel
        shadow_hash = _content_hash(shadow_path)
        if not existing_path.exists():
            stats["new_files"] += 1
            stats["details"].append({"path": rel, "status": "new"})
        else:
            existing_hash = _content_hash(existing_path)
            if shadow_hash != existing_hash:
                stats["modified_files"] += 1
                stats["details"].append({"path": rel, "status": "modified"})
            else:
                stats["unchanged_files"] += 1
    return stats

def recompile_promote(run_id: str, compiled_root: Path, domain: str = "finance", *, dry_run: bool = False, batch_limit: int | None = None) -> dict[str, Any]:
    shadow_root = _shadow_dir(run_id)
    backup_root = _backup_dir(run_id)
    promote_log: list[dict[str, Any]] = []
    if not shadow_root.exists():
        return {"error": "shadow dir not found", "run_id": run_id}
    shadow_files = sorted(shadow_root.rglob("*.md"))
    if batch_limit:
        shadow_files = shadow_files[:batch_limit]
    promoted = 0
    backed_up = 0
    errors: list[dict[str, str]] = []
    for shadow_path in shadow_files:
        try:
            rel = _wiki_relative(shadow_path)
        except ValueError:
            rel = str(shadow_path.relative_to(shadow_root))
        target_path = compiled_root / rel
        backup_path = backup_root / rel
        try:
            if target_path.exists():
                ensure_dir(backup_path.parent)
                shutil.copy2(target_path, backup_path)
                backed_up += 1
            if not dry_run:
                ensure_dir(target_path.parent)
                shutil.copy2(shadow_path, target_path)
            promote_log.append({"path": rel, "action": "promoted", "backed_up": target_path.exists()})
            promoted += 1
        except Exception as exc:
            errors.append({"path": rel, "error": f"{type(exc).__name__}: {exc}"})
    log_path = _promote_log_path(run_id)
    ensure_dir(log_path.parent)
    log_data = {"run_id": run_id, "promoted_at": now_iso(), "dry_run": dry_run, "promoted": promoted, "backed_up": backed_up, "errors": errors, "details": promote_log}
    if not dry_run:
        log_path.write_text(json.dumps(log_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Update hot/index after promote to canonical compiled dir
    compiled_items = [
        {"compiled": str(compiled_root / item["path"])}
        for item in promote_log
        if item.get("action") == "promoted"
    ]
    hot_result = maybe_update_hot_index_after_compile(
        domain=domain,
        target_root=compiled_root,
        canonical_compiled_dir=get_domain_config(domain).compiled_dir,
        dry_run=dry_run,
        compiled_items=compiled_items,
    )
    result = {"run_id": run_id, "dry_run": dry_run, "promoted": promoted, "backed_up": backed_up, "errors": errors, "promote_log": str(log_path)}
    if hot_result:
        result["hot_index"] = hot_result
    return result

def recompile_diff(run_id: str) -> dict[str, Any]:
    summary_path = _shadow_dir(run_id).parent / "run_summary.json"
    if not summary_path.exists():
        return {"error": "run summary not found", "run_id": run_id}
    return json.loads(summary_path.read_text(encoding="utf-8"))

def recompile_status(run_id: str) -> dict[str, Any]:
    plan_path = _plan_path(run_id)
    summary_path = _shadow_dir(run_id).parent / "run_summary.json"
    promote_log = _promote_log_path(run_id)
    result: dict[str, Any] = {"run_id": run_id}
    if plan_path.exists():
        result["plan_exists"] = True
        result["plan_path"] = str(plan_path)
    if summary_path.exists():
        result["summary_exists"] = True
        result["summary"] = json.loads(summary_path.read_text(encoding="utf-8"))
    if promote_log.exists():
        result["promote_log_exists"] = True
        result["promote_log"] = json.loads(promote_log.read_text(encoding="utf-8"))
    return result

def recompile_quality(run_id: str) -> dict[str, Any]:
    shadow_root = _shadow_dir(run_id)
    if not shadow_root.exists():
        return {"error": "shadow dir not found"}
    issues: list[dict[str, Any]] = []
    total = 0
    source_marker_count = 0
    expired_marker_count = 0
    conflict_marker_count = 0
    for md_path in sorted(shadow_root.rglob("*.md")):
        if md_path.name == "index.md":
            continue
        total += 1
        try:
            fm, body = load_markdown(md_path)
        except Exception as exc:
            issues.append({"path": str(md_path.relative_to(shadow_root)), "issue": f"load_error: {exc}"})
            continue
        import re
        src = len(re.findall(r"<!-- SOURCE:", body))
        exp = len(re.findall(r"<!-- EXPIRED:", body))
        con = len(re.findall(r"<!-- CONFLICT:", body))
        source_marker_count += src
        expired_marker_count += exp
        conflict_marker_count += con
        if src == 0:
            issues.append({"path": str(md_path.relative_to(shadow_root)), "issue": "no_source_marker", "severity": "warning"})
        if fm.get("page_kind") == "canonical_stock":
            if not fm.get("stock_code"):
                issues.append({"path": str(md_path.relative_to(shadow_root)), "issue": "stock_page_missing_code", "severity": "error"})
    return {"run_id": run_id, "total_pages": total, "source_marker_count": source_marker_count, "expired_marker_count": expired_marker_count, "conflict_marker_count": conflict_marker_count, "issues": issues, "issue_count": len(issues)}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Finance compiled recompile")
    sub = parser.add_subparsers(dest="command", required=True)
    p_plan = sub.add_parser("plan", help="Build source graph and generate recompile plan")
    p_plan.add_argument("--domain", default="finance")
    p_plan.add_argument("--target-kind", help="Filter by kind: stock, concept, policy, event, rule, method, recap, macro")
    p_plan.add_argument("--limit", type=int, help="Max targets to include")
    p_exec = sub.add_parser("exec", help="Execute recompile to shadow directory")
    p_exec.add_argument("--domain", default="finance")
    p_exec.add_argument("--run-id", help="Resume an existing plan run id")
    p_exec.add_argument("--target-kind", help="Filter by kind")
    p_exec.add_argument("--limit", type=int)
    p_exec.add_argument("--dry-run", action="store_true")
    p_exec.add_argument("--batch-size", type=int, default=20)
    p_promote = sub.add_parser("promote", help="Promote shadow to compiled with backup")
    p_promote.add_argument("run_id", help="Recompile run id")
    p_promote.add_argument("--domain", default="finance")
    p_promote.add_argument("--dry-run", action="store_true")
    p_promote.add_argument("--batch-limit", type=int, help="Max files to promote in this batch")
    p_diff = sub.add_parser("diff", help="Show diff summary for a run")
    p_diff.add_argument("run_id")
    p_quality = sub.add_parser("quality", help="Run quality audit on shadow")
    p_quality.add_argument("run_id")
    p_status = sub.add_parser("status", help="Show status of a recompile run")
    p_status.add_argument("run_id")
    args = parser.parse_args(argv)
    if args.command in ("plan", "exec", "promote"):
        config = get_domain_config(args.domain)
        raw_root = config.raw_dir
        compiled_root = config.compiled_dir
    if args.command == "plan":
        result = recompile_plan(raw_root, compiled_root, args.domain, target_kind=args.target_kind, limit=args.limit)
    elif args.command == "exec":
        result = recompile_exec(raw_root, compiled_root, args.domain, run_id=args.run_id, target_kind=args.target_kind, limit=args.limit, dry_run=args.dry_run, batch_size=args.batch_size)
    elif args.command == "promote":
        result = recompile_promote(args.run_id, compiled_root, args.domain, dry_run=args.dry_run, batch_limit=args.batch_limit)
    elif args.command == "diff":
        result = recompile_diff(args.run_id)
    elif args.command == "quality":
        result = recompile_quality(args.run_id)
    elif args.command == "status":
        result = recompile_status(args.run_id)
    else:
        parser.print_help()
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
