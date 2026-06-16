from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from .compiler import (
    STOCK_FILENAME_RE,
    _compiled_state_path,
    _load_compiled_state,
    _record_domain,
    _resolve_raw_state_path,
    _save_compiled_state,
)
from .core import WIKI_ROOT, WORKSPACE_ROOT

VALID_DOMAINS = ("ai", "finance", "reading")


@dataclass
class OrphanRecord:
    domain: str
    raw_key: str
    raw_path: str
    raw_exists: bool
    raw_safe: bool
    compiled: str
    compiled_path: str
    category: str
    source_memory_ids: list[str]


def _domains_for_cleanup(domain: str) -> list[str]:
    return list(VALID_DOMAINS) if domain == "all" else [domain]


def _resolve_compiled_path(compiled_ref: str, domain: str) -> Path:
    ref = Path(str(compiled_ref or "").strip())
    if ref.is_absolute():
        return ref

    candidates: list[Path] = []
    if ref.parts and ref.parts[0] in VALID_DOMAINS:
        candidates.append(WIKI_ROOT / ref)
    if ref.parts and ref.parts[0] == "skills":
        candidates.append(WORKSPACE_ROOT / ref)
    candidates.extend(
        [
            WIKI_ROOT / domain / "compiled" / ref,
            WIKI_ROOT / ref,
            WORKSPACE_ROOT / ref,
        ]
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else ref


def _is_safe_raw_path(raw_path: Path, domain: str) -> bool:
    try:
        raw_path.resolve().relative_to((WIKI_ROOT / domain / "raw").resolve())
    except ValueError:
        return False
    return True


def _stock_code_from_stem(stem: str) -> str:
    match = STOCK_FILENAME_RE.match(stem)
    if not match:
        return ""
    if match.group("code") and match.group("exchange"):
        return f"{match.group('code')}.{match.group('exchange').upper()}"
    return f"{match.group('code2')}.{match.group('prefix').upper()}"


def _candidate_source_memory_ids(domain: str, record: dict[str, Any], compiled_ref: str) -> list[str]:
    compiled_stem = Path(str(compiled_ref or "")).stem
    raw_stem = Path(str(record.get("raw") or "")).stem
    stem = compiled_stem or raw_stem
    candidates: list[str] = []

    explicit = str(record.get("source_memory_id") or "").strip()
    if explicit:
        candidates.append(explicit)

    if domain == "finance" and stem:
        stock_code = _stock_code_from_stem(stem)
        if stock_code:
            candidates.append(f"wiki-finance-stock-{stock_code}")

    if stem:
        candidates.append(f"wiki-{domain}-{stem}")

    seen: set[str] = set()
    unique: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def _iter_orphans(domain: str, state: dict[str, Any]) -> list[OrphanRecord]:
    sources = state.get("sources")
    if not isinstance(sources, dict):
        return []

    records: list[OrphanRecord] = []
    for raw_key, record in sorted(sources.items()):
        if not isinstance(record, dict):
            continue
        if _record_domain(str(raw_key), record) != domain:
            continue

        compiled_ref = str(record.get("compiled") or "").strip()
        if not compiled_ref:
            continue
        compiled_path = _resolve_compiled_path(compiled_ref, domain)
        if compiled_path.exists():
            continue

        raw_path = _resolve_raw_state_path(str(raw_key))
        raw_exists = raw_path.exists() and raw_path.is_file()
        records.append(
            OrphanRecord(
                domain=domain,
                raw_key=str(raw_key),
                raw_path=raw_path.as_posix(),
                raw_exists=raw_exists,
                raw_safe=_is_safe_raw_path(raw_path, domain),
                compiled=compiled_ref,
                compiled_path=compiled_path.as_posix(),
                category=str(record.get("category") or ""),
                source_memory_ids=_candidate_source_memory_ids(domain, record, compiled_ref),
            )
        )
    return records


def _unique_source_memory_ids(records: Iterable[OrphanRecord]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for record in records:
        for source_memory_id in record.source_memory_ids:
            if source_memory_id not in seen:
                seen.add(source_memory_id)
                ordered.append(source_memory_id)
    return ordered


def cleanup_orphans(
    *,
    domain: str = "all",
    dry_run: bool = True,
    user_id: str = "shared",
) -> dict[str, Any]:
    """Remove raw/state/index entries whose compiled wiki page was deleted."""
    domains = _domains_for_cleanup(domain)
    states = {item: _load_compiled_state(item) for item in domains}
    records_by_domain = {item: _iter_orphans(item, states[item]) for item in domains}
    all_records = [record for records in records_by_domain.values() for record in records]
    source_memory_ids = _unique_source_memory_ids(all_records)

    gbrain_result: dict[str, Any]
    if dry_run:
        gbrain_result = {
            "ok": True,
            "dry_run": True,
            "planned_source_memory_ids": source_memory_ids,
            "planned_count": len(source_memory_ids),
            "deleted_count": 0,
        }
    else:
        from skills.rainevo.scripts.index_memory import delete_wiki_index_entries

        gbrain_result = delete_wiki_index_entries(
            source_memory_ids,
            user_id=user_id,
            dry_run=False,
        )
        if not gbrain_result.get("ok", False):
            return _result_payload(
                dry_run=dry_run,
                domains=domains,
                records_by_domain=records_by_domain,
                gbrain_result=gbrain_result,
                deleted_raw=0,
                cleaned_state=0,
                aborted=True,
            )

    deleted_raw = 0
    cleaned_state = 0
    if not dry_run:
        for item in domains:
            state = states[item]
            sources = state.get("sources")
            if not isinstance(sources, dict):
                continue
            for record in records_by_domain[item]:
                if record.raw_exists and record.raw_safe:
                    Path(record.raw_path).unlink(missing_ok=True)
                    deleted_raw += 1
                if record.raw_key in sources:
                    sources.pop(record.raw_key, None)
                    cleaned_state += 1
            if records_by_domain[item]:
                _save_compiled_state(state, item)

    return _result_payload(
        dry_run=dry_run,
        domains=domains,
        records_by_domain=records_by_domain,
        gbrain_result=gbrain_result,
        deleted_raw=deleted_raw,
        cleaned_state=cleaned_state,
        aborted=False,
    )


def _result_payload(
    *,
    dry_run: bool,
    domains: list[str],
    records_by_domain: dict[str, list[OrphanRecord]],
    gbrain_result: dict[str, Any],
    deleted_raw: int,
    cleaned_state: int,
    aborted: bool,
) -> dict[str, Any]:
    all_records = [record for records in records_by_domain.values() for record in records]
    raw_to_delete = sum(1 for record in all_records if record.raw_exists and record.raw_safe)
    skipped_unsafe_raw = sum(1 for record in all_records if record.raw_exists and not record.raw_safe)
    planned_gbrain = len(_unique_source_memory_ids(all_records))
    cleaned_gbrain = int(gbrain_result.get("deleted_count") or 0)
    if dry_run:
        cleaned_gbrain = planned_gbrain
    return {
        "ok": bool(gbrain_result.get("ok", True)) and not aborted,
        "dry_run": dry_run,
        "aborted": aborted,
        "domains": domains,
        "state_files": {item: _compiled_state_path(item).as_posix() for item in domains},
        "stats": {
            "total": len(all_records),
            "raw_to_delete": raw_to_delete,
            "state_to_clean": len(all_records),
            "gbrain_to_clean": planned_gbrain,
            "deleted_raw": 0 if dry_run else deleted_raw,
            "cleaned_state": 0 if dry_run else cleaned_state,
            "cleaned_gbrain": cleaned_gbrain,
            "skipped_unsafe_raw": skipped_unsafe_raw,
        },
        "records": [asdict(record) for record in all_records],
        "gbrain": gbrain_result,
    }
