from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

# ASCII control chars (0x00-0x1F) that are NOT valid inside JSON strings
# unless properly escaped.  We strip everything except tab (0x09), LF (0x0A),
# and CR (0x0D) which are structural whitespace in JSON and handled by the
# parser itself.  This prevents "Invalid control character" parse failures
# caused by LLM output containing raw control bytes inside string values.
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

from .llm_adapter import call_with_fallback, fallback_stats

LOGGER = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts" / "stages"


def _load_stage_prompt(name: str) -> str:
    """Load a stage prompt from prompts/stages/<name>.md."""
    path = _PROMPTS_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"Stage prompt not found: {path}")
    return path.read_text(encoding="utf-8")


_FENCED_JSON_RE = re.compile(
    r"(?P<fence>`{3,}|~{3,})\s*(?:json)?\s*\n?(?P<body>.*?)(?P=fence)",
    flags=re.DOTALL | re.IGNORECASE,
)
_JSON_START_RE = re.compile(r"[\{\[]")


def _render_stage_prompt(template: str, **values: Any) -> str:
    """Render only explicit stage placeholders without interpreting JSON schema braces.

    Stage prompt files include example JSON objects.  Python str.format() treats
    those literal braces as replacement fields and raises KeyError values like
    '\n  "target_kind"'.  These templates only use simple `{name}` placeholders,
    so do direct token replacement and leave all other braces untouched.
    """
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", str(value))
    return rendered


def _json_decode_from_first_value(text: str) -> Any:
    """Decode the first JSON object/array embedded in text."""
    decoder = json.JSONDecoder()
    last_error: json.JSONDecodeError | None = None
    for match in _JSON_START_RE.finditer(text):
        candidate = text[match.start():].lstrip()
        try:
            value, _ = decoder.raw_decode(candidate)
            return value
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
    if last_error is not None:
        raise last_error
    raise json.JSONDecodeError("no JSON object or array found", text, 0)


def _strip_control_characters(text: str) -> str:
    """Remove illegal control characters that break JSON strict parsing.

    Keeps tab (0x09), LF (0x0A), CR (0x0D) which are valid JSON whitespace.
    """
    return _CONTROL_CHAR_RE.sub("", text)


def _ensure_dict(parsed: Any) -> dict[str, Any]:
    """Normalise a parsed JSON value to a dict.

    LLMs occasionally return a JSON *array* wrapping a single object, e.g.
    ``[{...}]`` instead of ``{...}``.  When the caller expects a dict this
    causes ``AttributeError: 'list' object has no attribute 'get'``.
    This helper unwraps such arrays and raises a clear error for truly
    unexpected types.
    """
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict):
                return item
        raise ValueError(
            f"stage_json_unwrap_failed: JSON array contains no dict element "
            f"(length={len(parsed)}, types={[type(x).__name__ for x in parsed[:3]]})"
        )
    raise ValueError(
        f"stage_json_unwrap_failed: expected dict, got {type(parsed).__name__}"
    )


def _repair_json_substring(text: str) -> Any:
    """Attempt to repair and parse JSON by extracting balanced-brace substrings.

    This is the last-resort fallback when normal parsing fails. It scans for
    the largest balanced ``{...}`` or ``[...]`` substring and attempts to
    parse it, trying progressively smaller matches.

    Handles cases where LLM output includes:
    - Unbalanced wrapping text around valid JSON
    - Multiple JSON objects (returns the first valid one)
    - Truncated or partially corrupted JSON
    """
    # Try extracting balanced braces
    for opener, closer in [("{", "}"), ("[", "]")]:
        depth = 0
        start = -1
        for i, ch in enumerate(text):
            if ch == opener:
                if depth == 0:
                    start = i
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0 and start >= 0:
                    candidate = text[start:i + 1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        continue
                    finally:
                        start = -1
    raise json.JSONDecodeError("no valid JSON substring found", text, 0)


def _parse_json_response(raw: str) -> Any:
    """Parse JSON from LLM response with robust markdown/noisy-text handling.

    Handles fully fenced JSON, fenced JSON embedded after thinking text,
    leading/trailing whitespace, prose before the JSON, and prose after it.
    Existing callers keep their own fallback behavior when parsing fails.

    Strips illegal control characters before parsing to avoid
    ``Invalid control character`` errors from LLM output.

    Multi-layer fallback strategy:
    1. Direct ``json.loads``
    2. ``_json_decode_from_first_value`` (JSONDecoder.raw_decode for trailing text)
    3. ``_repair_json_substring`` (balanced-brace extraction)
    """
    text = raw.strip()
    if not text:
        raise ValueError("stage_json_parse_failed: empty response")

    # Remove control characters that are illegal inside JSON strings.
    text = _strip_control_characters(text)

    candidates = [text]

    # Prefer a markdown code-fenced JSON block when the model wraps the answer.
    for fence_match in _FENCED_JSON_RE.finditer(text):
        fenced_body = _strip_control_characters(fence_match.group("body").strip())
        if fenced_body:
            candidates.insert(0, fenced_body)

    errors: list[str] = []
    for candidate in candidates:
        # Layer 1: Direct parse
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as exc:
            errors.append(f"direct: {exc}")

        # Layer 2: Extract first JSON value ignoring trailing text
        try:
            return _json_decode_from_first_value(candidate)
        except json.JSONDecodeError as exc:
            errors.append(f"first_value: {exc}")

        # Layer 3: Balanced-brace substring extraction (last resort)
        try:
            return _repair_json_substring(candidate)
        except json.JSONDecodeError as exc:
            errors.append(f"substring: {exc}")

    raise ValueError("stage_json_parse_failed: " + "; ".join(errors[-3:]))


def _safe_str(val: Any) -> str:
    return str(val).strip() if val is not None else ""


def _format_json_list(items: list[str]) -> str:
    return "[" + ", ".join(repr(item) for item in items) + "]"


# ── Route Stage ────────────────────────────────────────────────────────────

def llm_route_raw(
    raw_path: str | Path,
    frontmatter: dict[str, Any],
    title: str,
    raw_excerpt: str,
    allowed_categories: list[str],
    allowed_concepts: list[str],
    stock_registry_summary: str = "",
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Route a raw file to its target category/subcategory/stock_targets.

    Returns dict with keys:
        target_kind, category, subcategory, stock_targets,
        confidence, evidence_quotes, reason, needs_human_review,
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("route")
    allowed_cats_str = _format_json_list(allowed_categories)
    allowed_concepts_str = _format_json_list(allowed_concepts)

    prompt_text = _render_stage_prompt(prompt_template,
        title=title,
        raw_excerpt=raw_excerpt[:2000],
        allowed_categories=allowed_cats_str,
        allowed_concepts=allowed_concepts_str,
        stock_registry_summary=stock_registry_summary or "无",
    )

    raw_stats_key = str(raw_path) if isinstance(raw_path, Path) else raw_path
    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=2000,
        temperature=0.1,
        raw_path=raw_stats_key,
        route="basic_compile",
    )
    attempts = fallback_stats.records_for_path(raw_stats_key)

    result: dict[str, Any] = {}
    if generated.strip():
        try:
            parsed = _ensure_dict(_parse_json_response(generated))
            result = {
                "target_kind": _safe_str(parsed.get("target_kind")),
                "category": _safe_str(parsed.get("category")),
                "subcategory": _safe_str(parsed.get("subcategory")) or None,
                "stock_targets": parsed.get("stock_targets", []) or [],
                "confidence": _safe_str(parsed.get("confidence")),
                "evidence_quotes": parsed.get("evidence_quotes", []) or [],
                "reason": _safe_str(parsed.get("reason")),
                "needs_human_review": bool(parsed.get("needs_human_review", False)),
            }

            # ── Empty path detection: if LLM returned empty category/target_kind,
            # mark low confidence so callers fall back to script route. ──
            if not result["category"] and not result["target_kind"]:
                LOGGER.warning(
                    "llm_route_raw: empty category AND target_kind for %s; "
                    "marking low confidence for script fallback",
                    raw_stats_key,
                )
                result["confidence"] = "low"
                result["reason"] = (
                    f"llm_empty_route: {result.get('reason', '') or 'empty category+target_kind'}"
                )
                result["needs_human_review"] = True
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_route_raw: parse failed for %s: %s", raw_stats_key, exc)
            result = {
                "target_kind": "",
                "category": "",
                "subcategory": None,
                "stock_targets": [],
                "confidence": "low",
                "evidence_quotes": [],
                "reason": f"llm_parse_error: {exc}",
                "needs_human_review": True,
            }
    else:
        result = {
            "target_kind": "",
            "category": "",
            "subcategory": None,
            "stock_targets": [],
            "confidence": "low",
            "evidence_quotes": [],
            "reason": "llm_empty_output",
            "needs_human_review": True,
        }

    # Add metadata
    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)
    result["model"] = getattr(attempts[0], "model", "") if attempts else ""
    result["provider"] = provider_used or ""
    result["tokens"] = {"in": tokens_in, "out": tokens_out}
    return result


# ── Quality Gate Stage ─────────────────────────────────────────────────────

def llm_quality_gate(
    raw_bundle: str | list[str],
    compiled_body: str,
    route_decision: dict[str, Any] | None = None,
    required_sections: list[str] | None = None,
) -> dict[str, Any]:
    """Run semantic quality gate on a compiled page.

    Returns dict with keys:
        passed, score, blocking_findings,
        category_correct, source_coverage, hallucination_risk,
        stock_pollution, repair_prompt,
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("quality_gate")

    raw_bundle_str: str
    if isinstance(raw_bundle, list):
        raw_bundle_str = "\n\n---\n\n".join(
            f"[S{i+1}] {item}" for i, item in enumerate(raw_bundle)
        )
    else:
        raw_bundle_str = raw_bundle

    route_str = json.dumps(route_decision, ensure_ascii=False, indent=2) if route_decision else "{}"
    req_sections_str = _format_json_list(required_sections or [
        "摘要", "关键信息", "来源锚点", "板块归类"
    ])

    prompt_text = _render_stage_prompt(prompt_template,
        raw_bundle=raw_bundle_str[:6000],
        compiled_body=compiled_body[:8000],
        route_decision=route_str[:2000],
        required_sections=req_sections_str,
    )

    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=2000,
        temperature=0.1,
        raw_path="quality_gate",
        route="final_compile",
    )
    attempts = fallback_stats.records_for_path("quality_gate")

    result: dict[str, Any] = {}
    if generated.strip():
        try:
            parsed = _ensure_dict(_parse_json_response(generated))
            result = {
                "passed": bool(parsed.get("passed", False)),
                "score": int(parsed.get("score", 0)),
                "blocking_findings": parsed.get("blocking_findings", []) or [],
                "category_correct": bool(parsed.get("category_correct", False)),
                "source_coverage": _safe_str(parsed.get("source_coverage", "low")),
                "hallucination_risk": _safe_str(parsed.get("hallucination_risk", "medium")),
                "stock_pollution": _safe_str(parsed.get("stock_pollution", "none")),
                "repair_prompt": _safe_str(parsed.get("repair_prompt", "")),
            }
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_quality_gate: parse failed: %s", exc)
            result = {
                "passed": False,
                "score": 0,
                "blocking_findings": [{
                    "code": "quality_gate_parse_error",
                    "severity": "critical",
                    "evidence": str(exc),
                    "repair_instruction": "",
                }],
                "category_correct": False,
                "source_coverage": "low",
                "hallucination_risk": "high",
                "stock_pollution": "suspected",
                "repair_prompt": "",
            }
    else:
        result = {
            "passed": False,
            "score": 0,
            "blocking_findings": [],
            "category_correct": False,
            "source_coverage": "low",
            "hallucination_risk": "high",
            "stock_pollution": "suspected",
            "repair_prompt": "",
        }

    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)
    result["model"] = getattr(attempts[0], "model", "") if attempts else ""
    result["provider"] = provider_used or ""
    result["tokens"] = {"in": tokens_in, "out": tokens_out}
    return result


# ── Repair/Normalize Stage ─────────────────────────────────────────────────

def llm_repair_normalize(
    draft: str,
    schema_requirements: str,
    raw_source_index: str,
    quality_findings: dict[str, Any] | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Repair and normalize a compiled draft based on quality findings.

    Returns dict with keys:
        repaired_body, changes_summary, deleted_spans,
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("repair_normalize")

    findings_str = json.dumps(
        quality_findings, ensure_ascii=False, indent=2
    ) if quality_findings else "[]"

    prompt_text = _render_stage_prompt(prompt_template,
        draft=draft[:8000],
        schema_requirements=schema_requirements[:2000],
        raw_source_index=raw_source_index[:4000],
        quality_findings=findings_str[:2000],
    )

    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=6000,
        temperature=0.1,
        raw_path="repair_normalize",
        route="basic_compile",
    )
    attempts = fallback_stats.records_for_path("repair_normalize")

    # Split output: markdown body before marker, changes JSON after marker
    repaired_body = generated.strip()
    changes_summary: dict[str, Any] = {"changes": []}
    deleted_spans: list[str] = []

    if "---BEGIN CHANGES---" in repaired_body:
        parts = repaired_body.split("---BEGIN CHANGES---", 1)
        repaired_body = parts[0].strip()
        changes_raw = parts[1].strip()
        try:
            changes_parsed = _parse_json_response(changes_raw)
            if isinstance(changes_parsed, dict):
                changes_summary = changes_parsed
                deleted_spans = changes_parsed.get("deleted_spans", []) or []
            elif isinstance(changes_parsed, list):
                changes_summary = {"changes": changes_parsed}
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_repair_normalize: changes parse failed: %s", exc)

    if not repaired_body:
        repaired_body = draft

    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)

    return {
        "repaired_body": repaired_body,
        "changes_summary": changes_summary,
        "deleted_spans": deleted_spans,
        "model": getattr(attempts[0], "model", "") if attempts else "",
        "provider": provider_used or "",
        "tokens": {"in": tokens_in, "out": tokens_out},
    }


# ── Route Result Unification ────────────────────────────────────────────────

def make_route_result(
    *,
    category: str,
    subcategory: str | None = None,
    target_kind: str = "",
    stock_targets: list[dict[str, Any]] | None = None,
    confidence: str = "low",
    evidence_quotes: list[str] | None = None,
    reason: str = "",
    source: str = "script",
) -> dict[str, Any]:
    """Create a unified route result dict used by batch.py, stock_merge.py, source_graph.py.

    `source` is either "script" or "llm".
    """
    return {
        "category": category,
        "subcategory": subcategory,
        "target_kind": target_kind,
        "stock_targets": stock_targets or [],
        "confidence": confidence,
        "evidence_quotes": evidence_quotes or [],
        "reason": reason,
        "source": source,
    }


# ── Per-target Manifest ─────────────────────────────────────────────────────

def build_target_manifest(
    target_path: str,
    raw_files: list[str],
    raw_hashes: dict[str, str],
    compiled_body_hash: str,
    llm_provider: str,
    compiled_at: str,
) -> dict[str, Any]:
    """Build a per-target compile manifest for incremental merge tracking."""
    return {
        "target_path": target_path,
        "raw_files": raw_files,
        "raw_hashes": raw_hashes,
        "last_compiled_at": compiled_at,
        "llm_provider": llm_provider,
        "compiled_body_hash": compiled_body_hash,
    }


def _compute_body_hash(body: str) -> str:
    """Compute a SHA-256 hash of a compiled body."""
    import hashlib
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# ── Placeholder Stages ─────────────────────────────────────────────────────

def llm_compile_page(
    *args: Any,
    **kwargs: Any,
) -> dict[str, Any]:
    """Compile a raw source into a full compiled page.

    Not yet implemented — placeholder.
    """
    raise NotImplementedError("llm_compile_page is not yet implemented")


def llm_incremental_merge(
    *,
    existing_body: str,
    new_raw_content: str,
    old_manifest_summary: str = "",
    target_title: str = "",
    target_category: str = "",
    required_sections: list[str] | None = None,
) -> dict[str, Any]:
    """Incrementally merge new raw content into an existing compiled page.

    Analyzes which old conclusions to keep, which to add, which conflict,
    and which are stale. Outputs either a complete new body or section patches.

    Returns dict with keys:
        merged_body, merge_type (full_body|section_patches),
        changes_summary (list of {action, section, detail}),
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("incremental_merge")

    req_sections = required_sections or ["摘要", "关键信息", "来源锚点", "板块归类"]
    req_sections_str = _format_json_list(req_sections)

    prompt_text = _render_stage_prompt(prompt_template,
        existing_body=existing_body[:8000],
        new_raw_content=new_raw_content[:6000],
        old_manifest_summary=old_manifest_summary[:2000] or "无",
        target_title=target_title or "未命名页面",
        target_category=target_category or "未分类",
        required_sections=req_sections_str,
    )

    raw_stats_key = f"incremental_merge:{target_title}"
    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=8000,
        temperature=0.1,
        raw_path=raw_stats_key,
        route="basic_compile",
    )
    attempts = fallback_stats.records_for_path(raw_stats_key)

    merged_body = existing_body  # fallback to existing
    merge_type = "full_body"
    changes_summary: list[dict[str, str]] = []

    if generated.strip():
        # Try to parse as JSON (section patches)
        try:
            parsed = _parse_json_response(generated)
            if isinstance(parsed, dict):
                if "merged_body" in parsed:
                    # Full body replacement
                    merged_body = str(parsed["merged_body"])
                    merge_type = "full_body"
                    changes_summary = parsed.get("changes", [])
                elif "patches" in parsed:
                    # Section patches — apply them to existing body
                    merge_type = "section_patches"
                    changes_summary = parsed.get("changes", [])
                    merged_body = _apply_section_patches(existing_body, parsed["patches"])
                else:
                    # Treat entire parsed output as changes summary, body from top-level
                    merged_body = str(parsed.get("body", generated))
                    changes_summary = parsed.get("changes", [])
        except (ValueError, json.JSONDecodeError):
            # Not JSON — treat as full markdown body replacement
            merged_body = generated.strip()
            merge_type = "full_body"
            changes_summary = [{"action": "full_rewrite", "section": "all", "detail": "LLM output not JSON; treated as full body"}]

    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)

    return {
        "merged_body": merged_body,
        "merge_type": merge_type,
        "changes_summary": changes_summary,
        "model": getattr(attempts[0], "model", "") if attempts else "",
        "provider": provider_used or "",
        "tokens": {"in": tokens_in, "out": tokens_out},
    }


def _apply_section_patches(body: str, patches: list[dict[str, Any]]) -> str:
    """Apply section-level patches to an existing compiled body.

    Each patch has: action (replace|prepend|append|delete), section (heading), content.
    """
    import re as _re

    lines = body.split("\n")
    section_ranges: list[tuple[str, int, int]] = []
    current_heading = "(header)"
    section_start = 0

    for i, line in enumerate(lines):
        heading_match = _re.match(r"^#{1,3}\s+(.+)$", line)
        if heading_match:
            if i > section_start:
                section_ranges.append((current_heading, section_start, i))
            current_heading = heading_match.group(1).strip()
            section_start = i
    # Final section
    section_ranges.append((current_heading, section_start, len(lines)))

    result_lines = list(lines)  # copy

    for patch in patches:
        action = str(patch.get("action", "")).lower()
        section_name = str(patch.get("section", "")).strip()
        content = str(patch.get("content", ""))

        # Find matching section
        matching_indices = [
            idx for idx, (heading, _, _) in enumerate(section_ranges)
            if section_name.lower() in heading.lower() or heading.lower() in section_name.lower()
        ]

        if not matching_indices:
            # No matching section — append new section at end
            if action in ("replace", "append", "prepend"):
                result_lines.append(f"\n## {section_name}\n\n{content}")
            continue

        match_idx = matching_indices[0]
        _, sec_start, sec_end = section_ranges[match_idx]

        if action == "replace":
            # Replace section content (keep heading line)
            heading_line = result_lines[sec_start]
            result_lines[sec_start:sec_end] = [heading_line, "", content]
        elif action == "prepend":
            # Insert content after heading
            insert_pos = sec_start + 1
            result_lines[insert_pos:insert_pos] = ["", content]
        elif action == "append":
            # Insert content before next section
            result_lines[sec_end:sec_end] = ["", content]
        elif action == "delete":
            # Delete section content (keep heading, replace with placeholder)
            heading_line = result_lines[sec_start]
            result_lines[sec_start:sec_end] = [heading_line, "", "（已删除）"]

    return "\n".join(result_lines)


def llm_enrich_links(
    *,
    compiled_body: str,
    candidate_sources: list[dict[str, Any]],
    candidate_related_pages: list[dict[str, Any]],
    raw_dates: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Enrich a compiled body with LLM-generated source anchors, timeline, related links, conflict notes.

    Uses a prompt template that asks the LLM to select only relevant sources/timelines
    and provide relationship descriptions for cross-links.

    Returns dict with keys:
        source_anchors, timeline, related_links, conflicts,
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("enrich_links")
    candidate_sources_str = json.dumps(candidate_sources, ensure_ascii=False, indent=2)
    candidate_related_str = json.dumps(candidate_related_pages, ensure_ascii=False, indent=2)
    raw_dates_str = json.dumps(raw_dates or [], ensure_ascii=False, indent=2)

    prompt_text = _render_stage_prompt(prompt_template,
        compiled_body=compiled_body[:8000],
        candidate_sources=candidate_sources_str[:4000],
        candidate_related_pages=candidate_related_str[:4000],
        raw_dates=raw_dates_str[:2000],
    )

    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=3000,
        temperature=0.1,
        raw_path="enrich_links",
        route="basic_compile",
    )
    attempts = fallback_stats.records_for_path("enrich_links")

    result: dict[str, Any] = {
        "source_anchors": [],
        "timeline": [],
        "related_links": [],
        "conflicts": [],
    }

    if generated.strip():
        try:
            parsed = _ensure_dict(_parse_json_response(generated))
            result = {
                "source_anchors": parsed.get("source_anchors", []) or [],
                "timeline": parsed.get("timeline", []) or [],
                "related_links": parsed.get("related_links", []) or [],
                "conflicts": parsed.get("conflicts", []) or [],
            }
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_enrich_links: parse failed: %s", exc)

    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)
    result["model"] = getattr(attempts[0], "model", "") if attempts else ""
    result["provider"] = provider_used or ""
    result["tokens"] = {"in": tokens_in, "out": tokens_out}
    return result


def llm_thesis_check(
    *,
    stock_code: str,
    old_thesis: str,
    new_raw_content: str,
    compiled_body: str,
) -> dict[str, Any]:
    """Check thesis contradictions using LLM instead of keyword heuristics.

    Uses a prompt template that compares old thesis statements against new raw
    content to detect contradictions, new risks, triggered exit conditions,
    and suggested thesis updates.

    Returns dict with keys:
        contradictions, new_risks, exit_conditions_triggered, thesis_updates,
        model, provider, tokens
    """
    prompt_template = _load_stage_prompt("thesis_check")

    prompt_text = _render_stage_prompt(prompt_template,
        old_thesis=old_thesis[:4000],
        new_raw_content=new_raw_content[:6000],
        compiled_body=compiled_body[:8000],
    )

    raw_stats_key = f"thesis_check:{stock_code}"
    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=3000,
        temperature=0.1,
        raw_path=raw_stats_key,
        route="final_compile",
    )
    attempts = fallback_stats.records_for_path(raw_stats_key)

    result: dict[str, Any] = {
        "contradictions": [],
        "new_risks": [],
        "exit_conditions_triggered": [],
        "thesis_updates": [],
    }

    if generated.strip():
        try:
            parsed = _ensure_dict(_parse_json_response(generated))
            result = {
                "contradictions": parsed.get("contradictions", []) or [],
                "new_risks": parsed.get("new_risks", []) or [],
                "exit_conditions_triggered": parsed.get("exit_conditions_triggered", []) or [],
                "thesis_updates": parsed.get("thesis_updates", []) or [],
            }
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_thesis_check: parse failed for %s: %s", stock_code, exc)

    tokens_in = sum(getattr(a, "tokens_in", 0) for a in attempts)
    tokens_out = sum(getattr(a, "tokens_out", 0) for a in attempts)
    result["model"] = getattr(attempts[0], "model", "") if attempts else ""
    result["provider"] = provider_used or ""
    result["tokens"] = {"in": tokens_in, "out": tokens_out}
    return result


# ── Stock Pollution Judge ───────────────────────────────────────────────────

def llm_stock_pollution_judge(
    target_stock_code: str,
    target_stock_name: str,
    body_snippets: list[dict[str, str]],
    candidate_offenders: list[str] | None = None,
) -> list[dict[str, Any]]:
    """LLM judgment on whether body snippets contain cross-stock pollution.

    Each snippet is evaluated against the target stock code/name and the list
    of candidate offender stocks. The LLM distinguishes:
    - keep: legitimate peer/industry comparison
    - remove: unrelated other-stock content
    - rewrite: ambiguous reference that needs clarification

    Returns a list of dicts:
        [{"snippet_idx": int, "action": "keep|remove|rewrite", "reason": "..."}]
    """
    prompt_template = _load_stage_prompt("stock_pollution_judge")

    body_snippets_str = json.dumps(body_snippets, ensure_ascii=False, indent=2)
    candidate_offenders_str = json.dumps(candidate_offenders or [], ensure_ascii=False)

    prompt_text = _render_stage_prompt(prompt_template,
        target_stock_code=target_stock_code,
        target_stock_name=target_stock_name,
        body_snippets=body_snippets_str[:6000],
        candidate_offenders=candidate_offenders_str[:2000],
    )

    raw_stats_key = f"stock_pollution_judge:{target_stock_code}"
    generated, provider_used = call_with_fallback(
        prompt_text,
        max_tokens=3000,
        temperature=0.1,
        raw_path=raw_stats_key,
        route="final_compile",
    )
    attempts = fallback_stats.records_for_path(raw_stats_key)

    result: list[dict[str, Any]] = []

    if generated.strip():
        try:
            parsed_list = _parse_json_response(generated)
            if isinstance(parsed_list, list):
                for item in parsed_list:
                    if isinstance(item, dict) and "snippet_idx" in item and "action" in item:
                        result.append({
                            "snippet_idx": int(item.get("snippet_idx", 0)),
                            "action": str(item.get("action", "keep")),
                            "reason": str(item.get("reason", "")),
                        })
            elif isinstance(parsed_list, dict) and "judgments" in parsed_list:
                for item in parsed_list["judgments"]:
                    if isinstance(item, dict) and "snippet_idx" in item and "action" in item:
                        result.append({
                            "snippet_idx": int(item.get("snippet_idx", 0)),
                            "action": str(item.get("action", "keep")),
                            "reason": str(item.get("reason", "")),
                        })
        except (ValueError, json.JSONDecodeError) as exc:
            LOGGER.warning("llm_stock_pollution_judge: parse failed for %s: %s", target_stock_code, exc)

    return result


# ── Convenience ────────────────────────────────────────────────────────────

def route_shadow_diff(
    script_category: str,
    script_subcategory: str | None,
    llm_result: dict[str, Any],
) -> dict[str, Any]:
    """Compare script route result with LLM shadow route result.

    Returns a diff summary dict.
    """
    llm_cat = llm_result.get("category", "") or ""
    llm_sub = llm_result.get("subcategory") or ""
    diff_category = llm_cat != script_category
    diff_subcategory = (
        bool(llm_sub) and llm_sub != (script_subcategory or "")
    )

    return {
        "script_category": script_category,
        "script_subcategory": script_subcategory,
        "llm_category": llm_cat,
        "llm_subcategory": llm_sub,
        "diff_category": diff_category,
        "diff_subcategory": diff_subcategory,
        "llm_confidence": llm_result.get("confidence", "low"),
        "llm_needs_human_review": llm_result.get("needs_human_review", False),
        "llm_stock_targets": llm_result.get("stock_targets", []),
    }
