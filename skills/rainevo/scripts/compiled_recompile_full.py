#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
from datetime import date
from pathlib import Path
from difflib import unified_diff
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from skills.rainevo.wiki_manager._shared import load_markdown, dump_markdown, today_str

BASE_DIR = Path("/Users/loyuruan/.hermes")
ROOT = BASE_DIR / "skills" / "rainevo" / "memory" / "macwiki" / "finance"
ARTIFACT_DIR = BASE_DIR / "reports" / "agent_artifacts" / "2026-05-25"
MANIFEST_PATH = ARTIFACT_DIR / "compiled-recompile-manifest.jsonl"
SUMMARY_PATH = ARTIFACT_DIR / "compiled-recompile-summary.md"
QUARANTINE_DIR = ROOT / ".qurantine" / "2026-05-25"
STOCK_CODE_RE = re.compile(r"(?:(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|(?:(?P<exch_lower>sz|sh|bj|hk)(?P<code2>\d{5,6})))", re.IGNORECASE)
STOCK_MERGE_CATEGORY = "个股分析"


class MergePlan:
    def __init__(self, source: Path, kind: str) -> None:
        self.source = source
        self.kind = kind
        self.target: Path | None = None
        self.action: str = "manual_review"
        self.confidence: str = "low"
        self.reason: str = ""
        self.preview: str = ""
        self.status: str = "pending"  # success/manual_review/failure/skipped
        self.error: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "source_path": self.source.as_posix(),
            "kind": self.kind,
            "action": self.action,
            "target_path": self.target.as_posix() if self.target else "",
            "confidence": self.confidence,
            "reason": self.reason,
            "source_hash": _source_hash(self.source),
        }


def _load_existing_manifest(path: Path) -> tuple[set[str], set[str]]:
    if not path.exists():
        return set(), set()
    seen_hashes: set[str] = set()
    seen_sources: set[str] = set()
    with path.open("r", encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except Exception:
                continue
            h = str(item.get("source_hash") or "").strip()
            sp = str(item.get("source_path") or "").strip()
            if h:
                seen_hashes.add(h)
            if sp:
                seen_sources.add(sp)
    return seen_hashes, seen_sources


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _normalize_code(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    m = STOCK_CODE_RE.search(text)
    if not m:
        return None
    code = m.group("code") or m.group("code2")
    exchange = m.group("exchange") or m.group("exch_lower")
    if not code or not exchange:
        return None
    return f"{code}.{exchange.upper()}"


def _coerce_codes(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        values = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, Iterable):
        values = [str(item).strip() for item in value if str(item).strip()]
    else:
        values = [str(value).strip()]
    codes: list[str] = []
    seen: set[str] = set()
    for item in values:
        c = _normalize_code(item)
        if not c:
            continue
        if c not in seen:
            seen.add(c)
            codes.append(c)
    return codes


def _extract_codes_from_text(text: str) -> list[str]:
    if not text:
        return []
    seen: set[str] = set()
    codes: list[str] = []
    for m in STOCK_CODE_RE.finditer(text):
        code = m.group("code") or m.group("code2")
        exchange = m.group("exchange") or m.group("exch_lower")
        if not code or not exchange:
            continue
        key = f"{code}.{exchange.upper()}"
        if key not in seen:
            seen.add(key)
            codes.append(key)
    return codes


def _source_hash(path: Path) -> str:
    fm, _ = load_markdown(path)
    explicit = fm.get("sourceHash") or fm.get("contentHash") or fm.get("hash")
    if isinstance(explicit, str) and explicit:
        return explicit
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"sha256:{digest}"


def _build_stock_page_index(root: Path) -> dict[str, list[Path]]:
    idx: dict[str, list[Path]] = {}
    if not root.exists():
        return idx
    stock_root = root / STOCK_MERGE_CATEGORY
    if not stock_root.exists():
        return idx
    for path in stock_root.rglob("*.md"):
        if not path.is_file() or path.name == "index.md":
            continue
        m = STOCK_CODE_RE.match(path.name)
        if not m:
            continue
        code = _normalize_code(path.name)
        if code is None:
            continue
        idx.setdefault(code, []).append(path)
        # also keep uppercase normalized variants and BJ/SH case-insensitive
        idx.setdefault(code.upper(), []).append(path)
    return idx


def _build_sector_index(root: Path) -> dict[str, list[Path]]:
    idx: dict[str, list[Path]] = {}
    for path in root.rglob("sectors*.md"):
        if not path.is_file():
            continue
        rel = path.parent.relative_to(root)
        key = str(rel)
        idx.setdefault(key, []).append(path)
        if rel.parent != rel:
            idx.setdefault(str(rel.parent), []).append(path)
    return idx


def _raw_ref_path(source: Path) -> str:
    rel = source.relative_to(ROOT).as_posix()
    return f"finance/raw/行业基本面研究/{rel}"


def _extract_headmatter_and_text(path: Path) -> tuple[dict[str, Any], str]:
    fm, body = load_markdown(path)
    return fm, body

def _safe_split_section(body: str) -> tuple[str, str]:
    marker = "\n## Manual Notes"
    idx = body.find(marker)
    if idx < 0:
        return body, ""
    return body[:idx], body[idx:]


def _find_section(body: str, heading: str) -> tuple[int, int] | None:
    lines = body.splitlines()
    target = heading.strip()
    start = None
    for i, line in enumerate(lines):
        if line.strip() == target:
            start = i
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("#"):
            end = j
            break
    return start, end

def _append_under_section(body: str, heading: str, payload: str, at_file_end_if_missing: bool = True) -> tuple[str, bool]:
    if not payload.endswith("\n"):
        payload = payload + "\n"
    lines = body.split("\n")
    span = _find_section(body, heading)
    created = False
    if span is None:
        created = True
        marker = "## Manual Notes"
        idx = body.find(f"\n{marker}")
        inserted = heading + "\n" + payload
        if at_file_end_if_missing or idx < 0:
            new_body = body.rstrip("\n") + "\n\n" + inserted
        else:
            new_body = body[:idx] + "\n" + inserted + body[idx:]
        return new_body.rstrip("\n") + "\n", created

    s, e = span
    lines = body.splitlines()
    if lines[s : s + 1] == []:
        return body, False
    insert_at = e
    # keep one blank line between sections
    prefix = lines[:insert_at]
    suffix = lines[insert_at:]
    # avoid duplicate insert when payload already present in section
    section_lines = lines[s : e]
    for existing in section_lines:
        if payload.strip() == existing.strip():
            return body, False
    if prefix and prefix[-1] != "":
        payload_block = ["", payload.rstrip("\n")]
    else:
        payload_block = [payload.rstrip("\n")]
    merged = "\n".join(prefix + payload_block + suffix)
    if not merged.endswith("\n"):
        merged += "\n"
    return merged, created


def _extract_reasonable_date(fm: dict[str, Any], fallback_title: str) -> str:
    for key in ("pubDate", "publishAt", "created", "created_at", "updated"):
        val = fm.get(key)
        if not val:
            continue
        m = re.search(r"(\d{4}-\d{2}-\d{2})", str(val))
        if m:
            return m.group(1)
    today = today_str()
    return today


def _build_thesis_fragments(body: str, title: str, source_basename: str) -> list[str]:
    fragments: list[str] = []
    # prefer 已有关键信息段落
    if "## 关键信息" in body:
        part = body.split("## 关键信息", 1)[1]
        for line in part.splitlines():
            if line.startswith("##"):
                break
            if re.match(r"^\s*[-*]\s+", line):
                line = re.sub(r"^\s*[-*]\s+", "- ", line)
                fragments.append(line)
            if len(fragments) >= 4:
                break
    if not fragments:
        clean = re.sub(r"\s+", " ", body[:260]).strip()
        if clean:
            fragments.append(f"- {title}（{source_basename}）: {clean[:180]}")
    if not fragments:
        fragments.append(f"- {title}（{source_basename}）")
    return fragments


def _append_stock_merge(
    source: Path,
    target_body: str,
    source_fm: dict[str, Any],
    source_body: str,
    kind: str,
) -> tuple[str, list[str]]:
    title = str(source_fm.get("title") or source.stem)
    date = _extract_reasonable_date(source_fm, title)
    # timeline row
    line = f"- {date} — [新闻] {title}（{kind}）"
    updated_body, _ = _append_under_section(target_body, "## 时间线", line, at_file_end_if_missing=True)

    if "## 当前有效结论" not in updated_body and "### 看多逻辑" not in updated_body:
        updated_body, _ = _append_under_section(updated_body, "## 当前有效结论", "### 看多逻辑\n", True)

    if "### 看多逻辑" not in updated_body:
        updated_body, _ = _append_under_section(updated_body, "## 当前有效结论", "### 看多逻辑\n", True)

    source_basename = source.name
    bullets = _build_thesis_fragments(source_body, title, source_basename)
    for b in bullets:
        updated_body, _ = _append_under_section(updated_body, "### 看多逻辑", f"{b}", True)

    updated_body = updated_body.rstrip("\n") + "\n"
    return updated_body, bullets


def _append_sector_merge(
    source: Path,
    target_body: str,
    source_fm: dict[str, Any],
    kind: str,
) -> tuple[str, list[str]]:
    title = str(source_fm.get("title") or source.stem)
    date = _extract_reasonable_date(source_fm, title)
    row = f"- {date} — {title}（{kind}）"
    updated_body, created = _append_under_section(target_body, "## 证据小节", "", True)
    updated_body = updated_body.rstrip("\n")
    if created:
        updated_body += "\n"
    # place bullet line as first level under evidence section
    section = "## 证据小节"
    updated_body, _ = _append_under_section(updated_body, section, row, True)
    if "## 来源锚点" not in updated_body:
        updated_body, _ = _append_under_section(updated_body, "## 来源锚点", f"- {row}", True)
    updated_body = updated_body.rstrip("\n") + "\n"
    return updated_body, [row]


def _choose_target_stock(stock_code: str, stock_idx: dict[str, list[Path]]) -> Path | None:
    candidates = stock_idx.get(stock_code.upper()) or stock_idx.get(stock_code) or []
    if not candidates:
        return None
    # stable: prefer same exchange and deterministic ordering
    candidates = sorted(candidates, key=lambda p: p.as_posix())
    return candidates[0]


def _choose_target_sector(source: Path, sector_idx: dict[str, list[Path]]) -> Path | None:
    rel_parts = source.relative_to(ROOT).parts
    # try same parent
    if len(rel_parts) >= 2:
        direct_parent = str(Path(*rel_parts[:-1]))
        if direct_parent in sector_idx:
            cand = sorted(sector_idx[direct_parent], key=lambda p: p.name)
            if cand:
                return cand[0]
        # one-level parent fallback
        if len(rel_parts) >= 3:
            one_level = str(Path(*rel_parts[:-2]))
            if one_level in sector_idx:
                cand = sorted(sector_idx[one_level], key=lambda p: p.name)
                if cand:
                    return cand[0]
    # fallback nearest path under stock/category with sectors
    for i in range(len(rel_parts) - 1, 0, -1):
        key = str(Path(*rel_parts[:i]))
        if key in sector_idx and sector_idx[key]:
            return sorted(sector_idx[key], key=lambda p: p.name)[0]
    return None


def _classify(source: Path, fm: dict[str, Any], body: str, stock_idx: dict[str, list[Path]], sector_idx: dict[str, list[Path]]) -> MergePlan:
    kind = "ima" if source.name.startswith("ima-") else "news_data"
    plan = MergePlan(source, kind)
    codes = set(_coerce_codes(fm.get("stockCodes")))
    codes.update(_coerce_codes(fm.get("related_stocks")))
    codes.update(_coerce_codes(fm.get("stock_code")))
    codes.update(_extract_codes_from_text(str(fm.get("title") or "")))
    codes.update(_extract_codes_from_text(body[:2000]))

    if len(codes) == 1:
        stock_code = next(iter(codes))
        target_stock = _choose_target_stock(stock_code, stock_idx)
        if target_stock is not None:
            plan.target = target_stock
            plan.action = "merge_stock"
            plan.confidence = "high"
            plan.reason = f"single stock code {stock_code} matched"
            return plan

    if "archive" in source.parts:
        plan.action = "manual_review"
        plan.confidence = "low"
        plan.reason = "archive source needs manual review"
        return plan

    target_sector = _choose_target_sector(source, sector_idx)
    if target_sector is not None:
        if len(codes) == 1:
            plan.action = "merge_sector"
            plan.confidence = "medium"
            plan.reason = f"single stock code {next(iter(codes))} but no stock page; mapped to sector"
        elif len(codes) == 0:
            plan.action = "merge_sector"
            plan.confidence = "medium"
            plan.reason = "no stock code; mapped to sector by location"
        else:
            plan.action = "manual_review"
            plan.confidence = "low"
            plan.reason = f"multiple stock codes {sorted(codes)}; avoid multi-target conflict"
            plan.target = target_sector
            return plan
        plan.target = target_sector
        return plan

    if kind == "news_data" and len(codes) == 0:
        plan.action = "delete_news"
        plan.confidence = "low"
        plan.reason = "no stock code and no sector candidate; route to delete_news quarantine"
        return plan

    plan.action = "manual_review"
    plan.confidence = "low"
    plan.reason = "low confidence; unresolved target uniqueness"
    return plan


def _render_preview(before: str, after: str, src: Path, dst: Path) -> str:
    d = list(unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), fromfile=str(src), tofile=str(dst), lineterm=""))
    if not d:
        return "(no diff)"
    return "".join(d)


def _append_manifest(plan: MergePlan, dry_run: bool = False) -> None:
    if dry_run:
        return
    _ensure_parent(MANIFEST_PATH)
    with MANIFEST_PATH.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(plan.to_json(), ensure_ascii=False) + "\n")


def _update_file(
    plan: MergePlan,
    target_fm: dict[str, Any],
    target_body_no_manual: str,
    target_manual_tail: str,
    source: Path,
    source_fm: dict[str, Any],
    source_body: str,
    dry_run: bool = False,
) -> tuple[str, list[str]]:
    before = dump_markdown(target_fm, target_body_no_manual + target_manual_tail)
    if plan.action == "merge_stock":
        updated_body, payload = _append_stock_merge(source, target_body_no_manual, source_fm, source_body, plan.kind)
    elif plan.action == "merge_sector":
        updated_body, payload = _append_sector_merge(source, target_body_no_manual, source_fm, plan.kind)
    else:
        return before, []

    # ensure manual notes untouched
    after_body = updated_body + target_manual_tail
    sources = target_fm.get("sources")
    source_ref = _raw_ref_path(source)
    if isinstance(sources, list):
        if source_ref not in sources:
            sources.append(source_ref)
    else:
        target_fm["sources"] = [source_ref]
    target_fm["updated"] = today_str()

    after = dump_markdown(target_fm, after_body)
    return after, payload


def _quarantine(path: Path, dry_run: bool = False) -> None:
    target = QUARANTINE_DIR / path.relative_to(ROOT)
    target.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        return
    path.replace(target)


def _quality_sample(records: list[MergePlan], batch_name: str, ratio: float = 0.1) -> list[MergePlan]:
    if not records:
        return []
    sample_size = max(1, round(len(records) * ratio))
    if sample_size == 0:
        return []
    rnd = random.Random(20260525)
    indices = sorted(set(rnd.sample(range(len(records)), min(sample_size, len(records)))))
    return [records[i] for i in indices]


def _format_counts(records: list[MergePlan]) -> dict[str, int]:
    counts: dict[str, int] = {"merge_stock": 0, "merge_sector": 0, "delete_news": 0, "manual_review": 0}
    for item in records:
        counts[item.action] = counts.get(item.action, 0) + 1
    return counts


def run_once(dry_run: bool = False, limit: int | None = None) -> dict[str, int]:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    seen_hashes, seen_sources = _load_existing_manifest(MANIFEST_PATH)
    stock_idx = _build_stock_page_index(ROOT)
    sector_idx = _build_sector_index(ROOT)

    files = sorted([
        p for p in ROOT.rglob("*.md")
        if p.is_file() and (p.name.startswith("ima-") or p.name.startswith("news_data-")) and ".qurantine" not in p.parts
    ])

    if limit:
        files = files[:limit]

    all_records: list[MergePlan] = []
    skipped_duplicates = 0
    failures: list[tuple[MergePlan, str]] = []

    # classify and split batches
    plans: list[MergePlan] = []
    for src in files:
        h = _source_hash(src)
        if h in seen_hashes or src.as_posix() in seen_sources:
            dup = MergePlan(src, "ima" if src.name.startswith("ima-") else "news_data")
            dup.action = "manual_review"
            dup.confidence = "low"
            dup.reason = "source_hash duplicate with existing manifest"
            dup.status = "skipped"
            all_records.append(dup)
            skipped_duplicates += 1
            _append_manifest(dup, dry_run=dry_run)
            if not dry_run:
                _quarantine(src, dry_run=dry_run)
            continue

        try:
            fm, body = _extract_headmatter_and_text(src)
            plan = _classify(src, fm, body, stock_idx, sector_idx)
            if plan.target and plan.target.exists():
                _ = plan.target  # keep static
        except Exception as exc:
            plan = MergePlan(src, "ima" if src.name.startswith("ima-") else "news_data")
            plan.action = "manual_review"
            plan.reason = f"classify_error: {type(exc).__name__}: {exc}"
            plan.status = "failure"
            failures.append((plan, str(exc)))
            all_records.append(plan)
            continue
        plans.append(plan)

    random.seed(20260525)
    b0 = random.sample(plans, min(20, len(plans)))
    # deterministic buckets
    b1 = [p for p in plans if p.action == "merge_stock" and p.kind == "news_data" and p not in b0]
    b3 = [p for p in plans if p.kind == "ima" and p not in b0 and p not in b1]
    b4 = [p for p in plans if p not in b0 and p not in b1 and p not in b3]

    processed: list[MergePlan] = []
    review_items: list[MergePlan] = []

    def process_batch(name: str, batch_items: list[MergePlan]) -> None:
        for plan in batch_items:
            if plan in b0:
                plan.reason += " [B0]"
            if plan.action in {"merge_stock", "merge_sector"}:
                try:
                    src_fm, src_body = _extract_headmatter_and_text(plan.source)
                    target_fm, target_body = _extract_headmatter_and_text(plan.target)
                    editable_target, target_manual_tail = _safe_split_section(target_body)
                    before_text = plan.target.read_text(encoding="utf-8") if plan.target.exists() else ""
                    after_text, payload = _update_file(
                        plan,
                        target_fm,
                        editable_target,
                        target_manual_tail,
                        plan.source,
                        src_fm,
                        src_body,
                        dry_run=dry_run,
                    )
                    if not dry_run:
                        preview = _render_preview(before_text, after_text, plan.source, plan.target)
                        plan.preview = "\n".join(preview.splitlines()[:120])
                        plan.target.write_text(after_text, encoding="utf-8")
                    plan.status = "success"
                    seen_hashes.add(_source_hash(plan.source))
                    seen_sources.add(plan.source.as_posix())
                    if not dry_run:
                        _append_manifest(plan, dry_run=False)
                        _quarantine(plan.source, dry_run=False)
                        if plan.action == "merge_stock":
                            print(f"[{name}] merge_stock -> {plan.source.name} -> {plan.target.name}")
                        else:
                            print(f"[{name}] merge_sector -> {plan.source.name} -> {plan.target.name}")
                        if plan.preview:
                            print(f"[preview]\n{plan.preview}\n")
                except Exception as exc:
                    plan.status = "failure"
                    plan.error = f"{type(exc).__name__}: {exc}"
                    plan.reason = f"write_error: {plan.reason}; {plan.error}"
                    plan.action = "manual_review"
                    failures.append((plan, plan.error))
                    print(f"[{name}] FAIL {plan.source.name}: {plan.error}")
            else:
                # delete_news/manual_review are non-write actions
                if plan.action == "delete_news":
                    plan.status = "success"
                    if not dry_run:
                        _append_manifest(plan, dry_run=False)
                        _quarantine(plan.source, dry_run=False)
                        print(f"[{name}] delete_news -> {plan.source.name}")
                    else:
                        print(f"[{name}] dry-run delete_news -> {plan.source.name}")
                else:
                    plan.status = "manual_review"
                    if not dry_run:
                        _append_manifest(plan, dry_run=False)
                    print(f"[{name}] manual_review -> {plan.source.name} reason={plan.reason}")
            processed.append(plan)

    for plan in b0:
        if plan in processed:
            continue
        process_batch("B0", [plan])
    process_batch("B1", b1)
    process_batch("B3", b3)
    process_batch("B4", b4)

    # Retry batch: fallback pass for failures
    retry = [item for item, _ in failures]
    if retry:
        for plan in retry:
            if not plan.source.exists():
                continue
            try:
                fm, body = _extract_headmatter_and_text(plan.source)
                fallback_codes = set(_extract_codes_from_text(f"{fm.get('title','')}\n{body[:2000]}"))
                if len(fallback_codes) == 1:
                    plan.action = "merge_stock"
                    plan.confidence = "low"
                    code = next(iter(fallback_codes))
                    target = _choose_target_stock(code, stock_idx)
                    if target is not None:
                        plan.target = target
                        plan.reason = f"retry: fallback single code {code}"
                        process_batch("B5", [plan])
                        continue
                target_sector = _choose_target_sector(plan.source, sector_idx)
                if target_sector is not None:
                    plan.action = "manual_review"
                    plan.reason = "retry fallback no-confidence"
                if not dry_run and not plan.target:
                    _append_manifest(plan, dry_run=False)
                    _quarantine(plan.source, dry_run=False)
            except Exception as exc:
                plan.status = "failure"
                plan.error = f"{type(exc).__name__}: {exc}"
                plan.reason = f"retry_error: {plan.reason}; {plan.error}"
                if not dry_run:
                    _append_manifest(plan, dry_run=False)

    batch_names = [
        ("B0", b0),
        ("B1", b1),
        ("B3", b3),
        ("B4", b4),
        ("B5", [item for item, _ in failures]),
    ]
    for name, batch in batch_names:
        sample = _quality_sample(batch, name)
        print(f"[QUALITY] {name} sample {len(sample)}/{len(batch)}")
        for item in sample:
            print(f"  - {item.source.name} | {item.action} | {item.reason}")

    counts = _format_counts(processed)
    counts["skipped_duplicates"] = skipped_duplicates
    counts["failures"] = len(failures)
    counts["total"] = len(files)

    summary = {
        "total": len(files),
        "processed": len(processed),
        "batch_sizes": {
            "B0": len(b0),
            "B1": len(b1),
            "B3": len(b3),
            "B4": len(b4),
            "B5": len([item for item, _ in failures]),
        },
        "counts": counts,
    }

    _write_summary(summary, summary)
    print(f"summary: {json.dumps(counts, ensure_ascii=False)}")
    return counts


def _write_summary(summary: dict[str, Any], records: dict[str, Any]) -> None:
    status = "DONE_WITH_CONCERNS" if summary.get("counts", {}).get("failures", 0) else "DONE"
    lines = [
        "# compiled recompile report",
        f"date: 2026-05-25",
        "",
        f"status: {status}",
        "",
        "## 统计",
        f"- total: {summary['total']}",
        f"- processed: {summary['processed']}",
        f"- batch: B0={summary['batch_sizes']['B0']}, B1={summary['batch_sizes']['B1']}, B3={summary['batch_sizes']['B3']}, B4={summary['batch_sizes']['B4']}, B5={summary['batch_sizes']['B5']}",
        "",
        "## 行动统计",
        f"- merge_stock: {records['counts']['merge_stock']}",
        f"- merge_sector: {records['counts']['merge_sector']}",
        f"- delete_news: {records['counts']['delete_news']}",
        f"- manual_review: {records['counts']['manual_review']}",
        f"- skipped_duplicates: {records['counts']['skipped_duplicates']}",
        f"- failures: {records['counts']['failures']}",
        "",
        "## 输出",
        "- manifest: reports/agent_artifacts/2026-05-25/compiled-recompile-manifest.jsonl",
        "- summary: reports/agent_artifacts/2026-05-25/compiled-recompile-summary.md",
        "",
        "## 说明",
        "- 每条 manifest 追加写入，便于中断后恢复；已按 batch 输出预览样本。",
        "- Manual Notes 块未被覆盖，追加发生在正文段落前。",
    ]
    SUMMARY_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    run_once(dry_run=args.dry_run, limit=args.limit)


if __name__ == "__main__":
    main()
