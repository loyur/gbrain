from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

from ._shared import DomainConfig, _make_compile_marker, dump_markdown, ensure_dir, get_quality_gate_mode, get_llm_route_enabled, load_markdown, markdown_title, normalize_frontmatter, now_iso, today_str, write_quality_gate_failure, write_pending_route
from .llm_adapter import FallbackRecord, call_with_fallback, fallback_stats
from .normalizers import (
    _apply_subcategory,
    _build_unified_prompt,
    _compiled_target_path,
    _enrich_compiled_body,
    _finance_category_is_pending,
    _infer_subcategory,
    _manual_notes,
    _markdown_heading_content,
    _normalize_generated,
    _render_generated,
    _resolve_category,
)
from .quality import quality_report_dict
from .renderer import _wiki_relative
from .finance_compiled_cleaner import clean_stock_compiled_body, CleanResult
from .size_gate import enforce_compiled_size
from .llm_stages import llm_quality_gate, llm_repair_normalize, llm_route_raw, llm_incremental_merge, llm_stock_pollution_judge, route_shadow_diff, make_route_result, build_target_manifest, _compute_body_hash


# Lazy import helpers to avoid circular imports (stock_merge imports from batch)
def _get_stock_merge_helpers():
    """Lazy import from stock_merge to avoid circular import at module load."""
    from .stock_merge import STOCK_MERGE_CATEGORY, _stock_merged_compiled_path
    return _stock_merged_compiled_path, STOCK_MERGE_CATEGORY


def _stock_size_strategy(config: object, target_path: Path) -> str:
    """Return the configured size strategy. Split is no longer supported."""
    return str(getattr(config, "compiled_size_strategy", None) or "passthrough").strip().lower()


DAILY_INFO_CATEGORY = "每日信息汇总"
DAILY_COMPILE_RECORD_HEADING = "## 当日编译记录"

CONCEPT_SKELETON_TAGS = ["概念题材", "concept"]


def _build_concept_skeleton_fm(
    concept_name: str,
    category: str,
    *,
    concept_code: str | None = None,
    stock_count: int | None = None,
    created: str | None = None,
) -> dict:
    """Build unified concept-skeleton frontmatter dict.

    Required fields always present; optional fields (concept_code, stock_count)
    only included when truthy (stock_count=0 counts as truthy — it's a valid value).
    `created` defaults to today's ISO date.

    Pure function — no side effects. Used by _ensure_concept_skeleton_page to
    keep frontmatter construction testable and consistent.
    """
    from datetime import date

    fm: dict = {
        "title": concept_name,
        "type": "concept",
        "domain": "finance",
        "category": category,
        "created": created or date.today().isoformat(),
        "tags": list(CONCEPT_SKELETON_TAGS),  # copy, not reference
    }
    if concept_code:  # falsy (None/empty) excluded
        fm["concept_code"] = concept_code
    if stock_count is not None:  # 0 is valid, only None excluded
        fm["stock_count"] = stock_count
    return fm


def _ensure_concept_skeleton_page(
    *,
    target_path: Path,
    category: str,
    concept_name: str,
    domain: str,
    dry_run: bool,
) -> bool:
    """Create a skeleton concept page if it doesn't already exist.

    Only for finance domain concept pages. Creates a minimal frontmatter +
    heading skeleton so the concept is discoverable before raw content arrives.

    Returns True if the skeleton was created, False otherwise.
    """
    from .normalizers import _assert_category_allowed
    from datetime import date

    if domain != "finance" or not category or not concept_name:
        return False
    if dry_run:
        return False
    if target_path.exists():
        return False

    # ALLOW-LIST gate: reject categories not in domain allow-list
    try:
        _assert_category_allowed(domain, category)
    except ValueError:
        print(
            f"[concept_skeleton] SKIP: {target_path} category={category} not in allow-list",
            flush=True,
        )
        return False

    today = date.today().isoformat()
    concept_stem = target_path.stem

    frontmatter = _build_concept_skeleton_fm(concept_name, category, created=today)
    # Use the same normalized concept stem for the filename reference
    body = f"# {concept_name}\n\n> 自动创建的概念页面。后续 macraw 有对应 raw 源文档时，编译管线会自动更新此页面。\n"

    from .renderer import dump_markdown
    content = dump_markdown(frontmatter, body)

    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(content, encoding="utf-8")
        print(
            f"[concept_skeleton] CREATED: {target_path} category={category} concept={concept_name}",
            flush=True,
        )
        return True
    except Exception as exc:
        print(
            f"[concept_skeleton] FAIL: {target_path}: {type(exc).__name__}: {exc}",
            file=sys.stderr, flush=True,
        )
        return False


_PYTEST_TMP_MARKERS = (
    "/private/var/folders/",
    "pytest-of-",
    "/tmp/pytest-",
)


def _is_pytest_or_tmp_path(path: Path) -> bool:
    """Check if a path is a pytest temporary path or system tmp path.

    Returns True if the resolved path contains any pytest/tmp marker,
    preventing accidental writes to production daily wiki from tests.
    """
    p = str(path.resolve())
    return any(marker in p for marker in _PYTEST_TMP_MARKERS)


def _append_finance_daily_compile_record(
    *,
    config: DomainConfig,
    target_path: Path,
    raw_path: Path,
    category: str,
    subcategory: str | None,
    title: str,
) -> None:
    if config.domain != "finance" or category == DAILY_INFO_CATEGORY:
        return

    day = today_str()
    daily_path = config.compiled_dir / DAILY_INFO_CATEGORY / f"{day}.md"
    if daily_path.resolve() == target_path.resolve():
        return

    # Guard: reject pytest/tmp paths to avoid polluting production wiki
    if _is_pytest_or_tmp_path(target_path) or _is_pytest_or_tmp_path(raw_path):
        return

    target_rel = _wiki_relative(target_path)
    raw_rel = _wiki_relative(raw_path)
    marker = _make_compile_marker(target_rel, [raw_rel])
    if daily_path.exists():
        text = daily_path.read_text(encoding="utf-8")
    else:
        now = now_iso()
        text = "\n".join(
            [
                "---",
                f"title: 每日信息汇总 {day}",
                "type: compiled",
                "domain: finance",
                f"category: {DAILY_INFO_CATEGORY}",
                "status: published",
                "confidence: medium",
                f"created: '{day}'",
                f"updated: '{now}'",
                "---",
                "",
                f"# 每日信息汇总 {day}",
                "",
            ]
        )

    if marker in text:
        return

    if f"\n{DAILY_COMPILE_RECORD_HEADING}\n" not in text:
        text = text.rstrip() + f"\n\n{DAILY_COMPILE_RECORD_HEADING}\n\n"
    else:
        text = text.rstrip() + "\n"

    category_label = category if not subcategory else f"{category}/{subcategory}"
    alias = (title or target_path.stem).replace("|", "/")
    raw_alias = raw_path.name.replace("|", "/")
    line = (
        f"- `{now_iso()}` | `{category_label}` | [[{target_rel}|{alias}]] "
        f"| raw: [[{raw_rel}|{raw_alias}]]\n{marker}\n"
    )
    ensure_dir(daily_path.parent)
    daily_path.write_text(text + line, encoding="utf-8")


def _apply_llm_cleaner_if_enabled(
    rendered_body: str,
    *,
    clean_result: CleanResult,
    frontmatter: dict[str, Any],
    config: object | None = None,
) -> str:
    """Apply LLM stock pollution judgment if enabled, falling back to regex-based cleaning.

    When WIKI_COMPILE_LLM_CLEANER=1 or config.llm_cleaner_enabled=True, uses
    llm_stock_pollution_judge to evaluate each snippet instead of the regex-based
    clean_stock_markdown approach.

    Args:
        rendered_body: The rendered body after regex cleaning.
        clean_result: The result from clean_stock_compiled_body (script regex).
        frontmatter: The page frontmatter (must include stock_code and stock_name).
        config: Optional compile config object.

    Returns:
        The cleaned body text.
    """
    from ._shared import get_llm_cleaner_enabled

    if not get_llm_cleaner_enabled(config):
        # Fall back to script-based clean result
        return clean_result.text

    stock_code = str(frontmatter.get("stock_code") or "").strip()
    stock_name = str(frontmatter.get("stock_name") or "").strip()
    if not stock_code or not stock_name:
        return rendered_body

    # Split rendered_body into snippets (paragraphs) for LLM judgment
    import re as _re
    paragraphs = _re.split(r"\n\s*\n", rendered_body)
    body_snippets = []
    for idx, para in enumerate(paragraphs):
        if para.strip():
            body_snippets.append({
                "snippet_idx": idx,
                "text": para.strip()[:800],
                "context_before": paragraphs[idx - 1].strip()[:200] if idx > 0 else "",
                "context_after": paragraphs[idx + 1].strip()[:200] if idx + 1 < len(paragraphs) else "",
            })

    candidate_offenders = []
    if hasattr(clean_result, "removed_markers"):
        candidate_offenders = list(clean_result.removed_markers)

    judgments = llm_stock_pollution_judge(
        target_stock_code=stock_code,
        target_stock_name=stock_name,
        body_snippets=body_snippets[:40],  # Limit to 40 snippets to avoid token overflow
        candidate_offenders=candidate_offenders[:20],
    )

    if not judgments:
        # LLM returned nothing — fall back to script result
        return clean_result.text

    # Apply judgments
    actions_by_idx: dict[int, str] = {}
    for j in judgments:
        idx = j.get("snippet_idx")
        action = j.get("action", "keep")
        if isinstance(idx, int) and action in ("keep", "remove", "rewrite"):
            actions_by_idx[idx] = action

    kept_paragraphs: list[str] = []
    for idx, para in enumerate(paragraphs):
        action = actions_by_idx.get(idx, "keep")
        if action == "remove":
            continue
        kept_paragraphs.append(para)

    result = "\n\n".join(kept_paragraphs)
    print(
        f"[llm_cleaner] {stock_code}: {len(actions_by_idx)} judgments applied, "
        f"{sum(1 for a in actions_by_idx.values() if a == 'remove')} paragraphs removed",
        flush=True,
    )
    return result


def _build_batch_prompt(
    domain: str,
    files: list[dict[str, Any]],
) -> str:
    """Build a single prompt that compiles multiple related files at once.

    Each file is presented as a numbered section with its own raw content.
    The model outputs a JSON list so Markdown separators inside content are
    not interpreted as page boundaries.
    """
    sections = []
    for i, f in enumerate(files, 1):
        existing_block = ""
        ecb = f.get("existing_compiled_body", "")
        if ecb:
            existing_block = (
                "\n已有 compiled 页面内容（必须完整保留，不可丢弃任何 section）：\n"
                + ecb[:8000] + "\n"
            )
        sections.append(
            f"## 文件 {i}: {f['title']}\n"
            f"分类: {f['category']}\n"
            f"来源: {f['sources']}\n"
            f"{existing_block}\n"
            f"raw 素材:\n{f['raw_body'][:4000]}\n\n"
            f"已有人工备注:\n{f['manual_notes'][:1000]}"
        )

    domain_labels = {"finance": "Finance", "ai": "AI", "reading": "Reading"}
    label = domain_labels.get(domain, domain)

    return f"""你是 {label} Wiki 批量编译器。请依次编译以下 {len(files)} 个源文件。

每个文件的 content 字段内输出结构：
- # 标题
- ## 摘要
- ## 关键信息（2-4节）
- ## 来源锚点
- ## 板块归类

规则：
1. 只输出合法 JSON，不要 Markdown 代码块、思考过程或元描述。
2. 如果文件带有"已有 compiled 页面内容"，必须完整保留其所有 section，在此基础上整合新 raw 素材。不可丢弃已有 section。
3. 严格基于 raw 素材，不引入外部事实。
4. 输出 JSON list，长度必须等于输入文件数，格式如下：
   [{{"index": 0, "title": "标题", "content": "# 标题\\n\\n## 摘要\\n..."}}]
5. index 使用从 0 开始的输入顺序；content 是该文件完整 Markdown 页面。
6. content 内如需换行，使用 JSON 字符串换行转义；不要使用页面分隔线。
7. 如果素材不足，在对应章节写"素材不足"。

{"".join(sections)}

请直接输出 JSON list："""


def _empty_batch_items(file_count: int, reason: str, parser: str) -> list[dict[str, Any]]:
    return [
        {"content": "", "batch_fail_reason": reason, "parser": parser}
        for _ in range(file_count)
    ]


def _json_payload(raw: str) -> Any:
    text = raw.strip()
    fence_match = re.fullmatch(
        r"```(?:json)?\s*(.*?)\s*```",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"json_parse_failed: {exc}") from exc
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError as nested_exc:
            raise ValueError(f"json_parse_failed: {nested_exc}") from nested_exc


def _parse_batch_json(raw: str, file_count: int) -> list[dict[str, Any]]:
    """Parse structured batch output.

    Returns one item per input file. Invalid or missing items are represented
    with an empty content field and a batch_fail_reason so callers can fall
    back per file instead of treating multiple files as one page.
    """
    payload = _json_payload(raw)
    if not isinstance(payload, list):
        raise ValueError("json_payload_not_list")

    items = _empty_batch_items(file_count, "missing_json_item", "json")
    for position, item in enumerate(payload):
        if not isinstance(item, dict):
            if position < file_count:
                items[position]["batch_fail_reason"] = "invalid_json_item"
            continue

        raw_index = item.get("index", position)
        if isinstance(raw_index, str) and raw_index.isdigit():
            raw_index = int(raw_index)
        if not isinstance(raw_index, int) or not 0 <= raw_index < file_count:
            continue

        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            items[raw_index]["batch_fail_reason"] = "invalid_or_empty_json_content"
            continue

        items[raw_index] = {
            "content": content.strip(),
            "batch_fail_reason": None,
            "parser": "json",
        }

    return items


def _parse_batch_legacy(raw: str, file_count: int) -> list[dict[str, Any]]:
    """Parse the pre-JSON separator format when JSON parsing fails."""
    pages = [p.strip() for p in re.split(r"\n(?:\*{3,}|-{3,})\n", raw.strip())]
    if len(pages) != file_count:
        return _empty_batch_items(
            file_count,
            f"legacy_separator_count_mismatch:{len(pages)}/{file_count}",
            "legacy",
        )

    items = []
    for page in pages:
        if page:
            items.append({"content": page, "batch_fail_reason": None, "parser": "legacy"})
        else:
            items.append({
                "content": "",
                "batch_fail_reason": "empty_legacy_page",
                "parser": "legacy",
            })
    return items


def _parse_batch_result(raw: str, file_count: int) -> list[dict[str, Any]]:
    """Parse batch LLM output back into per-file pages."""
    try:
        return _parse_batch_json(raw, file_count)
    except ValueError as exc:
        json_fail_reason = str(exc)

    items = _parse_batch_legacy(raw, file_count)
    for item in items:
        if item.get("batch_fail_reason"):
            item["batch_fail_reason"] = f"{json_fail_reason}; {item['batch_fail_reason']}"
    return items


def _format_attempt_errors(attempts: list[Any]) -> str:
    errors = []
    for item in attempts:
        provider = getattr(item, "provider", "")
        model = getattr(item, "model", "") or "unknown"
        model_label = f"{provider}/{model}" if provider else model
        error = getattr(item, "error", "") or "empty response"
        errors.append(f"{model_label}: {error}")
    return "; ".join(errors) if errors else "no attempt details"


def _serialize_fallback_records(records: list[FallbackRecord]) -> list[dict[str, Any]]:
    return [
        {
            "provider": item.provider,
            "model": item.model,
            "ok": item.success,
            "error": item.error,
            "latency_ms": round(item.latency_ms, 2),
        }
        for item in records
    ]


def _extract_required_sections(domain: str, category: str | None) -> list[str]:
    """Derive required sections from domain prompt template heading structure."""
    from .normalizers import _load_prompt
    try:
        template = _load_prompt(domain, category)
    except Exception:
        return ["摘要", "关键信息", "来源锚点", "板块归类"]
    # Extract ## headings from template
    import re as _re
    headings = _re.findall(r"^##\s+(.+)$", template, _re.MULTILINE)
    if headings:
        return [h.strip() for h in headings]
    return ["摘要", "关键信息", "来源锚点", "板块归类"]


def _run_quality_gate(
    *,
    raw_bundle: str | list[str],
    generated_body: str,
    route_decision: dict[str, Any] | None,
    required_sections: list[str],
    mode: str,
    run_id: str,
    raw_path_str: str,
    compiled_path_str: str,
) -> dict[str, Any] | None:
    """Run LLM quality gate in the given mode. Returns gate result or None on error.

    For hard mode, if gate fails, attempts repair and re-gate.
    Returns None if gate passes or mode is shadow/soft (caller should proceed).
    Returns a dict with gate results if hard mode blocks the write.
    """
    import sys
    try:
        gate_result = llm_quality_gate(
            raw_bundle=raw_bundle,
            compiled_body=generated_body,
            route_decision=route_decision,
            required_sections=required_sections,
        )
    except Exception as exc:
        print(
            f"[quality_gate] FAIL: {raw_path_str}: {type(exc).__name__}: {exc}",
            file=sys.stderr, flush=True,
        )
        return None

    passed = gate_result.get("passed", False)
    findings = gate_result.get("blocking_findings", [])

    if passed:
        return gate_result  # Gate passed, return for reporting

    # Gate failed
    if mode == "shadow":
        print(
            f"[quality_gate] SHADOW FAIL: {compiled_path_str} "
            f"score={gate_result.get('score', 0)}",
            flush=True,
        )
        return gate_result  # Don't block

    if mode == "soft":
        print(
            f"[quality_gate] SOFT WARN: {compiled_path_str} "
            f"score={gate_result.get('score', 0)} findings={len(findings)}",
            file=sys.stderr, flush=True,
        )
        return gate_result  # Don't block, just warn

    # hard mode: attempt repair then re-gate
    print(
        f"[quality_gate] HARD FAIL: {compiled_path_str} "
        f"score={gate_result.get('score', 0)}, attempting repair...",
        file=sys.stderr, flush=True,
    )
    try:
        schema_req = json.dumps(
            {"required_sections": required_sections},
            ensure_ascii=False,
        )
        repair_result = llm_repair_normalize(
            draft=generated_body,
            schema_requirements=schema_req,
            raw_source_index=raw_bundle if isinstance(raw_bundle, str) else "\n".join(raw_bundle),
            quality_findings=findings,
        )
        repaired_body = repair_result.get("repaired_body", generated_body)
        # Re-run gate on repaired body
        re_gate = llm_quality_gate(
            raw_bundle=raw_bundle,
            compiled_body=repaired_body,
            route_decision=route_decision,
            required_sections=required_sections,
        )
        if re_gate.get("passed", False):
            # Repair succeeded — update generated_body via mutation indicator
            print(
                f"[quality_gate] HARD REPAIR OK: {compiled_path_str}",
                flush=True,
            )
            re_gate["_repaired_body"] = repaired_body
            return re_gate

        # Repair still fails
        write_quality_gate_failure(
            run_id=run_id,
            raw_path=raw_path_str,
            compiled_path=compiled_path_str,
            findings=re_gate.get("blocking_findings", findings),
            mode=mode,
            repaired=True,
        )
        re_gate["_blocked"] = True
        return re_gate
    except Exception as exc:
        print(
            f"[quality_gate] REPAIR FAIL: {compiled_path_str}: {type(exc).__name__}: {exc}",
            file=sys.stderr, flush=True,
        )
        write_quality_gate_failure(
            run_id=run_id,
            raw_path=raw_path_str,
            compiled_path=compiled_path_str,
            findings=findings,
            mode=mode,
            repaired=True,
        )
        gate_result["_blocked"] = True
        return gate_result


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
    *,
    record_compiled_state: Callable[..., None],
    wait_inter_file: Callable[[float], None],
):
    """Process a single raw file for compilation. Thread-safe."""
    import sys
    print(f"[compile] processing: {raw_path.name}...", flush=True)
    wait_inter_file(inter_file_delay)
    sys.stdout.flush()

    if raw_path.name == "index.md":
        print(f"[compile] SKIP: {raw_path.name} reason=index file", flush=True)
        return None

    if not raw_path.exists():
        print(f"[compile] SKIP: {raw_path.name} reason=file_not_found", flush=True)
        return None

    try:
        fm, body = load_markdown(raw_path)
        title = markdown_title(fm, body, raw_path.stem)
        if config.domain == "finance" and raw_path.name.startswith("news_data-"):
            from .stock_merge import _stock_group_key

            if not _stock_group_key(raw_path, target_root):
                print(f"[compile] SKIP: {raw_path.name} reason=legacy_news_data_blocked", flush=True)
                return None

        # Stock merge ownership guard: finance stock raw 只更新 state，不写 markdown
        if config.domain == "finance":
            _stock_merged_cp, _stock_merge_cat = _get_stock_merge_helpers()
            stock_target = _stock_merged_cp(raw_path, target_root)
            if stock_target is not None:
                if not dry_run:
                    ensure_dir(stock_target.parent)
                    with state_lock:
                        record_compiled_state(
                            compile_state,
                            raw_path=raw_path,
                            target_path=stock_target,
                            domain=config.domain,
                            category=_stock_merge_cat,
                        )
                print(
                    f"[compile] SKIP: {_wiki_relative(raw_path)} "
                    f"reason=canonical_stock_owned_by_stock_merge",
                    flush=True,
                )
                return {
                    "raw": _wiki_relative(raw_path),
                    "compiled": _wiki_relative(stock_target),
                    "category": _stock_merge_cat,
                    "skipped": True,
                    "skip_reason": "canonical_stock_owned_by_stock_merge",
                }

        resolved_category = _resolve_category(config, raw_path, source_root, title, fm, body, category)
        subcategory = _infer_subcategory(raw_path, resolved_category, title, body) if config.domain == "finance" else None

        # ── Multi-target detection (shadow mode: default off) ─────────────────
        # When enabled, attempt to identify multiple compile targets for a single raw.
        # If multi-target mode detects >1 targets, we bypass the single-target path.
        # multi_target_enabled defaults to False — existing behavior unchanged.
        multi_target_enabled = getattr(config, "multi_target_enabled", False) or os.environ.get("WIKI_COMPILE_MULTI_TARGET") == "1"
        if multi_target_enabled and config and config.domain == "finance" and body and fm:
            from .multi_target import (
                resolve_multi_targets,
                compile_to_target,
                check_compile_idempotent,
                record_compile_idempotent,
                load_idempotency,
                save_idempotency,
            )
            idempotency = load_idempotency()
            targets = resolve_multi_targets(raw_path, body, fm, config, target_root)
            if len(targets) > 1:
                print(
                    f"[compile] MULTI-TARGET: {_wiki_relative(raw_path)} "
                    f"detected {len(targets)} targets: "
                    f"{', '.join(f'{t.kind}:{t.target_path}' for t in targets)}",
                    flush=True,
                )
                results = []
                for target in targets:
                    if check_compile_idempotent(raw_path, target, idempotency):
                        print(
                            f"[compile] MULTI-TARGET SKIP (idempotent): "
                            f"{target.target_path}",
                            flush=True,
                        )
                        results.append({
                            "raw": _wiki_relative(raw_path),
                            "target": target.target_path,
                            "kind": target.kind,
                            "skipped": True,
                            "skip_reason": "idempotent",
                        })
                        continue
                    result = compile_to_target(
                        raw_path, body, target, config, target_root, dry_run=dry_run,
                    )
                    if not dry_run:
                        record_compile_idempotent(raw_path, target, idempotency)
                        # idempotency is auto-saved inside record_compile_idempotent
                    results.append(result)
                    print(
                        f"[compile] MULTI-TARGET COMPILED: {result.get('target', target.target_path)} "
                        f"kind={target.kind} "
                        f"{'ok' if 'error' not in result else result.get('error', '')}",
                        flush=True,
                    )
                return {"multi_target": True, "targets": results}
            # Fall through to existing single-target logic if 0 or 1 target
            if len(targets) == 1:
                print(
                    f"[compile] MULTI-TARGET: {_wiki_relative(raw_path)} "
                    f"only 1 target ({targets[0].kind}:{targets[0].target_path}), "
                    f"falling through to single-target path",
                    flush=True,
                )
        # ── End Multi-target ───────────────────────────────────────────────────

        # ── LLM Route (shadow mode + enabled mode) ─────────────────────────
        llm_route_result: dict[str, Any] | None = None
        shadow_mismatch: dict[str, Any] | None = None
        route_warning: str = ""
        route_pending = False

        route_shadow_active = os.environ.get("WIKI_COMPILE_LLM_ROUTE_SHADOW") == "1"
        route_enabled = get_llm_route_enabled(config)

        if route_shadow_active or route_enabled:
            from .classification import get_classification_rules
            allowed_cats = (
                getattr(config, "domain_categories", None)
                or get_classification_rules().domain_categories(config.domain)
            ) if config.domain else []
            allowed_concepts = []
            if config.domain == "finance":
                subcats = get_classification_rules().finance_subcategories()
                for cat_subcats in subcats.values():
                    allowed_concepts.extend(cat_subcats)
                # 路径C: 注入 tushare 概念名作为 LLM 可选标签
                from .normalizers import _load_tushare_sector_map
                _tushare_map = _load_tushare_sector_map()
                for concept_name, sector in _tushare_map.items():
                    if sector != "排除" and concept_name not in allowed_concepts:
                        allowed_concepts.append(concept_name)
            try:
                llm_route_result = llm_route_raw(
                    raw_path=raw_path,
                    frontmatter=fm,
                    title=title,
                    raw_excerpt=body[:2000],
                    allowed_categories=allowed_cats or [],
                    allowed_concepts=allowed_concepts,
                    stock_registry_summary="",
                )
            except Exception as route_exc:
                print(
                    f"[compile] LLM ROUTE FAIL: {_wiki_relative(raw_path)}: {type(route_exc).__name__}: {route_exc}",
                    file=sys.stderr, flush=True,
                )
                llm_route_result = None

        if route_enabled and llm_route_result is not None:
            # ── P3: LLM route enabled — apply route decision ────────────
            llm_confidence = str(llm_route_result.get("confidence", "low")).lower()

            # ── Empty route fallback: if LLM returned empty paths, log warn
            # and fall back to script route regardless of confidence level. ──
            llm_cat = llm_route_result.get("category", "")
            llm_kind = llm_route_result.get("target_kind", "")
            if not llm_cat and not llm_kind:
                print(
                    f"[compile] LLM ROUTE EMPTY: {_wiki_relative(raw_path)} "
                    f"category='' target_kind=''; falling back to script route "
                    f"{resolved_category}",
                    file=sys.stderr, flush=True,
                )
                route_warning = (
                    f"LLM returned empty route: reason={llm_route_result.get('reason', '')}"
                )
                llm_confidence = "low"  # Force low so we skip applying LLM route

            # ── Allow-list validation (pitfall 2026-06-22): LLM may hallucinate
            # a category outside the allowed set (e.g. returning a date string
            # like "2026-06-20" instead of a real classification). Without this
            # guard the hallucinated value is written directly as a directory
            # name, creating non-compliant date-named folders under compiled/.
            # Reject any category not in allow-list and fall back to script route. ──
            if llm_confidence != "low" and llm_cat and allowed_cats:
                if llm_cat not in allowed_cats:
                    print(
                        f"[compile] LLM ROUTE INVALID CATEGORY: {_wiki_relative(raw_path)} "
                        f"category={llm_cat!r} not in allow-list ({len(allowed_cats)} cats); "
                        f"falling back to script route {resolved_category}",
                        file=sys.stderr, flush=True,
                    )
                    route_warning = (
                        f"LLM returned invalid category {llm_cat!r} (not in allow-list); "
                        f"reason={llm_route_result.get('reason', '')}"
                    )
                    llm_confidence = "low"  # Force low so we skip applying LLM route
                    route_pending = True

            if llm_confidence == "high":
                # Directly adopt LLM route
                resolved_category = llm_route_result.get("category") or resolved_category
                if llm_route_result.get("subcategory"):
                    subcategory = llm_route_result.get("subcategory")
                print(
                    f"[compile] LLM ROUTE HIGH: {_wiki_relative(raw_path)} "
                    f"-> {resolved_category}/{subcategory or ''}",
                    flush=True,
                )
            elif llm_confidence == "medium":
                # Adopt but record warning
                resolved_category = llm_route_result.get("category") or resolved_category
                if llm_route_result.get("subcategory"):
                    subcategory = llm_route_result.get("subcategory")
                route_warning = (
                    f"LLM route medium confidence: reason={llm_route_result.get('reason', '')}"
                )
                print(
                    f"[compile] LLM ROUTE MEDIUM: {_wiki_relative(raw_path)} "
                    f"-> {resolved_category}/{subcategory or ''} (warning)",
                    flush=True,
                )
            else:
                # Low confidence — write to pending, don't write compiled
                route_pending = True
                write_pending_route(
                    raw_path=_wiki_relative(raw_path),
                    llm_route_result=llm_route_result,
                    script_category=resolved_category,
                    script_subcategory=subcategory,
                )
                print(
                    f"[compile] LLM ROUTE LOW: {_wiki_relative(raw_path)} "
                    f"-> pending review",
                    flush=True,
                )
        elif route_shadow_active and llm_route_result is not None:
            # ── Legacy shadow mode — just log diff ──────────────────────
            shadow_mismatch = route_shadow_diff(
                script_category=resolved_category,
                script_subcategory=subcategory,
                llm_result=llm_route_result,
            )
            if shadow_mismatch.get("diff_category") or shadow_mismatch.get("diff_subcategory"):
                print(
                    f"[compile] ROUTE SHADOW: {_wiki_relative(raw_path)}: "
                    f"script={resolved_category}/{subcategory or ''}, "
                    f"llm={llm_route_result.get('category', '')}/{llm_route_result.get('subcategory', '') or ''}",
                    flush=True,
                )
        # ── End LLM Route ──────────────────────────────────────────────────

        if route_pending:
            # Low-confidence route — skip compiled write, pending human review
            return {
                "raw": _wiki_relative(raw_path),
                "category": resolved_category,
                "subcategory": subcategory,
                "skipped": True,
                "skip_reason": "llm_route_low_confidence_pending",
                "llm_route": llm_route_result,
            }

        if _finance_category_is_pending(resolved_category):
            # ai/finance 域 pending 标记值相同（均为 "__pending__"）。此前仅 finance
            # 域在此 return 跳过，ai 域的 pending 会继续走到 _compiled_target_path 并
            # ensure_dir，导致 macwiki/ai/__pending__/ 被创建并落盘（违反"pending 不
            # 落盘"设计，见 normalizers.py:1496 注释）。此判断不再限定 domain。
            print(f"[compile] SKIP: {_wiki_relative(raw_path)} reason=category_unresolved", flush=True)
            return None
        target_path = _compiled_target_path(target_root, config.domain, resolved_category, raw_path, subcategory)
        ensure_dir(target_path.parent)

        existing_fm = {}
        existing_body = ""
        if target_path.exists():
            existing_fm, existing_body = load_markdown(target_path)

        # ── P4: Incremental compile when manifest exists ────────────────────
        manifest_path = target_path.parent / f".{target_path.stem}.manifest.json"
        existing_manifest: dict[str, Any] | None = None
        used_incremental = False
        generated = ""
        provider_used = ""
        attempts: list = []

        if existing_body and manifest_path.exists():
            try:
                existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                existing_manifest = None

        if existing_body and existing_manifest is not None:
            try:
                inc_result = llm_incremental_merge(
                    existing_body=existing_body,
                    new_raw_content=body[:6000],
                    old_manifest_summary=json.dumps(
                        {k: existing_manifest.get(k) for k in ("raw_files", "last_compiled_at")},
                        ensure_ascii=False,
                    ),
                    target_title=title,
                    target_category=resolved_category,
                )
                inc_body = inc_result.get("merged_body", "")
                if inc_body.strip():
                    generated = inc_body
                    used_incremental = True
                    provider_used = inc_result.get("provider", provider_used)
                    attempts = []  # incremental stats tracked in inc_result
                    print(
                        f"[compile] INCREMENTAL: {_wiki_relative(raw_path)} "
                        f"type={inc_result.get('merge_type', 'unknown')} "
                        f"changes={len(inc_result.get('changes_summary', []))}",
                        flush=True,
                )
            except Exception as inc_exc:
                print(
                    f"[compile] INCREMENTAL FAIL: {_wiki_relative(raw_path)}: "
                    f"{type(inc_exc).__name__}: {inc_exc}, falling back to full compile",
                    file=sys.stderr, flush=True,
                )
                used_incremental = False
        # ── End P4 Incremental ─────────────────────────────────────────────

        sources_raw = fm.get("sources", [])
        if isinstance(sources_raw, str):
            sources_raw = [sources_raw]
        sources = [s.strip() for s in sources_raw if isinstance(s, str)]
        if not sources:
            sources = [_wiki_relative(raw_path)]

        manual_notes = _manual_notes(existing_body)

        if not used_incremental:
            # Full compilation path — always inject existing compiled content
            if existing_body:
                # Inject full existing compiled page (not just 3 sections)
                existing_for_prompt = existing_body[:8000] if len(existing_body) > 8000 else existing_body
                body = (
                    f"### 已有 compiled 页面内容（必须完整保留，不可丢弃任何 section）\n"
                    f"{existing_for_prompt}\n\n"
                    f"### 新增 raw 素材（请整合到上方已有页面中，保留已有内容，追加/更新新信息）\n"
                    f"{body}"
                )

            # Single-pass compilation (was: analyze → generate two-phase)
            prompt = _build_unified_prompt(config.domain, title, resolved_category, body, sources, manual_notes, existing_body=existing_body)
            raw_stats_key = _wiki_relative(raw_path)
            generated, provider_used = call_with_fallback(
                prompt,
                max_tokens=6000,
                system_context=system_context,
                raw_path=raw_stats_key,
            )
            attempts = fallback_stats.records_for_path(raw_stats_key)
        else:
            raw_stats_key = _wiki_relative(raw_path)
            # For incremental, generated is already set above
        used_generation_fallback = False
        if not generated.strip():
            used_generation_fallback = True
            print(
                f"[compile] WARN: unified compilation failed for {raw_path.name}; "
                f"not writing compiled page; {_format_attempt_errors(attempts)}",
                file=sys.stderr, flush=True,
            )
            # ── Create concept skeleton on compile failure ──────────────
            if config.domain == "finance" and subcategory:
                _ensure_concept_skeleton_page(
                    target_path=target_path,
                    category=resolved_category,
                    concept_name=subcategory,
                    domain=config.domain,
                    dry_run=dry_run,
                )
            # ── End concept skeleton ────────────────────────────────────
            return {
                "raw": _wiki_relative(raw_path),
                "compiled": _wiki_relative(target_path),
                "category": resolved_category,
                "subcategory": subcategory,
                "error": "llm_empty_output",
                "used_fallback": used_generation_fallback,
                "llm_provider": provider_used,
                "llm_attempts": _serialize_fallback_records(attempts),
            }

        generated = _normalize_generated(title, generated)
        normalized_fm = normalize_frontmatter(
            frontmatter={**existing_fm, **fm},
            title=title, domain=config.domain, category=resolved_category,
            doc_type="compiled", generated_by="wiki_manager",
        )
        _apply_subcategory(normalized_fm, subcategory)
        normalized_fm["updated"] = today_str()
        provenance = normalized_fm.get("provenance") or {}
        if not isinstance(provenance, dict):
            provenance = {"workflow": "wiki_manager"}
        provenance.update({
            "workflow": "wiki_manager.compile",
            "final_compile": "llm",
            "final_compiler_role": "wiki_manager_llm",
            "compiled_at": now_iso(),
            "raw_file": _wiki_relative(raw_path),
            "llm_provider": provider_used or "unknown",
            "llm_attempts": _serialize_fallback_records(attempts),
        })
        normalized_fm["provenance"] = provenance
        # Manual Notes fallback: 如果 LLM 没有生成标准 section，从 Manual Notes 提取
        manual_notes = _manual_notes(existing_body)
        if "## 摘要" not in generated and manual_notes.strip() not in ("", "## Manual Notes"):
            notes_body = manual_notes.replace("## Manual Notes", "").strip()
            summary = notes_body[:200] + ("..." if len(notes_body) > 200 else "")
            generated += f"\n\n## 摘要\n\n{summary}\n\n## 关键信息\n\n{notes_body[:500]}\n\n## 来源锚点\n\n素材不足\n\n## 板块归类\n\n素材不足\n"

        generated = _enrich_compiled_body(
            generated,
            target_root=target_root,
            target_path=target_path,
            category=resolved_category,
            frontmatter=normalized_fm,
            source_infos=[{
                "raw_path": raw_path,
                "frontmatter": fm,
                "body": body,
                "title": title,
                "category": resolved_category,
                "subcategory": subcategory,
            }],
            config=config,
        )

        rendered_body = _render_generated(generated) + "\n" + _manual_notes(existing_body)
        if config.domain == "finance":
            clean_result = clean_stock_compiled_body(
                rendered_body,
                frontmatter=normalized_fm,
                compiled_root=target_root,
            )
            rendered_body = _apply_llm_cleaner_if_enabled(
                rendered_body,
                clean_result=clean_result,
                frontmatter=normalized_fm,
                config=config,
            )
        quality_report = quality_report_dict(normalized_fm, rendered_body)

        # ── LLM Quality Gate ──────────────────────────────────────────────
        qg_mode = get_quality_gate_mode(config)
        qg_result: dict[str, Any] | None = None
        if qg_mode in ("shadow", "soft", "hard"):
            try:
                qg_sections = _extract_required_sections(config.domain, resolved_category)
                qg_raw_bundle = body[:6000]  # raw source material
                qg_result = _run_quality_gate(
                    raw_bundle=qg_raw_bundle,
                    generated_body=rendered_body,
                    route_decision=llm_route_result,
                    required_sections=qg_sections,
                    mode=qg_mode,
                    run_id=compile_state.get("run_id", "") if isinstance(compile_state, dict) else "",
                    raw_path_str=_wiki_relative(raw_path),
                    compiled_path_str=_wiki_relative(target_path),
                )
                # Handle hard mode block
                if qg_result and qg_result.get("_blocked"):
                    print(
                        f"[quality_gate] HARD BLOCK: {_wiki_relative(target_path)} "
                        f"not writing compiled page",
                        file=sys.stderr, flush=True,
                    )
                    # ── Create concept skeleton on quality gate block ──
                    if config.domain == "finance" and subcategory:
                        _ensure_concept_skeleton_page(
                            target_path=target_path,
                            category=resolved_category,
                            concept_name=subcategory,
                            domain=config.domain,
                            dry_run=dry_run,
                        )
                    # ── End concept skeleton ────────────────────────────
                    return {
                        "raw": _wiki_relative(raw_path),
                        "compiled": _wiki_relative(target_path),
                        "category": resolved_category,
                        "subcategory": subcategory,
                        "error": "quality_gate_hard_blocked",
                        "quality_gate": qg_result,
                    }
                # Handle repaired body from hard mode
                if qg_result and qg_result.get("_repaired_body"):
                    rendered_body = qg_result["_repaired_body"]
            except Exception as qg_exc:
                print(
                    f"[quality_gate] ERROR: {_wiki_relative(raw_path)}: {type(qg_exc).__name__}: {qg_exc}",
                    file=sys.stderr, flush=True,
                )
        # ── End LLM Quality Gate ──────────────────────────────────────────

        content = dump_markdown(normalized_fm, rendered_body)

        size_gate_result = enforce_compiled_size(
            target_path,
            content,
            dry_run=dry_run,
            max_bytes=getattr(config, "compiled_max_bytes", None),
            strategy=_stock_size_strategy(config, target_path),
        )
        if not size_gate_result.ok:
            return {
                "raw": _wiki_relative(raw_path),
                "compiled": _wiki_relative(target_path),
                "category": resolved_category,
                "subcategory": subcategory,
                "error": f"compiled_size_gate:{size_gate_result.error}",
                "size_gate": size_gate_result.as_dict(),
            }

        if not dry_run:
            with state_lock:
                record_compiled_state(
                    compile_state, raw_path=raw_path, target_path=target_path,
                    domain=config.domain, category=resolved_category,
                )
            # ── Write per-target manifest for future incremental compiles ──
            try:
                raw_hash = _compute_body_hash(body)
                manifest = build_target_manifest(
                    target_path=_wiki_relative(target_path),
                    raw_files=sources,
                    raw_hashes={_wiki_relative(raw_path): raw_hash},
                    compiled_body_hash=_compute_body_hash(rendered_body),
                    llm_provider=provider_used or "unknown",
                    compiled_at=now_iso(),
                )
                manifest_path_write = target_path.parent / f".{target_path.stem}.manifest.json"
                manifest_path_write.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            except Exception:
                pass  # manifest is best-effort
            try:
                _append_finance_daily_compile_record(
                    config=config,
                    target_path=target_path,
                    raw_path=raw_path,
                    category=resolved_category,
                    subcategory=subcategory,
                    title=title,
                )
            except Exception:
                pass  # daily overview is best-effort

        item = {
            "raw": _wiki_relative(raw_path),
            "compiled": _wiki_relative(target_path),
            "category": resolved_category,
            "subcategory": subcategory,
            "is_new": not target_path.exists(),
            "used_fallback": used_generation_fallback,
            "llm_provider": provider_used,
            "quality": quality_report,
            "size_gate": size_gate_result.as_dict(),
        }
        if used_incremental:
            item["incremental"] = True
        if route_warning:
            item["route_warning"] = route_warning
        if qg_result is not None:
            item["quality_gate"] = qg_result
        if shadow_mismatch is not None:
            item["route_shadow"] = shadow_mismatch
        if llm_route_result is not None:
            item["llm_route"] = llm_route_result
        if not quality_report["passed"]:
            print(
                f"[compile] WARN: quality check failed for {item['compiled']} "
                f"score={quality_report['score']}",
                file=sys.stderr,
                flush=True,
            )
        print(f"[compile] SUCCESS: {item['raw']} -> {item['compiled']}", flush=True)
        return item

    except Exception as exc:
        failure = {"raw": _wiki_relative(raw_path), "error": f"{type(exc).__name__}: {exc}"}
        print(f"[compile] FAIL: {failure['raw']} error={failure['error']}", file=sys.stderr, flush=True)
        return failure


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
    *,
    record_compiled_state: Callable[..., None],
    wait_inter_file: Callable[[float], None],
    process_raw_file: Callable[..., Any] | None = None,
) -> list[dict[str, Any] | None]:
    """Compile a batch of related raw files in one LLM call."""
    process_raw_file_fn = process_raw_file
    if process_raw_file_fn is None:
        def process_raw_file_fn(*args: Any, **kwargs: Any) -> Any:
            return _process_raw_file(
                *args,
                **kwargs,
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

    if not raw_paths:
        return []

    if inter_file_delay > 0:
        time.sleep(inter_file_delay)

    # Load all files first
    file_data = []
    for raw_path in raw_paths:
        try:
            fm, body = load_markdown(raw_path)
        except Exception:
            return [{"raw": _wiki_relative(rp), "error": "failed_to_load"} for rp in raw_paths]

        title = markdown_title(fm, body, raw_path.stem)
        resolved_category = _resolve_category(config, raw_path, source_root, title, fm, body, category)
        if _finance_category_is_pending(resolved_category):
            file_data.append({
                "raw_path": raw_path,
                "skip_reason": "category_unresolved",
            })
            continue

        # Stock merge ownership guard (batch path): finance stock raw 只更新 state
        if config.domain == "finance":
            _stock_merged_cp, _stock_merge_cat = _get_stock_merge_helpers()
            stock_target = _stock_merged_cp(raw_path, target_root)
            if stock_target is not None:
                if not dry_run:
                    ensure_dir(stock_target.parent)
                    with state_lock:
                        record_compiled_state(
                            compile_state,
                            raw_path=raw_path,
                            target_path=stock_target,
                            domain=config.domain,
                            category=_stock_merge_cat,
                        )
                print(
                    f"[compile] SKIP: {_wiki_relative(raw_path)} "
                    f"reason=canonical_stock_owned_by_stock_merge",
                    flush=True,
                )
                file_data.append({
                    "raw_path": raw_path,
                    "skip_reason": "canonical_stock_owned_by_stock_merge",
                    "stock_target": stock_target,
                    "stock_category": _stock_merge_cat,
                })
                continue

        subcategory = _infer_subcategory(raw_path, resolved_category, title, body) if config.domain == "finance" else None

        sources_raw = fm.get("sources", [])
        if isinstance(sources_raw, str):
            sources_raw = [sources_raw]
        sources = [s.strip() for s in sources_raw if isinstance(s, str)]
        if not sources:
            sources = [_wiki_relative(raw_path)]

        manual_notes = _manual_notes("")

        # Read existing compiled body for batch compilation (read-then-compile)
        existing_compiled_body = ""
        target_path_preview = _compiled_target_path(target_root, config.domain, resolved_category, raw_path, subcategory)
        if target_path_preview.exists():
            try:
                _, existing_compiled_body = load_markdown(target_path_preview)
            except Exception:
                pass

        file_data.append({
            "raw_path": raw_path,
            "title": title,
            "category": resolved_category,
            "subcategory": subcategory,
            "sources": json.dumps(sources, ensure_ascii=False),
            "raw_body": body,
            "manual_notes": manual_notes,
            "existing_fm": fm,
            "existing_compiled_body": existing_compiled_body,
        })

    # Handle skipped items (finance_category_unresolved + stock ownership guard)
    if any(f.get("skip_reason") for f in file_data):
        results = []
        for f in file_data:
            skip_reason = f.get("skip_reason")
            if skip_reason == "canonical_stock_owned_by_stock_merge":
                # Stock ownership guard: return skipped result with state recorded
                results.append({
                    "raw": _wiki_relative(f["raw_path"]),
                    "compiled": _wiki_relative(f["stock_target"]),
                    "category": f["stock_category"],
                    "skipped": True,
                    "skip_reason": "canonical_stock_owned_by_stock_merge",
                })
                continue
            if skip_reason:
                print(f"[compile] SKIP: {_wiki_relative(f['raw_path'])} reason={skip_reason}", flush=True)
                results.append(None)
                continue
            results.append(process_raw_file_fn(
                f["raw_path"], config, source_root, target_root, category,
                compile_state, state_lock, dry_run, 0,
                system_context,
            ))
        return results

    if config.domain == "finance" and any(f.get("subcategory") for f in file_data):
        results = []
        for f in file_data:
            results.append(process_raw_file_fn(
                f["raw_path"], config, source_root, target_root, category,
                compile_state, state_lock, dry_run, 0,
                system_context,
            ))
        return results

    if len(file_data) == 1:
        # Single file — fall back to individual compilation
        f = file_data[0]
        return [process_raw_file_fn(
            f["raw_path"], config, source_root, target_root, category,
            compile_state, state_lock, dry_run, 0 if dry_run else inter_file_delay,
            system_context,
        )]

    # Batch compile
    prompt = _build_batch_prompt(config.domain, file_data)
    batch_stats_key = ",".join(_wiki_relative(f["raw_path"]) for f in file_data)
    generated, provider_used = call_with_fallback(
        prompt,
        max_tokens=len(file_data) * 6000,
        system_context=system_context,
        raw_path=batch_stats_key,
    )
    attempts = fallback_stats.records_for_path(batch_stats_key)

    if not generated.strip():
        # Batch failed — fall back to individual
        results = []
        for f in file_data:
            results.append(process_raw_file_fn(
                f["raw_path"], config, source_root, target_root, category,
                compile_state, state_lock, dry_run, 0,
                system_context,
            ))
        return results

    pages = _parse_batch_result(generated, len(file_data))

    results = []
    for f, parsed_page in zip(file_data, pages):
        # Write-phase stock ownership guard: double-check before writing
        if config.domain == "finance":
            _stock_merged_cp2, _stock_merge_cat2 = _get_stock_merge_helpers()
            _stock_target2 = _stock_merged_cp2(f["raw_path"], target_root)
            if _stock_target2 is not None:
                if not dry_run:
                    ensure_dir(_stock_target2.parent)
                    with state_lock:
                        record_compiled_state(
                            compile_state,
                            raw_path=f["raw_path"],
                            target_path=_stock_target2,
                            domain=config.domain,
                            category=_stock_merge_cat2,
                        )
                results.append({
                    "raw": _wiki_relative(f["raw_path"]),
                    "compiled": _wiki_relative(_stock_target2),
                    "category": _stock_merge_cat2,
                    "skipped": True,
                    "skip_reason": "canonical_stock_owned_by_stock_merge",
                })
                continue

        page = parsed_page.get("content", "")
        batch_fail_reason = parsed_page.get("batch_fail_reason")
        normalized = _normalize_generated(f["title"], page)
        if not normalized.strip():
            # Empty or invalid page — fall back to individual compilation.
            fallback_result = process_raw_file_fn(
                f["raw_path"], config, source_root, target_root, category,
                compile_state, state_lock, dry_run, 0,
                system_context,
            )
            if isinstance(fallback_result, dict):
                fallback_result["used_fallback"] = True
                fallback_result["batch"] = True
                fallback_result["batch_fail_reason"] = batch_fail_reason or "empty_batch_page"
            results.append(fallback_result)
            continue

        # Write compiled page (same logic as _process_raw_file)
        raw_path = f["raw_path"]
        target_path = _compiled_target_path(target_root, config.domain, f["category"], raw_path, f.get("subcategory"))
        target_path.parent.mkdir(parents=True, exist_ok=True)

        existing_fm = f["existing_fm"]
        existing_body_raw = ""
        if target_path.exists():
            _, existing_body_raw = load_markdown(target_path)

        normalized_fm = normalize_frontmatter(
            frontmatter={**existing_fm, **(f["existing_fm"])},
            title=f["title"], domain=config.domain, category=f["category"],
            doc_type="compiled", generated_by="wiki_manager",
        )
        _apply_subcategory(normalized_fm, f.get("subcategory"))
        normalized_fm["updated"] = today_str()
        provenance = normalized_fm.get("provenance") or {}
        if not isinstance(provenance, dict):
            provenance = {"workflow": "wiki_manager"}
        provenance.update({
            "workflow": "wiki_manager.compile_batch",
            "final_compile": "llm",
            "final_compiler_role": "wiki_manager_llm",
            "compiled_at": now_iso(),
            "raw_file": _wiki_relative(raw_path),
            "llm_provider": provider_used or "unknown",
            "llm_attempts": _serialize_fallback_records(attempts),
        })
        normalized_fm["provenance"] = provenance

        normalized = _enrich_compiled_body(
            normalized,
            target_root=target_root,
            target_path=target_path,
            category=f["category"],
            frontmatter=normalized_fm,
            source_infos=[{
                "raw_path": raw_path,
                "frontmatter": f["existing_fm"],
                "body": f["raw_body"],
                "title": f["title"],
                "category": f["category"],
                "subcategory": f.get("subcategory"),
            }],
            config=config,
        )

        rendered_body = _render_generated(normalized) + "\n" + _manual_notes("")
        if config.domain == "finance":
            clean_result = clean_stock_compiled_body(
                rendered_body,
                frontmatter=normalized_fm,
                compiled_root=target_root,
            )
            rendered_body = _apply_llm_cleaner_if_enabled(
                rendered_body,
                clean_result=clean_result,
                frontmatter=normalized_fm,
                config=config,
            )
        quality_report = quality_report_dict(normalized_fm, rendered_body)
        content = dump_markdown(normalized_fm, rendered_body)
        size_gate_result = enforce_compiled_size(
            target_path,
            content,
            dry_run=dry_run,
            max_bytes=getattr(config, "compiled_max_bytes", None),
            strategy=_stock_size_strategy(config, target_path),
        )
        if not size_gate_result.ok:
            results.append({
                "raw": _wiki_relative(raw_path),
                "compiled": _wiki_relative(target_path),
                "category": f["category"],
                "subcategory": f.get("subcategory"),
                "error": f"compiled_size_gate:{size_gate_result.error}",
                "size_gate": size_gate_result.as_dict(),
            })
            continue

        if not dry_run:
            with state_lock:
                record_compiled_state(compile_state, raw_path=raw_path, target_path=target_path, domain=config.domain, category=f["category"])

        if not quality_report["passed"]:
            print(
                f"[compile] WARN: quality check failed for {_wiki_relative(target_path)} "
                f"score={quality_report['score']}",
                flush=True,
            )

        results.append({
            "raw": _wiki_relative(raw_path),
            "compiled": _wiki_relative(target_path),
            "category": f["category"],
            "subcategory": f.get("subcategory"),
            "used_fallback": False,
            "batch": True,
            "batch_parser": parsed_page.get("parser"),
            "llm_provider": provider_used,
            "quality": quality_report,
            "size_gate": size_gate_result.as_dict(),
        })

    return results
