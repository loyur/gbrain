from __future__ import annotations

import concurrent.futures
import signal
import hashlib
import json
import os
import random
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any

from ._shared import (
    WIKI_ROOT,
    WORKSPACE_ROOT,
    DomainConfig,
    ensure_dir,
    generate_shadow_report,
    now_iso,
)
from . import batch as _batch_module
from . import stock_merge as _stock_merge_module
from .llm_adapter import call_parallel, call_with_fallback, fallback_stats
from .planner import CompileJob, CompilePlanner
from .state_index import StateIndex
from .normalizers import (
    AUTO_END,
    AUTO_START,
    CONTEXT_SEED_SECTION_HEADINGS,
    DEFAULT_RAINEVO_COMPILE_CONTEXT,
    FINANCE_CATEGORY_ALIASES_FALLBACK,
    FINANCE_SOURCE_CATEGORY_MAP_FALLBACK,
    FINANCE_SUBCATEGORIES,
    SEMANTIC_RISK_TERMS,
    SOURCE_HEADING_ALIASES,
    TIMELINE_DATE_FIELDS,
    TIMELINE_DATE_RE,
    _append_to_markdown_heading,
    _apply_subcategory,
    _build_unified_prompt,
    _clean_timeline_summary,
    _coerce_str_list,
    _compiled_target_path,
    _assert_category_allowed,
    _enrich_compiled_body as _normalizer_enrich_compiled_body,
    _ensure_category_section,
    _ensure_semantic_risk_section,
    _ensure_source_anchors,
    _ensure_stock_canonical_sections,
    _ensure_thesis_section,
    _finance_category_path_options,
    _finance_category_is_pending,
    _finance_concept_candidate,
    _finance_frontmatter_hint,
    _finance_raw_parent_category,
    _has_markdown_heading,
    _heading_has_substantive_content,
    _heading_name,
    _infer_subcategory,
    _load_prompt,
    _manual_notes,
    _markdown_heading_content,
    _match_path_parts,
    _normalize_generated,
    _normalize_source_heading_aliases,
    _normalize_timeline_date,
    _path_part_options,
    _prompt_overlay_name,
    _render_generated,
    _resolve_category,
    _source_anchor_lines,
    _stock_source_anchor_lines,
    _strip_old_generated,
    _timeline_events_from_sources,
    extract_context_seed_sections,
    load_context_seed_context,
)
from .renderer import (
    _compiled_page_link,
    _compiled_ref,
    _obsidian_link_target,
    _strip_wikilink_ref,
    _wiki_relative,
    dump_markdown,
    load_markdown,
    markdown_title,
    normalize_frontmatter,
)


class CompileJobTimeoutError(TimeoutError):
    """Raised when one resumable compile-plan job exceeds its hard timeout."""


def _run_with_alarm_timeout(timeout_seconds: int, func: Any, *args: Any, **kwargs: Any) -> Any:
    if timeout_seconds <= 0:
        return func(*args, **kwargs)
    if threading.current_thread() is not threading.main_thread():
        return func(*args, **kwargs)

    previous_handler = signal.getsignal(signal.SIGALRM)

    def _handle_timeout(_signum: int, _frame: Any) -> None:
        raise CompileJobTimeoutError(f"compile job exceeded {timeout_seconds}s")

    signal.signal(signal.SIGALRM, _handle_timeout)
    signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
    try:
        return func(*args, **kwargs)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)


def _run_with_thread_timeout(timeout_seconds: int, func: Any, *args: Any, **kwargs: Any) -> Any:
    """Run func with a hard timeout, thread-based so it works off the main thread.

    Unlike the SIGALRM variant, a thread cannot be force-killed: on timeout the
    worker keeps running (its in-flight LLM call will finish or hit the provider's
    own read timeout), but we stop waiting and raise so the job is marked failed
    and the next one proceeds. This matches the existing "timeout = give up on
    this job" contract; the only loss is the ability to interrupt mid-syscall.
    """
    if timeout_seconds <= 0:
        return func(*args, **kwargs)

    result_container: dict[str, Any] = {}

    def _runner() -> None:
        try:
            result_container["value"] = func(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - propagate to caller
            result_container["error"] = exc

    worker = threading.Thread(target=_runner, daemon=True)
    worker.start()
    worker.join(timeout_seconds)
    if worker.is_alive():
        raise CompileJobTimeoutError(f"compile job exceeded {timeout_seconds}s")
    if "error" in result_container:
        raise result_container["error"]
    return result_container.get("value")
from .run_report import RunReport, build_quality_summary
from .size_gate import configure_size_gate, scan_compiled_oversize, summarize_oversize
from .indexer import (
    CATEGORY_INDEX_END,
    CATEGORY_INDEX_START,
    CROSS_REF_INDEX_END,
    CROSS_REF_INDEX_START,
    STATS_INDEX_END,
    STATS_INDEX_START,
    _build_category_index_content,
    _build_sector_membership,
    _build_stats_index_content,
    _explicit_sector_keys,
    _index_page_category,
    _iter_compiled_pages,
    _page_updated_sort_key,
    _provenance_raw_refs,
    _replace_marked_section,
    _resolve_provenance_raw_ref,
    _source_keys,
    _theme_keys,
    _update_recent_index,
    _updated_age_bucket,
    build_cross_references_for_pages,
    check_and_mark_stale_provenance,
    rebuild_cross_references,
    update_cross_references_incremental,
)
from .stock_merge import (
    STOCK_CANONICAL_AGGREGATION_POLICY,
    STOCK_CANONICAL_PAGE_KIND,
    STOCK_CODE_REF_RE,
    STOCK_FILENAME_RE,
    STOCK_MERGE_CATEGORY,
    _build_cross_link_lines,
    _candidate_compiled_paths,
    _group_compile_inputs,
    _normalize_stock_ref,
    _path_is_relative_to,
    _process_stock_raw_group as _stock_process_stock_raw_group,
    _related_sector_pages,
    _stock_compiled_path,
    _stock_group_key,
    _stock_identity_from_compiled,
    _stock_identity_from_raw_path,
    _stock_merged_compiled_path,
    _stock_raw_groups,
)
from .batch import (
    _build_batch_prompt,
    _format_attempt_errors,
    _parse_batch_result,
    _process_raw_batch as _batch_process_raw_batch,
    _process_raw_file as _batch_process_raw_file,
)
from .compile_config import CompileConfig
from .decompose import decompose_long_form_articles


# Thread-safe rate limiter for inter-file staggering
_last_file_start = 0.0
_last_file_lock = threading.Lock()


COMPILED_STATE_STALE_DAYS = 90
COMPILED_STATE_PROTECT_DAYS = 30
AI_SESSION_LOG_RETENTION_PREFIX = "agent-session-log-retention-"
AI_SESSION_LOG_RETENTION_GENERATED_BY = "archive_main_session_logs.py"
AI_SESSION_LOG_RETENTION_MAX_BYTES = 2 * 1024 * 1024


def is_peak_hour() -> bool:
    """Return True if current local hour is within the configured peak window."""
    return CompileConfig.load().is_peak_hour


def _inter_file_delay_seconds(peak: bool, compile_config: CompileConfig | None = None) -> float:
    """Return delay between file processing starts, with small jitter."""
    runtime_config = compile_config or CompileConfig.load()
    base = runtime_config.peak_delay if peak else runtime_config.normal_delay
    jitter = random.uniform(-0.3, 0.3)
    return max(0.0, base + jitter)


def _wait_inter_file(delay: float) -> None:
    """Enforce minimum delay between consecutive file starts, thread-safe."""
    if delay <= 0:
        return
    global _last_file_start
    with _last_file_lock:
        elapsed = time.time() - _last_file_start
        if elapsed < delay:
            wait = delay - elapsed
            time.sleep(wait)
        _last_file_start = time.time()


def _resolve_compile_config(
    compile_config: CompileConfig | None,
    *,
    config_path: Path | None,
    workers: int | None,
    batch_size: int | None,
) -> CompileConfig:
    runtime_config = compile_config or CompileConfig.load(config_path)
    runtime_config = runtime_config.with_overrides(workers=workers, batch_size=batch_size)
    configure_size_gate(runtime_config)
    return runtime_config


def _compiled_size_gate_payload(target_root: Path) -> dict[str, Any]:
    return summarize_oversize(scan_compiled_oversize(target_root))


def _collect_raw_files(raw_dir: Path) -> list[Path]:
    if not raw_dir.exists():
        return []
    return sorted(path for path in raw_dir.rglob("*.md") if path.is_file())


def _safe_markdown_frontmatter(raw_path: Path) -> tuple[dict[str, Any], str]:
    try:
        return load_markdown(raw_path)
    except Exception:
        return {}, ""


def _session_log_retention_skip_reason(config: DomainConfig, raw_path: Path) -> str | None:
    if config.domain != "ai":
        return None
    if raw_path.name.startswith(AI_SESSION_LOG_RETENTION_PREFIX):
        fm, _ = _safe_markdown_frontmatter(raw_path)
        generated_by = str(fm.get("generated_by") or "").lower()
        if AI_SESSION_LOG_RETENTION_GENERATED_BY in generated_by:
            return "session-log-retention-script-generated"
        return "session-log-retention-file"
    try:
        if raw_path.stat().st_size <= AI_SESSION_LOG_RETENTION_MAX_BYTES:
            return None
    except OSError:
        return "session-log-retention-source-unreadable"

    fm, _ = _safe_markdown_frontmatter(raw_path)
    if str(fm.get("category") or "").strip() == "记忆系统":
        return "session-log-retention-large-memory"
    return "session-log-retention-large-file"


def _filter_session_log_retention_raw_files(
    raw_files: list[Path],
    config: DomainConfig,
) -> tuple[list[Path], dict[str, int]]:
    filtered_files: list[Path] = []
    skipped_reasons: dict[str, int] = {}
    for raw_path in raw_files:
        reason = _session_log_retention_skip_reason(config, raw_path)
        if reason is None:
            filtered_files.append(raw_path)
            continue
        skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
    return filtered_files, skipped_reasons


def _compiled_state_path(domain: str | None = None) -> Path:
    state_dir = WIKI_ROOT.parent / ".state"
    if domain in {"ai", "finance", "reading"}:
        return state_dir / f"compiled_state_{domain}.json"
    return state_dir / "compiled_state.json"


def _empty_compiled_state(domain: str | None = None) -> dict[str, Any]:
    state: dict[str, Any] = {"version": 1, "sources": {}}
    if domain in {"ai", "finance", "reading"}:
        state["domain"] = domain
    return state


def _coerce_compiled_state(payload: Any, domain: str | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _empty_compiled_state(domain)
    if not isinstance(payload.get("sources"), dict):
        payload["sources"] = {}
    payload.setdefault("version", 1)
    if domain in {"ai", "finance", "reading"}:
        payload["domain"] = domain
    return payload


def _load_json_state(path: Path, domain: str | None = None) -> dict[str, Any]:
    if not path.exists():
        return _empty_compiled_state(domain)
    try:
        return _coerce_compiled_state(json.loads(path.read_text(encoding="utf-8")), domain)
    except Exception:
        return _empty_compiled_state(domain)


def _raw_state_key(raw_path: Path) -> str:
    try:
        return _wiki_relative(raw_path)
    except ValueError:
        try:
            return raw_path.resolve().relative_to(WIKI_ROOT.parent.parent.parent).as_posix()
        except ValueError:
            return raw_path.resolve().as_posix()


def _content_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Per-process cache for content hashes. A single raw file can be hashed
# several times during one compile run (plan build, _source_needs_compile,
# _record_compiled_state) — each hashing re-reads the full file from disk.
# Cache key is (path, mtime, size): if neither changed, the bytes are
# guaranteed identical, so the cached digest is reused.
_hash_cache: dict[tuple[Path, float, int], str] = {}


def _content_hash_cached(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return _content_hash(path)
    key = (path, st.st_mtime, st.st_size)
    cached = _hash_cache.get(key)
    if cached is not None:
        return cached
    digest = _content_hash(path)
    _hash_cache[key] = digest
    return digest


def _record_domain(key: str, record: Any) -> str:
    if isinstance(record, dict):
        domain = str(record.get("domain") or "").strip().lower()
        if domain in {"ai", "finance", "reading"}:
            return domain
    first_part = key.split("/", 1)[0].strip().lower()
    return first_part if first_part in {"ai", "finance", "reading"} else ""


def _load_compiled_state(domain: str | None = None) -> dict[str, Any]:
    """Load compiled state, preferring per-domain shards when available.

    The legacy single-file state is retained as a migration source so existing
    incremental compile records continue to work before the first shard save.
    """
    if domain in {"ai", "finance", "reading"}:
        state_path = _compiled_state_path(domain)
        if state_path.exists():
            return _load_json_state(state_path, domain)

        legacy = _load_json_state(_compiled_state_path())
        sources = legacy.get("sources", {})
        filtered = {
            key: value
            for key, value in sources.items()
            if isinstance(key, str) and _record_domain(key, value) == domain
        }
        state = _empty_compiled_state(domain)
        state["sources"] = filtered
        return state

    return _load_json_state(_compiled_state_path())


def _save_compiled_state(state: dict[str, Any], domain: str | None = None) -> None:
    state_path = _compiled_state_path(domain)
    ensure_dir(state_path.parent)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, state_path)


def _parse_state_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_since_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed
    return parsed.astimezone().replace(tzinfo=None)


def _resolve_raw_state_path(key: str) -> Path:
    raw_path = Path(key)
    candidates = []
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.extend([WIKI_ROOT / raw_path, WORKSPACE_ROOT / raw_path])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else raw_path


def cleanup_compiled_state(
    state: dict[str, Any] | None = None,
    *,
    domain: str | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
    stale_days: int = COMPILED_STATE_STALE_DAYS,
    protect_days: int = COMPILED_STATE_PROTECT_DAYS,
    save: bool = True,
) -> dict[str, Any]:
    """Mark old unchanged compiled records as stale.

    A record is stale when its compile timestamp is older than ``stale_days``
    and the current raw file still matches the recorded content hash. Records
    newer than ``protect_days`` are never modified by cleanup.
    """
    compile_state = state if state is not None else _load_compiled_state(domain)
    sources = compile_state.setdefault("sources", {})
    if not isinstance(sources, dict):
        compile_state["sources"] = {}
        sources = compile_state["sources"]

    current_time = now or datetime.now(timezone.utc).replace(microsecond=0)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_time = current_time.astimezone(timezone.utc)
    stale_cutoff = current_time.timestamp() - max(stale_days, 0) * 86400
    protect_cutoff = current_time.timestamp() - max(protect_days, 0) * 86400
    stale_at = current_time.isoformat()

    checked = 0
    marked = 0
    skipped_recent = 0
    skipped_not_old = 0
    skipped_missing_raw = 0
    skipped_changed_raw = 0
    skipped_invalid = 0

    for key, record in list(sources.items()):
        if domain in {"ai", "finance", "reading"} and _record_domain(str(key), record) != domain:
            continue
        if not isinstance(record, dict):
            skipped_invalid += 1
            continue
        checked += 1
        compiled_at = _parse_state_datetime(record.get("compiled_at") or record.get("updated_at"))
        if compiled_at is None:
            skipped_invalid += 1
            continue
        compiled_ts = compiled_at.timestamp()
        if compiled_ts >= protect_cutoff:
            skipped_recent += 1
            continue
        if compiled_ts >= stale_cutoff:
            skipped_not_old += 1
            continue

        raw_path = _resolve_raw_state_path(str(key))
        if not raw_path.exists() or not raw_path.is_file():
            skipped_missing_raw += 1
            continue
        content_hash = str(record.get("content_hash") or "")
        if not content_hash or _content_hash_cached(raw_path) != content_hash:
            skipped_changed_raw += 1
            continue
        if record.get("stale") is True:
            continue

        marked += 1
        if not dry_run:
            record["stale"] = True
            record["stale_at"] = stale_at
            record["stale_reason"] = f"compiled_at older than {stale_days} days and raw content unchanged"

    result = {
        "checked": checked,
        "marked_stale": marked,
        "dry_run": dry_run,
        "stale_days": stale_days,
        "protect_days": protect_days,
        "skipped_recent": skipped_recent,
        "skipped_not_old": skipped_not_old,
        "skipped_missing_raw": skipped_missing_raw,
        "skipped_changed_raw": skipped_changed_raw,
        "skipped_invalid": skipped_invalid,
    }
    if not dry_run and marked:
        compile_state["last_cleanup"] = {**result, "cleaned_at": stale_at}
    if state is None and save and not dry_run and marked:
        _save_compiled_state(compile_state, domain)
    return result





def _source_needs_compile(
    raw_path: Path,
    target_root: Path,
    state: dict[str, Any] | None = None,
    *,
    domain: str | None = None,
    state_index: StateIndex | None = None,
    source_root: Path | None = None,
    category: str | None = None,
) -> bool:
    """Return True when raw content has no current compiled artifact.

    Prefer content-hash state over mtimes: if the raw hash is unchanged and the
    recorded compiled artifact still exists, skip recompilation even when file
    mtimes drift. Legacy sources without state keep the previous mtime fallback.
    """
    current_hash = _content_hash_cached(raw_path)
    state = state if state is not None else _load_compiled_state(domain)
    record = state.get("sources", {}).get(_raw_state_key(raw_path))
    if isinstance(record, dict) and record.get("content_hash") == current_hash:
        compiled_rel = str(record.get("compiled") or "").strip()
        stock_path = _stock_merged_compiled_path(raw_path, target_root)
        if stock_path is not None and compiled_rel != _wiki_relative(stock_path):
            compiled_rel = ""
        if compiled_rel and (WIKI_ROOT / compiled_rel).exists():
            return False

    src_mtime = datetime.fromtimestamp(raw_path.stat().st_mtime)
    if state_index is None:
        state_index = StateIndex(WORKSPACE_ROOT / "state", compiled_roots=[target_root])
    for target_path in _candidate_compiled_paths(
        raw_path,
        target_root,
        state_index,
        domain=domain,
        source_root=source_root,
        category=category,
    ):
        if not target_path.exists():
            continue
        tgt_mtime = datetime.fromtimestamp(target_path.stat().st_mtime)
        if src_mtime <= tgt_mtime:
            return False
    return True


def _record_compiled_state(
    state: dict[str, Any],
    *,
    raw_path: Path,
    target_path: Path,
    domain: str,
    category: str,
) -> None:
    state.setdefault("version", 1)
    sources = state.setdefault("sources", {})
    if not isinstance(sources, dict):
        sources = {}
        state["sources"] = sources
    compiled_at = now_iso()
    sources[_raw_state_key(raw_path)] = {
        "content_hash": _content_hash(raw_path),
        "compiled": _wiki_relative(target_path),
        "domain": domain,
        "category": category,
        "compiled_at": compiled_at,
        "updated_at": compiled_at,
    }


def _resolve_plan_raw_path(raw_ref: str, source_root: Path) -> Path:
    raw_path = Path(str(raw_ref).strip())
    candidates: list[Path] = []
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.extend([WIKI_ROOT / raw_path, WORKSPACE_ROOT / raw_path, source_root / raw_path])
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else raw_path


def _existing_compiled_for_plan(
    raw_path: Path,
    target_root: Path,
    state_index: StateIndex,
    *,
    domain: str | None = None,
    source_root: Path | None = None,
    category: str | None = None,
) -> str | None:
    for candidate in _candidate_compiled_paths(
        raw_path,
        target_root,
        state_index,
        domain=domain,
        source_root=source_root,
        category=category,
    ):
        if candidate.exists():
            return _wiki_relative(candidate)
    return None




def _timestamp_run_id(domain: str) -> str:
    return f"{domain}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def _workspace_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _compiled_files(items: list[dict[str, Any]]) -> list[str]:
    return [
        str(item.get("compiled") or "").strip()
        for item in items
        if str(item.get("compiled") or "").strip()
    ]


def _failed_files(items: list[dict[str, Any]]) -> list[dict[str, str]]:
    failed: list[dict[str, str]] = []
    for item in items:
        path = str(item.get("raw") or item.get("path") or item.get("compiled") or "").strip()
        failed.append({
            "path": path,
            "error": str(item.get("error") or "unknown error"),
        })
    return failed


def _attach_run_report(
    result: dict[str, Any],
    *,
    run_id: str,
    domain: str,
    started_at: str,
    started_monotonic: float,
    total_sources: int,
    compiled_items: list[dict[str, Any]],
    failed_items: list[dict[str, Any]],
    skipped_count: int,
    fallback_summary: dict[str, Any],
) -> dict[str, Any]:
    finished_at = now_iso()
    report = RunReport(
        run_id=run_id,
        domain=domain,
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=round(time.monotonic() - started_monotonic, 3),
        total_sources=total_sources,
        compiled_count=int(result.get("compiled_count") or 0),
        failed_count=int(result.get("failed_count") or 0),
        skipped_count=max(0, skipped_count),
        fallback_summary=fallback_summary,
        quality_summary=build_quality_summary(compiled_items),
        compiled_files=_compiled_files(compiled_items),
        failed_files=_failed_files(failed_items),
    )
    report_path = report.save(WORKSPACE_ROOT / "state")
    result["run_id"] = run_id
    result["total_sources"] = total_sources
    result["skipped_count"] = report.skipped_count
    result["quality_summary"] = report.quality_summary
    result["run_report"] = _workspace_relative(report_path)
    return result

def _compiled_items_have_real_changes(items: list[dict[str, Any]]) -> bool:
    """Check if any compiled item represents an actual file write (not skipped/state-only)."""
    return any(
        str(item.get("compiled") or "").strip()
        and not item.get("skipped")
        for item in items
    )


def maybe_update_hot_index_after_compile(
    *,
    domain: str,
    target_root: Path,
    canonical_compiled_dir: Path,
    dry_run: bool,
    compiled_items: list[dict[str, Any]],
    run_report: RunReport | None = None,
    compile_trigger: str = "unknown",
) -> dict[str, Any] | None:
    """Update hot.md and index.md after a compile run with real file changes.

    Only fires when:
    - Not a dry run
    - At least one real compiled file was written (not skipped)
    - Writing to the canonical compiled directory (not shadow/test)
    """
    if dry_run or not _compiled_items_have_real_changes(compiled_items):
        return None
    if target_root.resolve() != canonical_compiled_dir.resolve():
        return {"skipped": True, "reason": "non_canonical_compiled_dir"}
    from .update_hot_index import update_domain
    updated = update_domain(
        domain, dry_run=False,
        run_report=run_report,
        compile_trigger=compile_trigger,
        compiled_items=compiled_items,
    )
    return {"updated": bool(updated), "domain": domain}



def _reset_running_jobs(plan: list[CompileJob]) -> int:
    reset = 0
    for job in plan:
        if job.status == "running":
            job.status = "pending"
            job.error = "reset from running during resume"
            reset += 1
    return reset


def _compile_domain_with_plan(
    config: DomainConfig,
    *,
    source_root: Path,
    target_root: Path,
    category: str | None,
    dry_run: bool,
    limit: int | None,
    offset: int,
    since: str | None,
    peak_behavior: str,
    inter_file_delay: float,
    compile_config: CompileConfig,
    context_seed: str | Path | None,
    run_id: str | None,
    max_jobs: int,
    resume_run_id: str | None,
    plan_only: bool = False,
) -> dict[str, Any]:
    started_at = now_iso()
    started_monotonic = time.monotonic()
    fallback_stats.reset()
    if max_jobs < 0:
        raise ValueError("max_jobs must be >= 0")

    ensure_dir(target_root)
    system_context = load_context_seed_context(context_seed)
    all_raw_files = _collect_raw_files(source_root)
    total_raw_count = len(all_raw_files)
    compile_state = _load_compiled_state(config.domain)
    state_index = StateIndex(WORKSPACE_ROOT / "state", compiled_roots=[target_root], autosave=not dry_run)
    cleanup_result = None
    if not dry_run:
        cleanup_result = cleanup_compiled_state(compile_state, domain=config.domain, save=False)

    planner = CompilePlanner()
    active_run_id = resume_run_id or run_id or _timestamp_run_id(config.domain)
    if resume_run_id:
        plan = planner.load_plan(resume_run_id)
        plan_domains = {job.domain for job in plan}
        if plan_domains and plan_domains != {config.domain}:
            raise ValueError(
                f"compile plan {resume_run_id!r} belongs to {sorted(plan_domains)}, "
                f"not {config.domain!r}"
            )
        reset_running = _reset_running_jobs(plan)
        if reset_running:
            planner.save_plan(plan, active_run_id)
    else:
        raw_files = all_raw_files
        if since:
            since_dt = _parse_since_datetime(since)
            raw_files = [
                rf
                for rf in raw_files
                if datetime.fromtimestamp(rf.stat().st_mtime) > since_dt
                and _source_needs_compile(
                    rf,
                    target_root,
                    compile_state,
                    domain=config.domain,
                    state_index=state_index,
                    source_root=source_root,
                    category=category,
                )
            ]
            print(f"[since={since}] {len(raw_files)} files need recompile", flush=True)
        else:
            raw_files = [
                rf
                for rf in raw_files
                if _source_needs_compile(
                    rf,
                    target_root,
                    compile_state,
                    domain=config.domain,
                    state_index=state_index,
                    source_root=source_root,
                    category=category,
                )
            ]

        skipped_index_count = sum(1 for rf in raw_files if rf.name == "index.md")
        if skipped_index_count:
            print(f"[compile] SKIP: {skipped_index_count} index.md file(s) are not compilable", flush=True)
            raw_files = [rf for rf in raw_files if rf.name != "index.md"]

        if offset < 0:
            raise ValueError("offset must be >= 0")
        if offset:
            raw_files = raw_files[offset:]
        if limit is not None:
            if limit < 0:
                raise ValueError("limit must be >= 0")
            raw_files = raw_files[:limit]

        # Decompose long-form group-chat / self-media articles (finance only)
        # Runs after offset/limit to avoid processing the entire raw set
        if not dry_run and config.domain == "finance" and raw_files:
            raw_files, decompose_results = decompose_long_form_articles(
                raw_files, config, source_root, dry_run=dry_run,
            )
            if decompose_results:
                print(
                    f"[decompose] Decomposed {len(decompose_results)} long-form article(s), "
                    f"{len(raw_files)} files remain for compilation",
                    flush=True,
                )
                # Add newly created raw files to the compilation list
                new_files = []
                for dr in decompose_results:
                    for wp in dr.get("written_paths", []):
                        p = Path(wp)
                        if p.exists() and p not in raw_files:
                            new_files.append(p)
                if new_files:
                    raw_files = list(raw_files) + new_files
                    print(
                        f"[decompose] Added {len(new_files)} new raw files for compilation",
                        flush=True,
                    )

        pending_sources = [
            _compile_plan_source_info(
                raw_path,
                config=config,
                source_root=source_root,
                target_root=target_root,
                category=category,
                state_index=state_index,
            )
            for raw_path in raw_files
        ]
        plan = planner.create_plan(
            pending_sources,
            domain=config.domain,
            max_jobs=max_jobs,
            priority_order=list(config.categories),
        )
        planner.save_plan(plan, active_run_id)

    if any(job.max_attempts != compile_config.max_attempts for job in plan):
        plan = [replace(job, max_attempts=compile_config.max_attempts) for job in plan]
        planner.save_plan(plan, active_run_id)

    plan_path = planner.plan_path(active_run_id)
    plan_summary = planner.summary(plan)
    print(
        f"[compile-plan] run_id={active_run_id} path={plan_path} "
        f"total={plan_summary['total']} done={plan_summary['done']} "
        f"failed={plan_summary['failed']} pending={plan_summary['pending']} max_jobs={max_jobs or 'all'}",
        flush=True,
    )

    if plan_only:
        fallback_summary = fallback_stats.summary()
        result = {
            "domain": config.domain,
            "run_id": active_run_id,
            "plan_path": plan_path.as_posix(),
            "raw_count": total_raw_count,
            "compiled_count": 0,
            "failed_count": 0,
            "dry_run": dry_run,
            "items": [],
            "failed_items": [],
            "plan_summary": plan_summary,
            "attempted_jobs": 0,
            "max_jobs": max_jobs,
            "fallback_stats": fallback_summary,
            "plan_only": True,
        }
        if cleanup_result is not None:
            result["cleanup"] = cleanup_result
        return _attach_run_report(
            result,
            run_id=active_run_id,
            domain=config.domain,
            started_at=started_at,
            started_monotonic=started_monotonic,
            total_sources=total_raw_count,
            compiled_items=[],
            failed_items=[],
            skipped_count=total_raw_count,
            fallback_summary=fallback_summary,
        )

    is_peak = compile_config.is_peak_hour
    peak_behavior = peak_behavior if peak_behavior != "auto" else ("reduce" if is_peak else "normal")
    if peak_behavior == "defer":
        fallback_summary = fallback_stats.summary()
        print(f"[compile] fallback_summary={json.dumps(fallback_summary, ensure_ascii=False)}", flush=True)
        print("[compile] PEAK HOUR (defer): skipping compile during peak window", flush=True)
        result = {
            "domain": config.domain,
            "run_id": active_run_id,
            "plan_path": plan_path.as_posix(),
            "raw_count": 0,
            "compiled_count": 0,
            "failed_count": 0,
            "dry_run": dry_run,
            "items": [],
            "failed_items": [],
            "plan_summary": planner.summary(plan),
            "fallback_stats": fallback_summary,
            "peak": "deferred",
        }
        return _attach_run_report(
            result,
            run_id=active_run_id,
            domain=config.domain,
            started_at=started_at,
            started_monotonic=started_monotonic,
            total_sources=total_raw_count,
            compiled_items=[],
            failed_items=[],
            skipped_count=total_raw_count,
            fallback_summary=fallback_summary,
        )
    if peak_behavior == "reduce":
        print(
            "[compile] PEAK HOUR (reduce): sequential plan mode inter-file=%.1fs"
            % compile_config.peak_delay,
            flush=True,
        )

    state_lock = threading.Lock()
    delay = inter_file_delay if inter_file_delay > 0 else _inter_file_delay_seconds(
        is_peak and peak_behavior != "normal",
        compile_config,
    )
    # DOMAIN GUARD (2026-07-03): stock 编译仅对 finance 域生效。此前所有域都进
    # _stock_raw_groups，会把 ai/reading raw 里偶现的股票代码（如 ai raw title 里的
    # "retail-sentiment-a-share-1210.sh" 被误读为 1210.SH）当成个股，在 ai/reading 域下
    # 创建 `个股分析/` 非法目录（不在 allow-list）。非 finance 域直接置空 stock_index，
    # 既避免误编译，也阻止向 wiki_raw_stock_index_finance.json 写入跨域污染 key。
    if config.domain == "finance":
        stock_index = _stock_raw_groups(all_raw_files, target_root, autosave_index=not dry_run)
    else:
        stock_index = {}
    compiled_items: list[dict[str, Any]] = []
    failed_items: list[dict[str, Any]] = []

    # ── Build execution units ────────────────────────────────────────────
    # The legacy loop ran jobs strictly serially because the per-job timeout
    # relied on SIGALRM (main-thread only). We now group jobs into independent
    # execution units and run them concurrently. The one hard ordering rule is
    # that every raw file belonging to one stock must be compiled together by
    # a single _process_stock_raw_group call; running two units for the same
    # stock in parallel would double-compile it. So a unit is either:
    #   - a single non-stock job, or
    #   - all pending jobs sharing a stock_code (one _process_stock_raw_group).
    # Units are mutually independent (different files / different stocks),
    # hence safe to run in parallel.
    pending_jobs = [job for job in plan if job.status == "pending"]
    consumed: set[int] = set()
    units: list[dict[str, Any]] = []
    for job in pending_jobs:
        if id(job) in consumed:
            continue
        raw_path = _resolve_plan_raw_path(job.raw_path, source_root)
        if not raw_path.exists() or raw_path.name == "index.md":
            planner.mark_skipped(job, "raw file missing or not compilable")
            consumed.add(id(job))
            continue

        # DOMAIN GUARD (2026-07-03): 与上方 stock_index 构建对称——非 finance 域不查
        # stock_code，确保 ai/reading 的 raw 永不进入 stock 编译 unit。
        stock_code = _stock_group_key(raw_path, target_root) if config.domain == "finance" else ""
        stock_group = stock_index.get(stock_code or "", []) if stock_code else []
        if stock_group:
            # Aggregate every pending job whose raw_path is in this stock group.
            # group_raw_refs 是经 _wiki_relative 归一化的相对路径; j.raw_path 在 plan
            # 里存的是绝对路径(见 _compile_plan_source_info 的 str(raw_path)),两者格式
            # 不一致会导致 j.raw_path in group_raw_refs 恒 False → group_jobs 为空 →
            # 空 stock unit 被 append → 下游 unit_jobs[0] 抛 IndexError (cron 高频复发)。
            # 这里把 job.raw_path 也经同样归一化后再比较,并补绝对路径兜底。
            group_raw_refs = {_wiki_relative(p) for p in stock_group}
            group_abs_refs = {str(p) for p in stock_group}
            def _job_in_group(j: "CompileJob") -> bool:  # noqa: F821
                if j.raw_path in group_raw_refs or j.raw_path in group_abs_refs:
                    return True
                try:
                    resolved = _resolve_plan_raw_path(j.raw_path, source_root)
                except Exception:
                    return False
                return (
                    str(resolved) in group_abs_refs
                    or _wiki_relative(resolved) in group_raw_refs
                )

            group_jobs = [
                j for j in pending_jobs
                if id(j) not in consumed and _job_in_group(j)
            ]
            # 空保护:即便归一化后仍未匹配(理论上不应发生),也不要建空 stock unit,
            # 否则 _run_unit / 主循环取 unit_jobs[0] 会 IndexError。fallback 到 single。
            if not group_jobs:
                consumed.add(id(job))
                units.append({
                    "kind": "single",
                    "jobs": [job],
                    "handler_args": (None, None),
                })
            else:
                for j in group_jobs:
                    consumed.add(id(j))
                units.append({
                    "kind": "stock",
                    "jobs": group_jobs,
                    "handler_args": (group_raw_refs, stock_group),
                })
        else:
            consumed.add(id(job))
            units.append({
                "kind": "single",
                "jobs": [job],
                "handler_args": (None, None),
            })

    # Respect max_jobs: cap the number of units attempted. A stock unit still
    # counts as one attempt slot (same as the legacy loop), even though it may
    # settle several jobs at once.
    if max_jobs > 0:
        units = units[:max_jobs]

    if consumed:
        # Persist skips (missing/index files) once, before execution.
        planner.save_plan(plan, active_run_id)

    attempted_jobs = len(units)
    _max_workers = max(1, min(compile_config.workers, len(units))) if units else 1
    if len(units) > 1:
        print(
            f"[compile-plan] running {len(units)} units with {_max_workers} workers "
            f"(was strictly serial; stock groups kept as single units)",
            flush=True,
        )

    def _run_unit(unit: dict[str, Any]) -> dict[str, Any]:
        """Execute one unit under a thread-based hard timeout.

        Returns a result descriptor consumed by the main thread, which is the
        sole writer of plan status. The worker only does the LLM/file work.
        """
        job = unit["jobs"][0]
        try:
            if unit["kind"] == "stock":
                _, stock_group = unit["handler_args"]
                result = _run_with_thread_timeout(
                    compile_config.per_job_timeout_seconds,
                    _process_stock_raw_group,
                    stock_group,
                    config=config,
                    source_root=source_root,
                    target_root=target_root,
                    category=category,
                    compile_state=compile_state,
                    state_lock=state_lock,
                    dry_run=dry_run,
                    inter_file_delay=0 if dry_run else delay,
                    system_context=system_context,
                )
            else:
                raw_path = _resolve_plan_raw_path(job.raw_path, source_root)
                result = _run_with_thread_timeout(
                    compile_config.per_job_timeout_seconds,
                    _process_raw_file,
                    raw_path,
                    config=config,
                    source_root=source_root,
                    target_root=target_root,
                    category=category,
                    compile_state=compile_state,
                    state_lock=state_lock,
                    dry_run=dry_run,
                    inter_file_delay=0 if dry_run else delay,
                    system_context=system_context,
                )
            return {"ok": True, "jobs": unit["jobs"], "result": result}
        except (CompileJobTimeoutError, TimeoutError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"[compile] FAIL: {job.raw_path} error={error}", flush=True)
            return {"ok": False, "jobs": unit["jobs"], "error": error}

    with concurrent.futures.ThreadPoolExecutor(max_workers=_max_workers) as executor:
        future_to_unit = {executor.submit(_run_unit, unit): unit for unit in units}
        for future in concurrent.futures.as_completed(future_to_unit):
            unit = future_to_unit[future]
            unit_jobs = unit["jobs"]
            primary_job = unit_jobs[0]
            try:
                outcome = future.result()
            except Exception as exc:  # noqa: BLE001 - executor-level crash
                error = f"unit crashed: {type(exc).__name__}: {exc}"
                failed_items.append({"raw": primary_job.raw_path, "error": error})
                for j in unit_jobs:
                    planner.mark_failed(j, error)
                planner.save_plan(plan, active_run_id)
                continue

            if not outcome["ok"]:
                error = outcome["error"]
                failed_items.append({"raw": primary_job.raw_path, "error": error})
                for j in unit_jobs:
                    planner.mark_failed(j, error)
                planner.save_plan(plan, active_run_id)
                continue

            result = outcome["result"]
            if result is None:
                for j in unit_jobs:
                    planner.mark_skipped(j, "compile returned no result")
            elif isinstance(result, dict) and "error" in result:
                error = str(result.get("error") or "unknown error")
                failed_items.append(result)
                # A failed unit may have produced partial output; fail every
                # job in the unit (stock group) consistently.
                unit_raw_refs = {j.raw_path for j in unit_jobs}
                for plan_job in plan:
                    if plan_job.raw_path in unit_raw_refs and plan_job.status in {"pending", "running"}:
                        planner.mark_failed(plan_job, error)
            else:
                item = result
                compiled_items.append(item)
                compiled = str(item.get("compiled") or "").strip()
                raw_sources = item.get("raw_files") or [item.get("raw") or primary_job.raw_path]
                matching_raw_sources = set(str(raw_source) for raw_source in raw_sources if raw_source)
                for j in unit_jobs:
                    matching_raw_sources.add(j.raw_path)
                for plan_job in plan:
                    if plan_job.raw_path in matching_raw_sources and plan_job.status in {"pending", "running"}:
                        planner.mark_done(plan_job, compiled)
                if not dry_run and compiled:
                    for raw_source in raw_sources:
                        if raw_source:
                            state_index.update(str(raw_source), [compiled])
                    _save_compiled_state(compile_state, config.domain)

            # One save per completed unit instead of per status transition.
            planner.save_plan(plan, active_run_id)

    if not dry_run and (compiled_items or cleanup_result is not None):
        state_index.save(WORKSPACE_ROOT / "state")
        _save_compiled_state(compile_state, config.domain)
    cross_refs_result = None
    if not dry_run and compiled_items:
        changed_pages = [
            str(item.get("compiled") or "").strip()
            for item in compiled_items
            if str(item.get("compiled") or "").strip()
        ]
        cross_refs_result = update_cross_references_incremental(
            target_root,
            config.domain,
            changed_pages,
            dry_run=False,
        )

    final_summary = planner.summary(plan)
    terminal_failed_jobs = [job for job in plan if job.status == "failed"]
    fallback_summary = fallback_stats.summary()
    print(f"[compile] fallback_summary={json.dumps(fallback_summary, ensure_ascii=False)}", flush=True)

    # Generate shadow report for shadow mode data
    shadow_report_path = None
    if not dry_run:
        try:
            shadow_report_path = generate_shadow_report(
                run_id=active_run_id,
                compiled_items=compiled_items,
                failed_items=failed_items,
            )
        except Exception as exc:
            print(f"[shadow_report] ERROR: {exc}", flush=True)

    result = {
        "domain": config.domain,
        "run_id": active_run_id,
        "plan_path": plan_path.as_posix(),
        "raw_count": total_raw_count,
        "compiled_count": len(compiled_items),
        "failed_count": len(terminal_failed_jobs),
        "dry_run": dry_run,
        "items": compiled_items,
        "failed_items": failed_items,
        "plan_summary": final_summary,
        "attempted_jobs": attempted_jobs,
        "max_jobs": max_jobs,
        "fallback_stats": fallback_summary,
    }
    if shadow_report_path is not None:
        result["shadow_report"] = str(shadow_report_path)
    if cleanup_result is not None:
        result["cleanup"] = cleanup_result
    if cross_refs_result is not None:
        result["cross_refs"] = cross_refs_result
    size_gate = _compiled_size_gate_payload(target_root) if not dry_run else {"ok": True, "dry_run": True}
    result["size_gate"] = size_gate
    if not size_gate.get("ok", True):
        result["failed_count"] = int(result.get("failed_count") or 0) + int(size_gate.get("oversize_count") or 0)

    skipped_count = (
        int(final_summary.get("skipped") or 0)
        + int(final_summary.get("pending") or 0)
        + max(0, total_raw_count - int(final_summary.get("total") or 0))
    )
    result = _attach_run_report(
        result,
        run_id=active_run_id,
        domain=config.domain,
        started_at=started_at,
        started_monotonic=started_monotonic,
        total_sources=total_raw_count,
        compiled_items=compiled_items,
        failed_items=failed_items,
        skipped_count=skipped_count,
        fallback_summary=fallback_summary,
    )

    # Update hot/index *after* RunReport is saved (allows real-time summary)
    # Reconstruct RunReport from result dict for live summary
    _report = RunReport(
        run_id=active_run_id,
        domain=config.domain,
        started_at=started_at,
        finished_at=now_iso(),
        duration_seconds=round(time.monotonic() - started_monotonic, 3),
        total_sources=total_raw_count,
        compiled_count=result.get("compiled_count", 0),
        failed_count=result.get("failed_count", 0),
        skipped_count=skipped_count,
        fallback_summary=fallback_summary,
        quality_summary=result.get("quality_summary", {}),
        compiled_files=_compiled_files(compiled_items),
        failed_files=_failed_files(failed_items),
    )
    try:
        hot_result = maybe_update_hot_index_after_compile(
            domain=config.domain,
            target_root=target_root,
            canonical_compiled_dir=config.compiled_dir,
            dry_run=dry_run,
            compiled_items=compiled_items,
            run_report=_report,
            compile_trigger="batch",
        )
    except Exception as exc:
        # index/log 更新失败不应让已完成的编译成果丢失（SIGKILL/OOM 后保持 stale 待下次刷新）
        print(f"[compiler] WARN: index/log refresh failed: {exc}", file=sys.stderr)
        hot_result = None
    if hot_result:
        result["hot_index"] = hot_result

    return result


def _compile_plan_source_info(
    raw_path: Path,
    *,
    config: DomainConfig,
    source_root: Path,
    target_root: Path,
    state_index: StateIndex,
    category: str | None = None,
    domain: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    fm, body = load_markdown(raw_path)
    title = markdown_title(fm, body, raw_path.stem)
    requested_category = category
    reportish = raw_path.name.startswith(("ima-", "report-", "研报")) or "报告" in title or "梳理" in title
    if requested_category == "个股分析" and reportish:
        requested_category = None
    category = _resolve_category(config, raw_path, source_root, title, fm, body, requested_category)
    if category == "__pending__":
        category = "pending"
    if reportish and category == "个股分析":
        # 报告类内容不应误判为个股分析。"行业基本面研究" 板块已移除
        # (2026-06-24)。先尝试 concept_map 精细路由(如 AI应用→AI算力),
        # 命中则用 concept category；未命中才 pending 等待人工分类。
        _concept_fallback = _finance_concept_candidate(
            raw_path, title, f"{_finance_frontmatter_hint(fm)} {body}", config=config
        ) if config.domain == "finance" else None
        category = _concept_fallback[0] if _concept_fallback else "pending"
    if category not in {"pending"} and "个股分析" in raw_path.parts and not reportish:
        category = "个股分析"
    subcategory = None if category == "pending" else _infer_subcategory(raw_path, category, title, body)
    target_path = _compiled_target_path(target_root, config.domain, category, raw_path, subcategory)
    stock_code = _stock_group_key(raw_path, target_root)
    target_candidates = [
        {
            "category": category,
            "subcategory": subcategory,
            "target_path": str(target_path),
            "exists": target_path.exists(),
            "kind": "stock" if stock_code else "raw",
            "stock_code": stock_code,
        }
    ]
    concept_targets: list[dict[str, Any]] = []
    concept_body = f"{_finance_frontmatter_hint(fm)} {body}"
    concept = _finance_concept_candidate(raw_path, title, concept_body, config=config) if config.domain == "finance" and category != "pending" else None
    if stock_code and ("ETF" in title.upper() or "做空" in title):
        concept = None
    if concept:
        concept_category, concept_subcategory = concept
        if concept_category == "AI算力" and concept_subcategory == "服务器":
            concept_subcategory = "AI服务器"
        strong_concept_text = f"{_finance_frontmatter_hint(fm)} {title}".lower()
        if stock_code and str(concept_subcategory).lower() not in strong_concept_text and not _finance_frontmatter_hint(fm):
            concept = None
        else:
            # ALLOW-LIST 闸门 (2026-06-29): concept_category 来自 _finance_concept_candidate,
            # 理论上受 config.categories 约束, 但若 yaml 漂移导致越界, 这里直接拒绝生成
            # concept_target, 避免野路径污染 plan JSON 并被下游 stock_merge 落盘。
            try:
                _assert_category_allowed(config.domain, concept_category)
            except ValueError:
                concept = None
            if concept:
                concept_path = target_root / concept_category / f"{concept_subcategory}.md"
                concept_item = {
                "raw": str(raw_path),
                "category": concept_category,
                "subcategory": concept_subcategory,
                "target_path": str(concept_path),
                "compiled": str(concept_path),
                    "mode": "concept_link" if stock_code else "extract_concept",
                    "kind": "concept",
                }
                concept_targets.append(concept_item)
                target_candidates.append(concept_item)
    if category == "pending":
        target_candidates = []
    elif concept_targets and not stock_code:
        target_candidates = concept_targets.copy()
    pending_reason = "finance_category_unresolved" if category == "pending" else None
    result = {
        "raw": str(raw_path),
        "category": category,
        "subcategory": subcategory,
        "target_path": str(target_path),
        "target_candidates": target_candidates,
        "stock_code": stock_code,
        "kind": "stock" if stock_code else "raw",
        "concept_targets": concept_targets,
    }
    if pending_reason:
        result["pending_reason"] = pending_reason
    return result


def _enrich_compiled_body(
    generated: str,
    *,
    target_root: Path,
    target_path: Path,
    category: str,
    frontmatter: dict[str, Any],
    source_infos: list[dict[str, Any]],
    stock_code: str | None = None,
) -> str:
    return _normalizer_enrich_compiled_body(
        generated,
        target_root=target_root,
        target_path=target_path,
        category=category,
        frontmatter=frontmatter,
        source_infos=source_infos,
        stock_code=stock_code,
    )


def _parallel_models_from_env() -> list[str]:
    raw = os.environ.get("WIKI_COMPILE_PARALLEL_MODELS", "").strip()
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _parallel_timeout_from_env() -> int:
    raw = os.environ.get("WIKI_COMPILE_PARALLEL_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return 300
    try:
        return max(1, int(raw))
    except ValueError:
        return 300


def _call_with_configured_llm(
    prompt: str,
    *,
    max_tokens: int = 2400,
    temperature: float = 0.2,
    system_context: str | None = None,
    raw_path: str = "",
):
    parallel_models = _parallel_models_from_env()
    if not parallel_models:
        return call_with_fallback(
            prompt,
            max_tokens=max_tokens,
        temperature=temperature,
        system_context=system_context,
        raw_path=raw_path,
        route="basic_compile",
    )
    content, provider_model, _records = call_parallel(
        prompt,
        models=parallel_models,
        max_tokens=max_tokens,
        temperature=temperature,
        system_context=system_context,
        raw_path=raw_path,
        timeout=_parallel_timeout_from_env(),
        route="basic_compile",
    )
    return content, provider_model


def _process_raw_file(
    raw_path,
    config,
    source_root,
    target_root,
    category,
    compile_state,
    state_lock,
    dry_run,
    inter_file_delay: float = 0,
    system_context: str = "",
):
    _batch_module.call_with_fallback = _call_with_configured_llm
    return _batch_process_raw_file(
        raw_path,
        config,
        source_root,
        target_root,
        category,
        compile_state,
        state_lock,
        dry_run,
        inter_file_delay,
        system_context,
        record_compiled_state=_record_compiled_state,
        wait_inter_file=_wait_inter_file,
    )


def _process_raw_batch(
    raw_paths: list[Path],
    config,
    source_root,
    target_root,
    category,
    compile_state,
    state_lock,
    dry_run,
    inter_file_delay,
    system_context,
) -> list[dict[str, Any] | None]:
    _batch_module.call_with_fallback = _call_with_configured_llm
    return _batch_process_raw_batch(
        raw_paths,
        config,
        source_root,
        target_root,
        category,
        compile_state,
        state_lock,
        dry_run,
        inter_file_delay,
        system_context,
        record_compiled_state=_record_compiled_state,
        wait_inter_file=_wait_inter_file,
        process_raw_file=_process_raw_file,
    )


def _process_stock_raw_group(
    raw_paths: list[Path],
    config,
    source_root,
    target_root,
    category,
    compile_state,
    state_lock,
    dry_run,
    inter_file_delay: float = 0,
    system_context: str = "",
):
    _stock_merge_module.call_with_fallback = _call_with_configured_llm
    return _stock_process_stock_raw_group(
        raw_paths,
        config,
        source_root,
        target_root,
        category,
        compile_state,
        state_lock,
        dry_run,
        inter_file_delay,
        system_context,
        content_hash=_content_hash,
        record_compiled_state=_record_compiled_state,
        process_raw_file=_process_raw_file,
        wait_inter_file=_wait_inter_file,
    )


def compile_domain(
    config: DomainConfig,
    *,
    raw_dir: Path | None = None,
    compiled_dir: Path | None = None,
    category: str | None = None,
    dry_run: bool = False,
    limit: int | None = None,
    offset: int = 0,
    since: str | None = None,
    peak_behavior: str = "auto",
    inter_file_delay: float = 0,
    compile_config_path: str | Path | None = None,
    compile_config: CompileConfig | None = None,
    workers: int | None = None,
    batch_size: int | None = None,
    context_seed: str | Path | None = None,
    run_id: str | None = None,
    max_jobs: int = 0,
    resume_run_id: str | None = None,
    plan_only: bool = False,
) -> dict[str, Any]:
    started_at = now_iso()
    started_monotonic = time.monotonic()
    fallback_stats.reset()
    source_root = raw_dir or config.raw_dir
    target_root = compiled_dir or config.compiled_dir
    active_run_id = run_id or _timestamp_run_id(config.domain)
    runtime_config = _resolve_compile_config(
        compile_config,
        config_path=Path(compile_config_path) if compile_config_path else None,
        workers=workers,
        batch_size=batch_size,
    )
    if run_id or resume_run_id or max_jobs or plan_only:
        return _compile_domain_with_plan(
            config,
            source_root=source_root,
            target_root=target_root,
            category=category,
            dry_run=dry_run,
            limit=limit,
            offset=offset,
            since=since,
            peak_behavior=peak_behavior,
            inter_file_delay=inter_file_delay,
            compile_config=runtime_config,
            context_seed=context_seed,
            run_id=active_run_id,
            max_jobs=max_jobs,
            resume_run_id=resume_run_id,
            plan_only=plan_only,
        )

    ensure_dir(target_root)
    system_context = load_context_seed_context(context_seed)
    all_raw_files = _collect_raw_files(source_root)
    all_raw_files, skipped_by_policy = _filter_session_log_retention_raw_files(all_raw_files, config)
    if skipped_by_policy:
        reason_items = ", ".join(f"{reason}={count}" for reason, count in sorted(skipped_by_policy.items()))
        print(f"[compile] SKIP policy: ai session-log-retention raw files excluded ({reason_items})", flush=True)
    raw_files = all_raw_files
    total_raw_count = len(raw_files)
    compile_state = _load_compiled_state(config.domain)
    state_index = StateIndex(WORKSPACE_ROOT / "state", compiled_roots=[target_root], autosave=not dry_run)
    cleanup_result = None
    if not dry_run:
        cleanup_result = cleanup_compiled_state(compile_state, domain=config.domain, save=False)
    if since:
        since_dt = _parse_since_datetime(since)
        raw_files = [
            rf
            for rf in raw_files
            if datetime.fromtimestamp(rf.stat().st_mtime) > since_dt
            and _source_needs_compile(
                rf,
                target_root,
                compile_state,
                domain=config.domain,
                state_index=state_index,
                source_root=source_root,
                category=category,
            )
        ]
        print(f"[since={since}] {len(raw_files)} files need recompile", flush=True)
    else:
        raw_files = [
            rf
            for rf in raw_files
            if _source_needs_compile(
                rf,
                target_root,
                compile_state,
                domain=config.domain,
                state_index=state_index,
                source_root=source_root,
                category=category,
            )
        ]
    skipped_index_count = sum(1 for rf in raw_files if rf.name == "index.md")
    if skipped_index_count:
        print(f"[compile] SKIP: {skipped_index_count} index.md file(s) are not compilable", flush=True)
        raw_files = [rf for rf in raw_files if rf.name != "index.md"]
    pending_count = len(raw_files)

    if offset < 0:
        raise ValueError("offset must be >= 0")
    if offset:
        raw_files = raw_files[offset:]
    if limit is not None:
        if limit < 0:
            raise ValueError("limit must be >= 0")
        raw_files = raw_files[:limit]

    # Decompose long-form group-chat / self-media articles (finance only)
    # Runs after offset/limit to avoid processing the entire raw set
    if not dry_run and config.domain == "finance" and raw_files:
        raw_files, decompose_results = decompose_long_form_articles(
            raw_files, config, source_root, dry_run=dry_run,
        )
        if decompose_results:
            print(
                f"[decompose] Decomposed {len(decompose_results)} long-form article(s), "
                f"{len(raw_files)} files remain for compilation",
                flush=True,
            )
            # Add newly created raw files to the compilation list
            new_files = []
            for dr in decompose_results:
                for wp in dr.get("written_paths", []):
                    p = Path(wp)
                    if p.exists() and p not in raw_files:
                        new_files.append(p)
            if new_files:
                raw_files = list(raw_files) + new_files
                print(
                    f"[decompose] Added {len(new_files)} new raw files for compilation",
                    flush=True,
                )
            pending_count = len(raw_files)

    stock_groups, non_stock_files = _group_compile_inputs(
        raw_files,
        all_raw_files,
        config,
        target_root,
        autosave_index=not dry_run,
    )
    selected_job_count = len(stock_groups) + len(non_stock_files)

    print(
        f"[compile] offset={offset} limit={limit if limit is not None else 'all'} "
        f"total={total_raw_count} pending={pending_count} selected={len(raw_files)} jobs={selected_job_count} "
        f"source={source_root} target={target_root}",
        flush=True,
    )

    compiled_items: list[dict[str, Any]] = []
    failed_items: list[dict[str, Any]] = []
    is_peak = runtime_config.is_peak_hour
    peak_behavior = peak_behavior if peak_behavior != "auto" else ("reduce" if is_peak else "normal")
    if peak_behavior == "defer":
        fallback_summary = fallback_stats.summary()
        print(f"[compile] fallback_summary={json.dumps(fallback_summary, ensure_ascii=False)}", flush=True)
        print("[compile] PEAK HOUR (defer): skipping compile during peak window", flush=True)
        result = {"domain": config.domain, "raw_count": 0, "compiled_count": 0,
                  "failed_count": 0, "dry_run": dry_run, "items": [], "failed_items": [],
                  "fallback_stats": fallback_summary, "peak": "deferred"}
        return _attach_run_report(
            result,
            run_id=active_run_id,
            domain=config.domain,
            started_at=started_at,
            started_monotonic=started_monotonic,
            total_sources=total_raw_count,
            compiled_items=[],
            failed_items=[],
            skipped_count=total_raw_count,
            fallback_summary=fallback_summary,
        )
    if peak_behavior == "reduce" or peak_behavior == "normal":
        _concurrent_workers = runtime_config.peak_workers if peak_behavior == "reduce" else runtime_config.workers
        if peak_behavior == "reduce":
            print(
                "[compile] PEAK HOUR (reduce): concurrency=%d inter-file=%.1fs"
                % (_concurrent_workers, runtime_config.peak_delay),
                flush=True,
            )
    state_lock = threading.Lock()

    batch_size_value = runtime_config.batch_size

    def _chunk_files(files: list[Path], size: int) -> list[list[Path]]:
        return [files[i:i + size] for i in range(0, len(files), size)]

    if len(raw_files) < 5:
        # Still allow concurrent LLM calls for route+quality gate even with few files.
        # Use min(3, file_count) workers to avoid serializing LLM calls.
        _concurrent_workers = min(3, max(1, len(raw_files)))
        batch_size_value = 1  # Don't batch when there are very few files
        print(
            f"[compile] small batch: {len(raw_files)} files, concurrency={_concurrent_workers}",
            flush=True,
        )

    delay = inter_file_delay if inter_file_delay > 0 else _inter_file_delay_seconds(
        is_peak and peak_behavior != "normal",
        runtime_config,
    )
    raw_batches = _chunk_files(non_stock_files, batch_size_value)

    with concurrent.futures.ThreadPoolExecutor(max_workers=_concurrent_workers) as executor:
        futures = []
        stock_proc = partial(
            _process_stock_raw_group,
            config=config, source_root=source_root,
            target_root=target_root, category=category,
            compile_state=compile_state, state_lock=state_lock,
            dry_run=dry_run,
            inter_file_delay=delay,
            system_context=system_context,
        )
        futures.extend(executor.submit(stock_proc, group) for group in stock_groups)

        if batch_size_value > 1:
            proc = partial(
                _process_raw_batch,
                config=config, source_root=source_root,
                target_root=target_root, category=category,
                compile_state=compile_state, state_lock=state_lock,
                dry_run=dry_run,
                inter_file_delay=delay,
                system_context=system_context,
            )
            futures.extend(executor.submit(proc, batch) for batch in raw_batches)
        else:
            # Single-file mode for very small batches
            proc = partial(
                _process_raw_file,
                config=config, source_root=source_root,
                target_root=target_root, category=category,
                compile_state=compile_state, state_lock=state_lock,
                dry_run=dry_run,
                inter_file_delay=delay,
                system_context=system_context,
            )
            futures.extend(executor.submit(proc, batch[0]) for batch in raw_batches)

        for future in concurrent.futures.as_completed(futures):
            results = future.result()
            if not isinstance(results, list):
                results = [results]
            for result in results:
                if result is None:
                    continue
                if "error" in result:
                    failed_items.append(result)
                else:
                    compiled_items.append(result)
    if not dry_run and compiled_items:
        for item in compiled_items:
            compiled = str(item.get("compiled") or "").strip()
            if not compiled:
                continue
            raw_sources = item.get("raw_files") or [item.get("raw")]
            for raw_source in raw_sources:
                if raw_source:
                    state_index.update(str(raw_source), [compiled])
        state_index.save(WORKSPACE_ROOT / "state")
    if not dry_run and (compiled_items or cleanup_result is not None):
        _save_compiled_state(compile_state, config.domain)
    cross_refs_result = None
    if not dry_run and compiled_items:
        changed_pages = [
            str(item.get("compiled") or "").strip()
            for item in compiled_items
            if str(item.get("compiled") or "").strip()
        ]
        cross_refs_result = update_cross_references_incremental(
            target_root,
            config.domain,
            changed_pages,
            dry_run=False,
        )
    fallback_summary = fallback_stats.summary()
    print(f"[compile] fallback_summary={json.dumps(fallback_summary, ensure_ascii=False)}", flush=True)

    # Generate shadow report for shadow mode data
    shadow_report_path = None
    if not dry_run:
        try:
            shadow_report_path = generate_shadow_report(
                run_id=active_run_id,
                compiled_items=compiled_items,
                failed_items=failed_items,
            )
        except Exception as exc:
            print(f"[shadow_report] ERROR: {exc}", flush=True)

    result = {
        "domain": config.domain,
        "run_id": active_run_id,
        "raw_count": len(raw_files),
        "compiled_count": len(compiled_items),
        "failed_count": len(failed_items),
        "dry_run": dry_run,
        "items": compiled_items,
        "failed_items": failed_items,
        "fallback_stats": fallback_summary,
    }
    if shadow_report_path is not None:
        result["shadow_report"] = str(shadow_report_path)

    if cleanup_result is not None:
        result["cleanup"] = cleanup_result
    if cross_refs_result is not None:
        result["cross_refs"] = cross_refs_result
    size_gate = _compiled_size_gate_payload(target_root) if not dry_run else {"ok": True, "dry_run": True}
    result["size_gate"] = size_gate
    if not size_gate.get("ok", True):
        result["failed_count"] = int(result.get("failed_count") or 0) + int(size_gate.get("oversize_count") or 0)
    skipped_count = total_raw_count - len(compiled_items) - len(failed_items)
    result = _attach_run_report(
        result,
        run_id=active_run_id,
        domain=config.domain,
        started_at=started_at,
        started_monotonic=started_monotonic,
        total_sources=total_raw_count,
        compiled_items=compiled_items,
        failed_items=failed_items,
        skipped_count=skipped_count,
        fallback_summary=fallback_summary,
    )

    # Update hot/index *after* RunReport is saved (allows real-time summary)
    _report = RunReport(
        run_id=active_run_id,
        domain=config.domain,
        started_at=started_at,
        finished_at=now_iso(),
        duration_seconds=round(time.monotonic() - started_monotonic, 3),
        total_sources=total_raw_count,
        compiled_count=result.get("compiled_count", 0),
        failed_count=result.get("failed_count", 0),
        skipped_count=skipped_count,
        fallback_summary=fallback_summary,
        quality_summary=result.get("quality_summary", {}),
        compiled_files=_compiled_files(compiled_items),
        failed_files=_failed_files(failed_items),
    )
    try:
        hot_result = maybe_update_hot_index_after_compile(
            domain=config.domain,
            target_root=target_root,
            canonical_compiled_dir=config.compiled_dir,
            dry_run=dry_run,
            compiled_items=compiled_items,
            run_report=_report,
            compile_trigger="batch",
        )
    except Exception as exc:
        # index/log 更新失败不应让已完成的编译成果丢失（SIGKILL/OOM 后保持 stale 待下次刷新）
        print(f"[compiler] WARN: index/log refresh failed: {exc}", file=sys.stderr)
        hot_result = None
    if hot_result:
        result["hot_index"] = hot_result

    return result
