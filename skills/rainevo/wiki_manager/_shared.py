from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone, date
from pathlib import Path
from typing import Any, Iterable

from .classification import get_classification_rules

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None

# 页面类型定义参考 rules/wiki/compile_prompts.md
VALID_PAGE_TYPES = {"concept", "entity", "analysis", "procedure", "source-summary", "risk-alert", "question", "meta", "log", "index", "compiled"}
# Frontmatter 字段标准参考 rules/wiki/page_structure.md
FRONTMATTER_KEYS = [
    "title",
    "type",
    "domain",
    "category",
    "sources",
    "cross_references",
    "provenance",
    "created",
    "updated",
    "status",
    "confidence",
    "generated_by",
]

def _domain_categories(domain: str) -> list[str]:
    return get_classification_rules().domain_categories(domain)


AI_CATEGORIES = _domain_categories("ai")
FINANCE_CATEGORIES = _domain_categories("finance")
READING_CATEGORIES = _domain_categories("reading")
CATEGORY_RULES = {
    domain: get_classification_rules().category_rules(domain)
    for domain in ("ai", "finance", "reading")
}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_str() -> str:
    return datetime.now(timezone.utc).date().isoformat()


@dataclass(frozen=True)
class DomainConfig:
    domain: str
    root_dir: Path
    raw_dir: Path
    compiled_dir: Path
    root_index: Path
    root_log: Path
    categories: tuple[str, ...]


def discover_workspace_root(start: Path | None = None) -> Path:
    env_root = os.environ.get("WORKSPACE_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if candidate.exists():
            return candidate

    current = (start or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent
    for candidate in [current, *current.parents]:
        has_workspace_markers = (candidate / "AGENTS.md").exists() and (candidate / "rules").is_dir()
        has_git_here_or_parent = (candidate / ".git").exists() or (candidate.parent / ".git").exists()
        has_hermes_parent = (candidate.parent / "config.yaml").exists() and candidate.parent.name == ".hermes"
        if has_workspace_markers and (has_git_here_or_parent or has_hermes_parent):
            return candidate
    raise RuntimeError("Unable to discover workspace root")


WORKSPACE_ROOT = discover_workspace_root()
WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki"
RAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"


def get_domain_config(domain: str) -> DomainConfig:
    domain = domain.strip().lower()
    if domain not in {"ai", "finance", "reading"}:
        raise ValueError(f"unsupported domain: {domain}")
    root = WIKI_ROOT / domain  # compiled 根 = macwiki/<domain>（去掉 compiled 层）
    raw_domain = RAW_ROOT / domain  # raw 根 = macraw/<domain>/raw
    categories = tuple(get_classification_rules().domain_categories(domain))
    return DomainConfig(
        domain=domain,
        root_dir=root,
        raw_dir=raw_domain / "raw",
        compiled_dir=root,  # compiled 层已去除，直接写到 macwiki/<domain>/<category>/
        root_index=root / "index.md",
        root_log=root / "log.md",
        categories=categories,
    )


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_markdown(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---\n"):
        return {}, text
    rest = text[4:]
    marker = "\n---\n"
    idx = rest.find(marker)
    if idx < 0:
        return {}, text
    fm_text = rest[:idx]
    body = rest[idx + len(marker) :]
    data: dict[str, Any] = {}
    if yaml is not None:
        try:
            parsed = yaml.safe_load(fm_text) or {}
            if isinstance(parsed, dict):
                # yaml.safe_load parses bare dates (e.g. "date: 2026-07-10")
                # into datetime.date objects.  Downstream code expects strings,
                # so normalise all date/datetime values to ISO strings here
                # at the entry point — this prevents "can only concatenate
                # str (not datetime.date) to str" errors in the compile
                # pipeline.
                for _k, _v in list(parsed.items()):
                    if isinstance(_v, (date, datetime)):
                        parsed[_k] = _v.isoformat()
                data = parsed
        except Exception:
            data = _simple_yaml_load(fm_text)
    else:
        data = _simple_yaml_load(fm_text)
    return data, body


def _simple_yaml_load(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    current_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line[4:].strip().strip('"').strip("'"))
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if not value:
            data[key] = []
            continue
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            data[key] = [part.strip().strip('"').strip("'") for part in inner.split(",") if part.strip()]
            continue
        if value.startswith("{") and value.endswith("}"):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                parsed = value.strip('"').strip("'")
            data[key] = parsed
            continue
        data[key] = value.strip('"').strip("'")
    return data


def dump_markdown(frontmatter: dict[str, Any], body: str) -> str:
    lines = ["---"]
    ordered_keys = [key for key in FRONTMATTER_KEYS if key in frontmatter]
    other_keys = [key for key in frontmatter if key not in ordered_keys]
    for key in [*ordered_keys, *sorted(other_keys)]:
        value = frontmatter[key]
        lines.extend(_dump_yaml_item(key, value))
    lines.append("---")
    lines.append("")
    body_text = body.lstrip("\n")
    return "\n".join(lines) + body_text + ("" if body_text.endswith("\n") else "\n")


def _yaml_dump_flow(value: Any) -> str:
    """Serialize a value as YAML flow-style (for inline use).

    NOTE: Only used for shallow/leaf values. Nested dicts are dumped as
    block YAML via _yaml_dump_block to avoid the escape-explosion bug
    (flow YAML of a nested dict containing quoted strings gains extra
    backslash layers on every dump→load→dump round-trip).
    """
    try:
        from ruamel.yaml import YAML
        yaml = YAML(typ="safe")
        yaml.default_flow_style = True
        yaml.width = 4096
        import io
        buf = io.StringIO()
        yaml.dump(value, buf)
        return buf.getvalue().strip()
    except ImportError:
        import yaml as pyyaml
        return pyyaml.dump(value, default_flow_style=True, allow_unicode=True,
                           width=4096).strip()


def _yaml_dump_block(value: dict[str, Any], indent: int = 2) -> str:
    """Serialize a dict as YAML block-style, avoiding flow-escape explosion.

    Each key-value pair is emitted on its own indented line. Nested dicts
    recurse with increased indentation. Lists are always block-style.
    """
    pad = " " * indent
    lines: list[str] = []
    for k, v in value.items():
        if isinstance(v, dict) and v:
            lines.append(f"{pad}{k}:")
            lines.append(_yaml_dump_block(v, indent + 2))
        elif isinstance(v, list) and v:
            lines.append(f"{pad}{k}:")
            for item in v:
                lines.append(f"{pad}  - {json.dumps(str(item), ensure_ascii=False)}")
        elif isinstance(v, list):
            lines.append(f"{pad}{k}: []")
        elif isinstance(v, (int, float)):
            lines.append(f"{pad}{k}: {v}")
        elif v is None:
            lines.append(f"{pad}{k}:")
        else:
            lines.append(f"{pad}{k}: {json.dumps(str(v), ensure_ascii=False)}")
    return "\n".join(lines)


def _dump_yaml_item(key: str, value: Any) -> list[str]:
    if isinstance(value, list):
        if not value:
            return [f"{key}: []"]
        lines = [f"{key}:"]
        for item in value:
            lines.append(f"  - {json.dumps(str(item), ensure_ascii=False)}")
        return lines
    if isinstance(value, dict):
        if not value:
            return [f"{key}: {{}}"]
        # Use block YAML to prevent escape-explosion on nested dicts/strings.
        # Previously used _yaml_dump_flow which caused quoted strings inside
        # nested dicts to gain extra backslash layers every dump→load→dump cycle.
        block = _yaml_dump_block(value, indent=2)
        return [f"{key}:", block]
    if isinstance(value, (int, float)):
        return [f"{key}: {value}"]
    if value is None:
        return [f"{key}: "]
    return [f"{key}: {json.dumps(str(value), ensure_ascii=False)}"]


def slugify(text: str) -> str:
    normalized = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "-", str(text or "").strip())
    normalized = re.sub(r"-+", "-", normalized).strip("-._")
    return normalized or "untitled"


def markdown_title(frontmatter: dict[str, Any], body: str, fallback: str) -> str:
    title = str(frontmatter.get("title") or "").strip()
    if title:
        return title
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip() or fallback
    return fallback


def normalize_sources(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        items = [str(value)]
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def infer_category(domain: str, path: Path, title: str, body: str) -> str:
    category = get_classification_rules().infer_category(domain, path, title, body)
    if category:
        return category
    if domain == "reading":
        return "随笔杂记"
    if domain == "finance":
        # 无法分类的 finance 内容归入"每日信息汇总"(综合信息兜底桶),
        # 而非 FINANCE_CATEGORIES[0](恰为"AI算力", 对非 AI 内容语义错误)
        return "每日信息汇总" if "每日信息汇总" in FINANCE_CATEGORIES else (FINANCE_CATEGORIES[0] if FINANCE_CATEGORIES else "每日信息汇总")
    return AI_CATEGORIES[0] if AI_CATEGORIES else "raw"


# Fields maintained exclusively by crossrefs.py — must never enter the
# compile pipeline (multi_target / batch / stock_merge / recompile), otherwise
# the dump→load→dump round-trip causes backslash-escape explosion.
CROSSREFS_EXCLUSIVE_KEYS = frozenset({
    "cross_references",
    "same_sector",
    "same_theme",
    "related_topics",
})


def _strip_crossrefs_fields(fm: dict[str, Any]) -> dict[str, Any]:
    """Remove crossrefs-managed fields from a frontmatter dict.

    These fields are written by crossrefs.py and should not flow through
    the compile pipeline's normalize_frontmatter() path, as doing so would
    pull them into every subsequent dump cycle and cause exponential
    backslash growth (see _yaml_dump_block note in _dump_yaml_item).
    """
    return {k: v for k, v in fm.items() if k not in CROSSREFS_EXCLUSIVE_KEYS}


def normalize_frontmatter(
    *,
    frontmatter: dict[str, Any],
    title: str,
    domain: str,
    category: str | None,
    doc_type: str,
    generated_by: str,
    status: str = "published",
) -> dict[str, Any]:
    fm = _strip_crossrefs_fields(dict(frontmatter or {}))
    created = str(fm.get("created") or today_str())
    updated = str(fm.get("updated") or today_str())
    confidence = fm.get("confidence")
    if confidence in (None, ""):
        confidence = "medium"
    # Preserve LLM-inferred type if valid, otherwise use doc_type
    llm_type = str(fm.get("type") or "").strip()
    resolved_type = llm_type if llm_type in VALID_PAGE_TYPES else doc_type
    fm.update(
        {
            "title": title,
            "type": resolved_type,
            "domain": domain,
            "created": created,
            "updated": updated,
            "status": str(fm.get("status") or status),
            "confidence": confidence,
            "generated_by": str(fm.get("generated_by") or generated_by),
        }
    )
    if category:
        fm["category"] = category
    elif "category" in fm and not fm["category"]:
        fm.pop("category", None)
    fm["sources"] = normalize_sources(fm.get("sources"))
    provenance = fm.get("provenance")
    if not isinstance(provenance, dict):
        provenance = {"workflow": generated_by}
    provenance.setdefault("workflow", generated_by)
    fm["provenance"] = provenance
    return fm


def append_markdown_log(path: Path, heading: str, items: Iterable[str]) -> None:
    ensure_dir(path.parent)
    domain = path.parent.parent.name if path.parent.name == "compiled" else path.parent.name
    title = f"{domain.upper()} 知识库维护日志"
    if not path.exists():
        frontmatter = {
            "title": title,
            "type": "log",
            "domain": domain,
            "sources": [],
            "provenance": {"workflow": "wiki_manager"},
            "created": today_str(),
            "updated": today_str(),
            "status": "published",
            "confidence": "high",
            "generated_by": "wiki_manager",
        }
        content = dump_markdown(frontmatter, f"# {title}\n")
        path.write_text(content, encoding="utf-8")

    frontmatter, body = load_markdown(path)
    frontmatter = normalize_frontmatter(
        frontmatter=frontmatter,
        title=markdown_title(frontmatter, body, title),
        domain=domain,
        category=None,
        doc_type="log",
        generated_by="wiki_manager",
    )
    frontmatter["updated"] = today_str()
    lines = [f"\n## {heading}\n"]
    for item in items:
        lines.append(f"- {item}\n")
    path.write_text(dump_markdown(frontmatter, body.rstrip() + "".join(lines) + "\n"), encoding="utf-8")


def backup_directory(src: Path, *, keep_recent: int = 2) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = src.parent / f"{src.name}_backup_{timestamp}"
    if src.exists():
        shutil.copytree(src, backup)
        backups = sorted(
            path
            for path in src.parent.glob(f"{src.name}_backup_*")
            if path.is_dir()
        )
        backups_to_remove = backups[:-keep_recent] if keep_recent > 0 else backups
        for old_backup in backups_to_remove:
            shutil.rmtree(old_backup)
    return backup


# ── Quality Gate helpers ───────────────────────────────────────────────────

def get_quality_gate_mode(config: object | None = None) -> str:
    """Return the quality gate mode with env override.

    Priority: WIKI_COMPILE_QUALITY_GATE env > config.quality_gate_mode > 'hard'.
    """
    env_val = os.environ.get("WIKI_COMPILE_QUALITY_GATE", "").strip().lower()
    if env_val in ("shadow", "soft", "hard"):
        return env_val
    if config is not None:
        cfg_val = str(getattr(config, "quality_gate_mode", "") or "").strip().lower()
        if cfg_val in ("shadow", "soft", "hard"):
            return cfg_val
    return "hard"


def get_llm_route_enabled(config: object | None = None) -> bool:
    """Return whether LLM route is enabled, with env override.

    Priority: WIKI_COMPILE_LLM_ROUTE env > config.llm_route_enabled > False.
    """
    env_val = os.environ.get("WIKI_COMPILE_LLM_ROUTE", "").strip()
    if env_val in ("1", "true", "yes"):
        return True
    if env_val in ("0", "false", "no"):
        return False
    if config is not None:
        return bool(getattr(config, "llm_route_enabled", False))
    return False


def get_llm_enrich_enabled(config: object | None = None) -> bool:
    """Return whether LLM enrich is enabled, with env override.

    Priority: WIKI_COMPILE_LLM_ENRICH env > config.llm_enrich_enabled > False.
    """
    env_val = os.environ.get("WIKI_COMPILE_LLM_ENRICH", "").strip()
    if env_val in ("1", "true", "yes"):
        return True
    if env_val in ("0", "false", "no"):
        return False
    if config is not None:
        return bool(getattr(config, "llm_enrich_enabled", False))
    return False


def get_llm_thesis_enabled(config: object | None = None) -> bool:
    """Return whether LLM thesis check is enabled, with env override.

    Priority: WIKI_COMPILE_LLM_THESIS env > config.llm_thesis_enabled > False.
    """
    env_val = os.environ.get("WIKI_COMPILE_LLM_THESIS", "").strip()
    if env_val in ("1", "true", "yes"):
        return True
    if env_val in ("0", "false", "no"):
        return False
    if config is not None:
        return bool(getattr(config, "llm_thesis_enabled", False))
    return False


def get_llm_cleaner_enabled(config: object | None = None) -> bool:
    """Return whether LLM cleaner is enabled, with env override.

    Priority: WIKI_COMPILE_LLM_CLEANER env > config.llm_cleaner_enabled > False.
    """
    env_val = os.environ.get("WIKI_COMPILE_LLM_CLEANER", "").strip()
    if env_val in ("1", "true", "yes"):
        return True
    if env_val in ("0", "false", "no"):
        return False
    if config is not None:
        return bool(getattr(config, "llm_cleaner_enabled", False))
    return False


def pending_routes_dir() -> Path:
    """Return the path to state/wiki_compile_pending_routes/."""
    state_base = WIKI_ROOT.parent / ".state"
    pending_dir = state_base / "wiki_compile_pending_routes"
    return pending_dir


def write_pending_route(
    *,
    raw_path: str,
    llm_route_result: dict[str, Any],
    script_category: str,
    script_subcategory: str | None = None,
) -> Path:
    """Write a pending route record for human review (low-confidence LLM routes)."""
    pending_dir = pending_routes_dir()
    ensure_dir(pending_dir)
    record = {
        "raw_path": raw_path,
        "script_category": script_category,
        "script_subcategory": script_subcategory,
        "llm_route": llm_route_result,
        "timestamp": now_iso(),
        "status": "pending",
    }
    safe_name = re.sub(r"[^\w\-.]", "_", raw_path)
    path = pending_dir / f"{safe_name}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def write_quality_gate_failure(
    *,
    run_id: str,
    raw_path: str,
    compiled_path: str,
    findings: list[dict[str, Any]] | dict[str, Any],
    mode: str,
    repaired: bool = False,
) -> Path:
    """Append a quality gate failure record to state/wiki_compile_failures/<run_id>.jsonl."""
    state_base = WIKI_ROOT.parent / ".state"
    failure_dir = state_base / "wiki_compile_failures"
    ensure_dir(failure_dir)
    record = {
        "raw_path": raw_path,
        "compiled_path": compiled_path,
        "findings": findings,
        "timestamp": now_iso(),
        "mode": mode,
        "repaired": repaired,
    }
    safe_run_id = re.sub(r"[^\w\-.]", "_", run_id)
    path = failure_dir / f"{safe_run_id}.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def _make_compile_marker(target_rel: str, raw_sources: list[str]) -> str:
    """Build a unified compile-record marker for daily info dedup.

    Normalizes raw sources into a sorted, semicolon-joined string so that
    the same set of raw files always produces the same marker regardless of
    order. Used by both batch.py and stock_merge.py to ensure cross-function
    dedup works: when a raw file is first compiled individually by batch.py
    and later merged into a stock_group by stock_merge.py, the marker format
    is identical for the overlapping component.
    """
    raw_part = ";".join(sorted(raw_sources))
    return f"<!-- finance-compiled-daily: {target_rel} <- {raw_part} -->"


def generate_shadow_report(
    *,
    run_id: str,
    compiled_items: list[dict[str, Any]],
    failed_items: list[dict[str, Any]],
) -> Path | None:
    """Generate a structured shadow report from compiled items.

    Aggregates shadow route diffs and quality gate results into a single
    shadow_report.json for the run. Returns the report path, or None if
    no shadow data was found.
    """
    route_diffs: list[dict[str, Any]] = []
    quality_gate_results: list[dict[str, Any]] = []
    all_items = list(compiled_items) + list(failed_items)

    for item in all_items:
        if not isinstance(item, dict):
            continue

        # Collect route shadow diffs
        route_shadow = item.get("route_shadow")
        if isinstance(route_shadow, dict):
            has_diff = route_shadow.get("diff_category") or route_shadow.get("diff_subcategory")
            if has_diff:
                route_diffs.append({
                    "raw": item.get("raw", ""),
                    "compiled": item.get("compiled", ""),
                    **route_shadow,
                })

        # Collect quality gate results (shadow/soft/hard)
        qg = item.get("quality_gate")
        if isinstance(qg, dict):
            quality_gate_results.append({
                "raw": item.get("raw", ""),
                "compiled": item.get("compiled", ""),
                "passed": qg.get("passed", False),
                "score": qg.get("score", 0),
                "blocking_findings_count": len(qg.get("blocking_findings", []) or []),
                "category_correct": qg.get("category_correct"),
                "source_coverage": qg.get("source_coverage", ""),
                "hallucination_risk": qg.get("hallucination_risk", ""),
            })

    if not route_diffs and not quality_gate_results:
        return None

    # Aggregate statistics
    qg_scores = [r["score"] for r in quality_gate_results]
    avg_score = round(sum(qg_scores) / len(qg_scores), 1) if qg_scores else 0
    qg_pass_count = sum(1 for r in quality_gate_results if r.get("passed"))
    qg_fail_count = len(quality_gate_results) - qg_pass_count

    report = {
        "run_id": run_id,
        "timestamp": now_iso(),
        "route_shadow": {
            "total_items": len(all_items),
            "route_diff_count": len(route_diffs),
            "route_diff_details": route_diffs,
        },
        "quality_gate": {
            "total_evaluated": len(quality_gate_results),
            "pass_count": qg_pass_count,
            "fail_count": qg_fail_count,
            "avg_score": avg_score,
            "results": quality_gate_results,
        },
    }

    state_base = WIKI_ROOT.parent / ".state"
    report_dir = state_base / "shadow_reports"
    ensure_dir(report_dir)
    safe_run_id = re.sub(r"[^\w\-.]", "_", run_id)
    report_path = report_dir / f"{safe_run_id}_shadow_report.json"
    tmp = report_path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(report_path)

    # Print summary
    print(
        f"[shadow_report] run={run_id}: "
        f"route_diffs={len(route_diffs)}, "
        f"qg_pass={qg_pass_count}/fail={qg_fail_count}, "
        f"avg_score={avg_score}",
        flush=True,
    )
    return report_path
