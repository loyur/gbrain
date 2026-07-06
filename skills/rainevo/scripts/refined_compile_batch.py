#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, List, Sequence, Tuple


# Keep imports local so the script can run from workspace root directly.
def _find_workspace_root(start: Path) -> Path:
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
sys.path.insert(0, str(WORKSPACE_ROOT))

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None

from skills.rainevo.wiki_manager._shared import dump_markdown, today_str  # noqa: E402
from skills.rainevo.core.llm_config import call_llm  # noqa: E402


SOURCE_ROOT = (
    WORKSPACE_ROOT
    / "skills"
    / "rainevo"
    / "memory"
    / "macwiki"
    / "finance"
)
REPORT_PATH = (
    WORKSPACE_ROOT
    / "reports"
    / "agent_artifacts"
    / "2026-05-25"
    / "refined-compile"
    / "batch-test-100.jsonl"
)
MODEL = "deepseek/deepseek-v4-flash"
BATCH_SIZE_DEFAULT = 10
STOCK_DIR = "个股分析"
SECTORS_PREFIX = "sectors"
STOCK_CODE_RE = re.compile(
    r"(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|(?P<exch_lower>sz|sh|bj|hk)(?P<code2>\d{5,6})",
    re.IGNORECASE,
)


SECTION_TO_ENSURE = {
    "stock": "### 看多逻辑",
    "sector": "## 证据小节",
}


def _load_yaml(text: str) -> dict[str, Any]:
    if not text.strip():
        return {}
    if yaml is not None:
        try:
            parsed = yaml.safe_load(text)
            return dict(parsed or {})
        except Exception:
            pass

    data: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            items = data.setdefault(current_key, [])
            if isinstance(items, list):
                items.append(line[4:].strip().strip("\"'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if value == "":
            data[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [part.strip().strip("\"'") for part in inner.split(",") if part.strip()]
            continue
        if value.startswith("{") and value.endswith("}"):
            try:
                data[key] = json.loads(value)
                continue
            except Exception:
                data[key] = value.strip("\"'")
                continue
        data[key] = value.strip("\"'")
    return data


def _parse_markdown(path: Path) -> tuple[dict[str, Any], str]:
    raw_text = path.read_text(encoding="utf-8")
    if not raw_text.startswith("---\n") and not raw_text.startswith("---\r\n"):
        return {}, raw_text

    normalized = raw_text.replace("\r\n", "\n")
    fm_block = ""
    body = ""
    marker = "\n---\n"
    start = normalized.find("---\n", 0)
    if start != 0:
        return {}, normalized
    end = normalized.find(marker, len("---\n"))
    if end < 0:
        return {}, normalized
    fm_block = normalized[len("---\n") : end]
    body = normalized[end + len(marker) :]
    return _load_yaml(fm_block), body


def _normalize_code(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    match = STOCK_CODE_RE.search(text)
    if not match:
        return None
    code = match.group("code") or match.group("code2")
    exchange = match.group("exchange") or match.group("exch_lower")
    if not code or not exchange:
        return None
    return f"{code}.{str(exchange).upper()}"


def _coerce_codes(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, Iterable):
        items = [str(item).strip() for item in value if str(item).strip()]
    else:
        items = [str(value).strip()]

    codes: list[str] = []
    seen: set[str] = set()
    for item in items:
        code = _normalize_code(item)
        if not code:
            continue
        if code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def _extract_codes_from_text(text: str) -> list[str]:
    seen: set[str] = set()
    codes: list[str] = []
    if not text:
        return codes
    for match in STOCK_CODE_RE.finditer(text):
        code = match.group("code") or match.group("code2")
        exchange = match.group("exchange") or match.group("exch_lower")
        if not code or not exchange:
            continue
        key = f"{code}.{str(exchange).upper()}"
        if key not in seen:
            seen.add(key)
            codes.append(key)
    return codes


def _safe_split_manual(body: str) -> tuple[str, str]:
    marker = "\n## Manual Notes"
    idx = body.find(marker)
    if idx < 0:
        return body, ""
    return body[:idx], body[idx:]


def _find_section_span(lines: Sequence[str], heading: str) -> tuple[int, int] | None:
    start = None
    target = heading.strip()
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


def _append_to_section(body: str, heading: str, payload: str, *, insert_at_file_end_if_missing: bool = True) -> tuple[str, bool]:
    if not payload.endswith("\n"):
        payload = f"{payload}\n"
    lines = body.split("\n")
    span = _find_section_span(lines, heading)
    changed = False
    created = False

    if span is None:
        created = True
        new_line = f"{heading}\n{payload}"
        if insert_at_file_end_if_missing:
            body_new = body.rstrip("\n") + "\n\n" + new_line
        else:
            body_new = new_line + "\n" + body if not body.strip() else f"{new_line}\n{body}"
        return body_new.rstrip("\n") + "\n", created

    s, e = span
    section_lines = lines[s:e]
    if payload.strip() in [ln.strip() for ln in section_lines]:
        return body, changed

    insert_at = e
    merged_lines = lines[:insert_at]
    merged_lines.extend(payload.rstrip("\n").split("\n"))
    merged_lines.extend(lines[insert_at:])
    body_new = "\n".join(merged_lines)
    return body_new.rstrip("\n") + "\n", True


def _ensure_frontmatter_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)]


def _to_anchor(source_idx: int) -> str:
    return f"S{source_idx}"


def _build_stock_index(root: Path) -> dict[str, list[Path]]:
    idx: dict[str, list[Path]] = {}
    stock_root = root / STOCK_DIR
    if not stock_root.exists():
        return idx
    for path in stock_root.rglob("*.md"):
        if not path.is_file() or path.name == "index.md":
            continue
        code = _normalize_code(path.name)
        if code is None:
            continue
        idx.setdefault(code.upper(), []).append(path)
    return idx


def _build_sector_index(root: Path) -> tuple[dict[str, list[Path]], dict[str, list[Path]]]:
    path_idx: dict[str, list[Path]] = {}
    token_idx: dict[str, list[Path]] = {}

    for path in root.rglob(f"{SECTORS_PREFIX}*.md"):
        if not path.is_file():
            continue
        rel_parent = str(path.parent.relative_to(root))
        path_idx.setdefault(rel_parent, []).append(path)
        if rel_parent not in path_idx:
            path_idx[rel_parent] = [path]

        stem = path.stem.lower()
        if stem.startswith(SECTORS_PREFIX):
            token = stem[len(SECTORS_PREFIX) :].strip("-").strip("_")
            if token:
                token_idx.setdefault(token, []).append(path)

        # add title-ish tokens from name
        for token in re.split(r"[-_\s]+", path.stem.lower()):
            token = token.strip("-_")
            if token:
                token_idx.setdefault(token, []).append(path)

        for seg in path.parent.parts:
            segn = str(seg).lower()
            if segn:
                path_idx.setdefault(segn, []).append(path)
                token_idx.setdefault(segn, []).append(path)

    # dedupe list entries
    for d in (path_idx, token_idx):
        for key in list(d.keys()):
            d[key] = sorted(set(d[key]), key=lambda p: p.as_posix())
    return path_idx, token_idx


def _find_target(
    source: Path,
    source_fm: dict[str, Any],
    source_body: str,
    extracted: dict[str, Any],
    stock_idx: dict[str, list[Path]],
    sector_path_idx: dict[str, list[Path]],
    sector_token_idx: dict[str, list[Path]],
) -> tuple[str, Path | None, str]:
    subject = str(extracted.get("subject") or "").strip().lower() or "unknown"
    subject_key = str(extracted.get("subject_key") or "").strip()

    codes = []
    for key in ("stock_code", "related_stocks", "stockCodes", "stock"):
        codes.extend(_coerce_codes(source_fm.get(key)))
    codes.extend(_coerce_codes(subject_key))
    codes.extend(_extract_codes_from_text(str(source_fm.get("title") or "")))
    codes.extend(_extract_codes_from_text(source_body[:2000]))

    if subject == "stock":
        for code in codes:
            code = code.upper()
            candidates = stock_idx.get(code)
            if not candidates:
                continue
            return "stock", candidates[0], code

    # fallback: if frontmatter already carries one unique stock_code, still treat as stock
    if len(codes) == 1:
        candidate = stock_idx.get(codes[0].upper())
        if candidate:
            return "stock", candidate[0], codes[0].upper()

    if subject in ("sector", "macro"):
        for key in [subject_key, source_fm.get("category", ""), source_fm.get("subcategory", ""), str(source_fm.get("topic", ""))]:
            normalized = str(key).strip().lower()
            if not normalized:
                continue
            if normalized in sector_token_idx and sector_token_idx[normalized]:
                return "sector", sector_token_idx[normalized][0], normalized
            if normalized in sector_path_idx and sector_path_idx[normalized]:
                return "sector", sector_path_idx[normalized][0], normalized

    # location fallback
    rel_parts = list(source.relative_to(SOURCE_ROOT).parts)
    for i in range(len(rel_parts) - 1, 0, -1):
        key = "/".join(rel_parts[:i])
        if key in sector_path_idx and sector_path_idx[key]:
            return "sector", sector_path_idx[key][0], key
    # parent fallback with tokens
    for p in rel_parts[:-1]:
        norm = str(p).lower()
        if norm in sector_token_idx and sector_token_idx[norm]:
            return "sector", sector_token_idx[norm][0], norm

    return "unknown", None, ""


def _format_anchor_row(anchor: str, source_ref: str) -> str:
    return f"- [{anchor}] {source_ref}"


def _source_ref_from_frontmatter(source_fm: dict[str, Any], source_path: Path) -> str:
    fm_sources = source_fm.get("sources")
    if isinstance(fm_sources, list) and fm_sources:
        return str(fm_sources[0])
    if isinstance(fm_sources, str) and fm_sources.strip():
        return fm_sources.strip()
    if isinstance(source_fm.get("raw_file"), str):
        return str(source_fm["raw_file"])
    if isinstance(source_fm.get("source_id"), str) and source_fm["source_id"].strip():
        return str(source_fm["source_id"]).strip()
    return source_path.relative_to(SOURCE_ROOT).as_posix()


def _extract_jsonish(raw: str) -> dict[str, Any] | None:
    if not raw.strip():
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        # strip markdown fences
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```\s*$", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    # keep the first complete JSON object in the response
    m = re.search(r"\{[\s\S]*\}", cleaned)
    if not m:
        return None
    obj = m.group(0)
    try:
        parsed = json.loads(obj)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        return None
    return None


def _clean_list(values: Any, max_items: int = 6) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    if not isinstance(values, list):
        values = [values]
    for item in values:
        text = str(item).strip()
        if not text:
            continue
        out.append(text)
        if len(out) >= max_items:
            break
    return out


def _call_llm_to_extract(source_path: Path, fm: dict[str, Any], body: str, source_idx: int) -> tuple[bool, dict[str, Any], str]:
    title = str(fm.get("title") or source_path.stem)
    source_snippet = (body or "").strip()
    if len(source_snippet) > 4200:
        source_snippet = source_snippet[:4200]

    prompt = (
        "你是金融知识库精炼编译助手。请基于给定素材严格抽取结构化结果（只返回 JSON）。\n"
        "输出字段：investment_value, subject, subject_key, thesis, timeline_events, risks。\n"
        "字段说明：\n"
        "- investment_value: high|medium|low|none\n"
        "- subject: stock|sector|macro|unknown\n"
        "- subject_key: 股票代码(如 000300.SH)、板块名或空\n"
        "- thesis: 一句话可执行的当前有效结论\n"
        "- timeline_events: 不超过6条关键时间事件（JSON数组）\n"
        "- risks: 不超过6条主要风险（JSON数组）\n\n"
        f"素材文件: {source_path.name}\n"
        f"素材标题: {title}\n"
        "素材内容如下：\n"
        f"{source_snippet}\n"
    )
    system_prompt = (
        "你只输出合法 JSON 对象，不允许附加解释文字；"
        "数组可为空，不可包含 null。"
    )
    result = call_llm(prompt, system_prompt=system_prompt, model=MODEL, max_tokens=1200, temperature=0.25, timeout=120)
    if not result.get("ok"):
        return False, {"error": result.get("error", "llm call failed"), "source_index": source_idx}, result.get("content", "")

    payload = _extract_jsonish(str(result.get("content", "")))
    if not isinstance(payload, dict):
        return False, {"error": "invalid llm json", "raw": result.get("content", "")[:300]}, str(result.get("content", ""))

    normalized = {
        "investment_value": str(payload.get("investment_value", "none")).strip().lower() or "none",
        "subject": str(payload.get("subject", "unknown")).strip().lower() or "unknown",
        "subject_key": str(payload.get("subject_key", "")).strip(),
        "thesis": str(payload.get("thesis", "")).strip(),
        "timeline_events": _clean_list(payload.get("timeline_events"), 6),
        "risks": _clean_list(payload.get("risks"), 6),
    }
    if normalized["investment_value"] not in {"high", "medium", "low", "none"}:
        normalized["investment_value"] = "none"
    if normalized["subject"] not in {"stock", "sector", "macro", "unknown"}:
        normalized["subject"] = "unknown"
    if not normalized["thesis"]:
        normalized["thesis"] = "暂无明确可落地结论。"
    return True, normalized, str(result.get("content", ""))


def _anchor_exists(section_text: str, anchor: str) -> bool:
    return f"[{anchor}]" in section_text


def _choose_anchor_section(target_body: str) -> str:
    if "### 自动提取时间线" in target_body:
        return "### 自动提取时间线"
    if "## 时间线" in target_body:
        return "## 时间线"
    return "### 自动提取时间线"


def _append_entry(
    target_fm: dict[str, Any],
    target_body: str,
    target_path: Path,
    subject: str,
    anchor: str,
    extracted: dict[str, Any],
    source_ref: str,
) -> tuple[str, dict[str, bool]]:
    editable, manual_tail = _safe_split_manual(target_body)
    updates = {"source_anchor": False, "timeline": False, "thesis": False, "risks": False}
    anchor_row = _format_anchor_row(anchor, source_ref)

    # 来源锚点
    if "## 来源锚点" in editable:
        section_anchor = editable
        if anchor_row not in section_anchor:
            section_anchor, changed = _append_to_section(section_anchor, "## 来源锚点", f"{anchor_row}")
            updates["source_anchor"] = changed
        else:
            updates["source_anchor"] = False
    else:
        section_anchor = editable
        section_anchor, _ = _append_to_section(section_anchor, "## 来源锚点", anchor_row)
        updates["source_anchor"] = True

    # 时间线
    timeline_section = _choose_anchor_section(section_anchor)
    timeline_lines = [f"- {line}" for line in extracted.get("timeline_events", [])]
    if not timeline_lines:
        timeline_lines = [f"- [{anchor}] 当前文档新增观点参考 {target_path.name}。"]
    timeline_payload = "\n".join([f"{line if line.startswith('-') else '- ' + line}" for line in timeline_lines])
    # ensure anchor tagging
    if f"[{anchor}]" not in timeline_payload:
        # append anchor to every event if none
        timeline_payload = "\n".join([
            ln.rstrip()
            if f"[{anchor}]" in ln
            else f"{ln}（[{anchor}]）"
            for ln in timeline_payload.split("\n")
        ])
    section_anchor, changed = _append_to_section(
        section_anchor,
        timeline_section,
        timeline_payload,
        insert_at_file_end_if_missing=True,
    )
    updates["timeline"] = changed

    # 当前有效结论（看多）
    section_anchor, changed = _append_to_section(section_anchor, "## 当前有效结论", "### 看多逻辑")
    section_anchor, changed2 = _append_to_section(
        section_anchor,
        "### 看多逻辑",
        f"- [{anchor}] {extracted.get('thesis', '')}",
    )
    updates["thesis"] = changed or changed2

    # 风险
    section_anchor, changed = _append_to_section(section_anchor, "### 风险因素", "")
    risk_lines = [
        f"- [{anchor}] {risk}" for risk in _clean_list(extracted.get("risks"), 6)
    ]
    if risk_lines:
        section_anchor, changed2 = _append_to_section(
            section_anchor,
            "### 风险因素",
            "\n".join(risk_lines),
        )
        updates["risks"] = changed or changed2

    editable_after = section_anchor

    existing_sources = _ensure_frontmatter_list(target_fm.get("sources"))
    if source_ref not in existing_sources:
        existing_sources.append(source_ref)
    target_fm["sources"] = existing_sources
    target_fm["updated"] = today_str()
    target_fm["compiled_source_subject"] = subject
    target_fm["compiled_source_anchor"] = anchor

    after_doc = dump_markdown(target_fm, editable_after + manual_tail)
    return after_doc, updates


def _run_preview(before: str, after: str, source: Path, target: Path) -> str:
    from difflib import unified_diff

    diff = unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=str(source),
        tofile=str(target),
        n=3,
    )
    chunk = "".join(diff)
    if not chunk:
        return "(no change)"
    lines = chunk.splitlines()
    return "\n".join(lines[:60])


def run_batch(source_dir: Path, limit: int, batch_size: int, apply_mode: bool, report_path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    stock_idx = _build_stock_index(source_dir)
    sector_path_idx, sector_token_idx = _build_sector_index(source_dir)

    files = sorted(
        [
            p
            for p in source_dir.rglob("*.md")
            if p.is_file() and p.name.startswith("ima-") and ".qurantine" not in p.parts
        ]
    )
    if limit:
        files = files[:limit]

    if not files:
        print("No source files matched (ima-*).")
        return [], []

    report_path.parent.mkdir(parents=True, exist_ok=True)
    # keep one clean run artifact
    report_path.write_text("", encoding="utf-8")
    updated_files: list[str] = []
    records: list[dict[str, Any]] = []

    total = len(files)
    for idx, source in enumerate(files, start=1):
        anchor = _to_anchor(idx)
        status = {
            "source_path": source.as_posix(),
            "status": "pending",
            "action": "skip",
            "target_path": "",
            "subject": "unknown",
            "subject_key": "",
            "investment_value": "none",
            "reason": "",
            "anchor": anchor,
            "updated_sections": [],
            "apply": apply_mode,
        }

        source_fm, source_body = _parse_markdown(source)
        ok, extracted, raw_llm = _call_llm_to_extract(source, source_fm, source_body, idx)
        if not ok:
            status.update({"status": "failure", "reason": extracted.get("error", "llm_failed"), "llm_raw": raw_llm[:260]})
            with report_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(status, ensure_ascii=False) + "\n")
            records.append(status)
            continue

        status["subject"] = extracted.get("subject", "unknown")
        status["subject_key"] = extracted.get("subject_key", "")
        status["investment_value"] = extracted.get("investment_value", "none")
        source_ref = _source_ref_from_frontmatter(source_fm, source)

        kind, target_path, matched_key = _find_target(
            source,
            source_fm,
            source_body,
            extracted,
            stock_idx,
            sector_path_idx,
            sector_token_idx,
        )
        status["target_hint"] = matched_key

        if target_path is None:
            status.update({"status": "skipped", "action": "manual_review", "reason": "no target page matched"})
            status["updated_sections"] = []
            with report_path.open("a", encoding="utf-8") as fp:
                status["reason"] = status["reason"]
                fp.write(json.dumps(status, ensure_ascii=False) + "\n")
            continue

        status["action"] = f"merge_{kind}"
        if kind not in {"stock", "sector"}:
            status["status"] = "skipped"
            status["reason"] = f"unsupported target kind: {kind}"
            with report_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(status, ensure_ascii=False) + "\n")
            continue

        status["target_path"] = target_path.as_posix()
        target_fm, target_body = _parse_markdown(target_path)
        before = dump_markdown(target_fm, target_body)
        after, updates = _append_entry(target_fm, target_body, target_path, status["subject"], anchor, extracted, source_ref)

        changed_flags = [k for k, v in updates.items() if v]
        status["updated_sections"] = changed_flags
        if changed_flags:
            if apply_mode:
                target_path.write_text(after, encoding="utf-8")
                status["status"] = "success"
                if status["target_path"] not in updated_files:
                    updated_files.append(status["target_path"])
                status["reason"] = "written"
            else:
                preview = _run_preview(before, after, source, target_path)
                status["status"] = "preview"
                status["preview"] = preview
        else:
            status["status"] = "skipped"
            status["reason"] = "no section changes"

        with report_path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(status, ensure_ascii=False) + "\n")

        records.append(status)
        if idx % batch_size == 0 or idx == total:
            print(f"[progress] {idx}/{total} handled (last: {source.name})")

        if not apply_mode and status.get("status") == "preview" and status.get("preview"):
            print(f"[dry-run] {source.name} -> {status['target_path']}\n{status['preview']}\n")

    return sorted(set(updated_files)), records


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Batch refine-compile script for ima-* sources.")
    parser.add_argument("--source-dir", default=str(SOURCE_ROOT), help="Finance compiled root directory")
    parser.add_argument("--limit", type=int, default=100, help="Only process first N files")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE_DEFAULT, help="Print progress each N files")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually write updates to target files. Without this flag, dry-run mode.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    source_dir = Path(args.source_dir)
    updated_files, records = run_batch(
        source_dir=source_dir,
        limit=args.limit,
        batch_size=max(1, args.batch_size),
        apply_mode=args.apply,
        report_path=REPORT_PATH,
    )

    print("\n更新文件:", json.dumps(updated_files, ensure_ascii=False))
    status_counts: OrderedDict[str, int] = OrderedDict()
    for item in records:
        status_counts[item.get("status", "unknown")] = status_counts.get(item.get("status", "unknown"), 0) + 1

    print("处理统计:", json.dumps(status_counts, ensure_ascii=False))
    if args.apply:
        print(f"日志已写入: {REPORT_PATH}")
    else:
        print(f"Dry-run 预览完成，日志写入: {REPORT_PATH}")


if __name__ == "__main__":
    main()
