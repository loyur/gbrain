#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Hard-rule conflict detection shared by fusion_recall and wiki_compile."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from paths import WORKSPACE_ROOT

DEFAULT_MEMORY_PATH = WORKSPACE_ROOT / "MEMORY.md"
DEFAULT_REPORT_DIR = WORKSPACE_ROOT / "state" / "rainevo"
DEFAULT_REPORT_INDEX = DEFAULT_REPORT_DIR / "conflict_reports.jsonl"
DEFAULT_CONFLICT_THRESHOLD = 0.85
PROCEDURE_EVOLUTION_SIMILARITY_THRESHOLD = 0.5
_HARD_RULE_MARKERS = ("绝不", "必须", "铁律", "严禁", "禁止", "只允许", "不可", "务必")
_PORT_RE = re.compile(r"\b(?:5001|5002|6001|6002|22)\b|端口|http://|https://|tcp", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")
_SEGMENT_SPLIT_RE = re.compile(r"[\n。！？!?；;]+")
_GENERIC_RULE_TOKENS = {
    "任务", "执行", "会话", "直接", "快速", "响应", "负责", "默认", "固定", "统一", "使用", "升级",
    "规则", "要求", "说明", "流程", "模板", "边界", "约束", "门禁", "禁止", "必须", "不可", "严禁", "铁律",
    "项目", "需要", "进行", "通过", "当前", "相关", "处理", "方式", "配置", "操作", "显式", "绑定", "路由",
    "行任", "式绑", "只负", "会话", "默认", "固定", "直接", "统一", "使用",
}
_RULE_EXPLANATION_MARKERS = _HARD_RULE_MARKERS + (
    "规则", "要求", "规定", "说明", "流程", "模板", "门禁", "约束", "边界", "总结", "指南", "默认", "应当", "应", "需", "需要",
)
_RULE_EXPLANATION_VERBS = ("规定", "要求", "说明", "强调", "列出", "写明", "总结", "解释", "整理", "依据", "按照")
_VIOLATION_HINTS = (
    "违反", "违背", "未遵循", "没有遵循", "未按", "绕过", "跳过", "混用", "改用", "使用了", "用了", "仍然", "依然", "却",
)
_ACTION_MARKERS = ("使用", "执行", "运行", "写入", "调用", "访问", "连接", "绑定", "改为", "采用", "落盘")


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _tokenize(text: str) -> List[str]:
    tokens: List[str] = []
    for raw in _TOKEN_RE.findall(_normalize_text(text).lower()):
        token = raw.strip("_-")
        if not token:
            continue
        tokens.append(token)
        if all("\u4e00" <= ch <= "\u9fff" for ch in token) and len(token) > 1:
            for idx in range(len(token) - 1):
                tokens.append(token[idx : idx + 2])
    return tokens


def _distinctive_tokens(tokens: Iterable[str]) -> List[str]:
    return [token for token in tokens if len(token) > 1 and token not in _GENERIC_RULE_TOKENS]


def _semantic_similarity(a: str, b: str) -> float:
    a_norm = _normalize_text(a).lower()
    b_norm = _normalize_text(b).lower()
    if not a_norm or not b_norm:
        return 0.0

    a_tokens = set(_distinctive_tokens(_tokenize(a_norm)))
    b_tokens = set(_distinctive_tokens(_tokenize(b_norm)))
    jaccard = len(a_tokens & b_tokens) / len(a_tokens | b_tokens) if (a_tokens or b_tokens) else 0.0
    seq = SequenceMatcher(None, a_norm, b_norm).ratio()
    return 0.65 * jaccard + 0.35 * seq


def _best_matching_segment(rule_text: str, fact_text: str, rule_tokens: Sequence[str]) -> Tuple[str, float]:
    fact_norm = _normalize_text(fact_text)
    if not fact_norm:
        return "", 0.0

    segments = [fact_norm]
    segments.extend(segment.strip() for segment in _SEGMENT_SPLIT_RE.split(fact_norm) if segment.strip())

    best_segment = fact_norm
    best_score = 0.0
    rule_token_set = set(rule_tokens)
    for segment in segments:
        segment_tokens = set(_distinctive_tokens(_tokenize(segment)))
        overlap_bonus = 0.15 if (segment_tokens & rule_token_set) else 0.0
        score = min(1.0, _semantic_similarity(rule_text, segment) + overlap_bonus)
        if score > best_score:
            best_score = score
            best_segment = segment
    return best_segment, round(best_score, 4)


def _overlap_signal(overlap: Sequence[str]) -> float:
    if not overlap:
        return 0.0
    unique_overlap = list(dict.fromkeys(overlap))
    overlap_count = len(unique_overlap)
    ascii_hits = sum(1 for token in unique_overlap if re.search(r"[A-Za-z0-9]", token))
    cjk_hits = sum(1 for token in unique_overlap if not re.search(r"[A-Za-z0-9]", token))
    return min(
        1.0,
        0.35 * min(overlap_count, 3) / 3
        + 0.35 * min(ascii_hits, 2) / 2
        + 0.30 * min(cjk_hits, 2) / 2,
    )


def _looks_like_rule_explanation(segment: str) -> bool:
    text = _normalize_text(segment)
    if not text:
        return False
    if any(marker in text for marker in _RULE_EXPLANATION_MARKERS):
        return True
    return any(verb in text for verb in _RULE_EXPLANATION_VERBS)


def _looks_like_violation(segment: str, overlap: Sequence[str]) -> bool:
    text = _normalize_text(segment)
    if not text or not overlap:
        return False
    if any(marker in text for marker in _VIOLATION_HINTS):
        return True
    if _looks_like_rule_explanation(text):
        return False
    return any(action in text for action in _ACTION_MARKERS)


@lru_cache(maxsize=4)
def load_memory_rules(memory_path: Path = DEFAULT_MEMORY_PATH) -> List[Dict[str, Any]]:
    path = Path(memory_path)
    if not path.exists():
        return []

    rules: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []

    for line_no, raw_line in enumerate(lines, 1):
        full_line = raw_line.rstrip("\n")
        stripped = full_line.strip()
        if not stripped:
            continue
        if not any(marker in full_line for marker in _HARD_RULE_MARKERS):
            continue
        rule_id = hashlib.sha1(f"{path}:{line_no}:{stripped}".encode("utf-8")).hexdigest()[:12]
        rules.append(
            {
                "rule_id": rule_id,
                "line_no": line_no,
                "text": full_line,
                "markers": [marker for marker in _HARD_RULE_MARKERS if marker in full_line],
                "tokens": sorted(set(_tokenize(full_line))),
                "memory_path": str(path),
            }
        )
    return rules


def _evaluate_rule_conflict(
    rule: Dict[str, Any],
    fact_text: str,
    *,
    require_semantic_similarity: bool = False,
    report_threshold: float = DEFAULT_CONFLICT_THRESHOLD,
) -> Tuple[float, str]:
    rule_text = _normalize_text(rule.get("text"))
    rule_lower = rule_text.lower()
    fact_lower = _normalize_text(fact_text).lower()
    fact_tokens = set(_distinctive_tokens(_tokenize(fact_text)))
    rule_tokens = set(_distinctive_tokens(rule.get("tokens") or []))
    overlap = sorted(fact_tokens & rule_tokens)
    matched_segment, similarity = _best_matching_segment(rule_text, fact_text, tuple(rule_tokens))
    overlap_evidence = _overlap_signal(overlap)

    if "ssh" in rule_lower and "qmt" in rule_lower and _PORT_RE.search(fact_lower):
        return 0.95, "规则要求 SSH 查 QMT，但事实指向固定端口或 HTTP/TCP 访问"

    if "只允许" in rule_text and "ssh" in rule_lower and _PORT_RE.search(fact_lower):
        return 0.92, "规则只允许使用 SSH，但事实指向固定端口或 HTTP/TCP 访问"

    if any(marker in rule_text for marker in ("禁止", "严禁", "绝不", "不可", "只允许")) and overlap:
        if require_semantic_similarity and max(similarity, overlap_evidence) < PROCEDURE_EVOLUTION_SIMILARITY_THRESHOLD:
            return 0.0, ""

        if _looks_like_rule_explanation(matched_segment) and not _looks_like_violation(matched_segment, overlap):
            return 0.0, ""

        if _looks_like_violation(matched_segment, overlap):
            evidence = max(similarity, overlap_evidence)
            if evidence < 0.5:
                softened = min(report_threshold - 0.01, round(0.55 + 0.20 * evidence, 4))
                return softened, f"事实与硬规则存在重合，但违背证据偏弱: {', '.join(overlap[:6])} (similarity={similarity:.2f})"
            severity = max(report_threshold, round(0.74 + 0.16 * evidence, 4))
            return severity, f"事实与硬规则语义接近且疑似违背规则: {', '.join(overlap[:6])} (similarity={similarity:.2f})"

        softened = min(report_threshold - 0.01, round(0.55 + 0.20 * similarity, 4))
        return softened, f"事实与硬规则存在关键词重合，但违背证据不足: {', '.join(overlap[:6])} (similarity={similarity:.2f})"

    if "必须" in rule_text and "ssh" in rule_lower and _PORT_RE.search(fact_lower):
        return 0.88, "规则要求必须使用 SSH，但事实未遵循"

    return 0.0, ""


def evaluate_fact_against_rules(
    fact_text: str,
    rules: Sequence[Dict[str, Any]],
    *,
    threshold: float = DEFAULT_CONFLICT_THRESHOLD,
    require_semantic_similarity: bool = False,
) -> Dict[str, Any]:
    conflicts: List[Dict[str, Any]] = []
    strongest = 0.0
    for rule in rules:
        severity, reason = _evaluate_rule_conflict(
            rule,
            fact_text,
            require_semantic_similarity=require_semantic_similarity,
            report_threshold=threshold,
        )
        if severity <= 0:
            continue
        strongest = max(strongest, severity)
        conflicts.append(
            {
                "rule_id": rule.get("rule_id"),
                "line_no": rule.get("line_no"),
                "rule_text": rule.get("text"),
                "severity": round(severity, 4),
                "reason": reason,
            }
        )

    conflicts.sort(key=lambda item: item.get("severity", 0.0), reverse=True)
    actionable_conflicts = [item for item in conflicts if float(item.get("severity") or 0.0) >= threshold]
    return {
        "has_conflict": bool(actionable_conflicts),
        "severity": round(max((item.get("severity") or 0.0) for item in actionable_conflicts), 4) if actionable_conflicts else 0.0,
        "max_severity": round(strongest, 4),
        "threshold": round(threshold, 4),
        "conflicts": actionable_conflicts,
        "all_conflicts": conflicts,
    }


def apply_rule_anchor_filter(
    raw_hits: Sequence[Dict[str, Any]],
    *,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    rules: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    active_rules = list(rules) if rules is not None else load_memory_rules(Path(memory_path))
    if not active_rules:
        return list(raw_hits), []

    kept: List[Dict[str, Any]] = []
    decisions: List[Dict[str, Any]] = []
    for hit in raw_hits:
        current = dict(hit)
        metadata = dict(current.get("metadata") or {})
        fact_text = _normalize_text(current.get("memory") or current.get("text") or metadata.get("data"))
        evaluation = evaluate_fact_against_rules(fact_text, active_rules)
        severity = float(evaluation.get("max_severity") or evaluation.get("severity") or 0.0)
        if severity >= 0.9:
            decisions.append(
                {
                    "source_memory_id": metadata.get("source_memory_id") or current.get("source_memory_id") or current.get("id"),
                    "action": "filtered",
                    "severity": severity,
                    "conflicts": evaluation.get("all_conflicts", evaluation.get("conflicts", [])),
                }
            )
            continue

        if severity > 0:
            base_score = current.get("score")
            if isinstance(base_score, (int, float)):
                current["score"] = max(0.0, float(base_score) * max(0.05, 1.0 - severity))
            base_distance = current.get("distance")
            if isinstance(base_distance, (int, float)):
                current["distance"] = max(0.0, float(base_distance) * max(0.05, 1.0 - severity))
            current["conflict_with_memory"] = True
            current["constitutional_rules"] = [rule.get("text") for rule in active_rules]
            metadata["conflict_with_memory"] = True
            metadata["rule_anchor_penalty"] = round(severity, 4)
            metadata["rule_anchor_conflicts"] = evaluation.get("all_conflicts", evaluation.get("conflicts", []))
            metadata["constitutional_rules"] = [rule.get("text") for rule in active_rules]
            current["metadata"] = metadata
            decisions.append(
                {
                    "source_memory_id": metadata.get("source_memory_id") or current.get("source_memory_id") or current.get("id"),
                    "action": "downranked",
                    "severity": severity,
                    "conflicts": evaluation.get("all_conflicts", evaluation.get("conflicts", [])),
                }
            )
        kept.append(current)

    return kept, decisions


def _coerce_fact_record(item: Any) -> Optional[Dict[str, Any]]:
    if isinstance(item, str):
        text = _normalize_text(item)
        if not text:
            return None
        return {"text": text, "source_memory_id": "", "metadata": {}}
    if isinstance(item, dict):
        text = _normalize_text(item.get("text") or item.get("memory") or item.get("content"))
        if not text:
            return None
        return {
            "text": text,
            "source_memory_id": _normalize_text(item.get("source_memory_id") or item.get("id")),
            "metadata": dict(item.get("metadata") or {}),
        }
    return None


def check_conflicts(
    facts: Iterable[Any],
    *,
    memory_path: Path = DEFAULT_MEMORY_PATH,
    report_dir: Path = DEFAULT_REPORT_DIR,
    context: Optional[Dict[str, Any]] = None,
    write_report: bool = False,
    threshold: float = DEFAULT_CONFLICT_THRESHOLD,
) -> Dict[str, Any]:
    rules = load_memory_rules(Path(memory_path))
    normalized_facts = [record for record in (_coerce_fact_record(item) for item in facts) if record]
    conflicts: List[Dict[str, Any]] = []
    normalized_context = context or {}
    require_semantic_similarity = bool(normalized_context.get("check_type") == "procedure_evolution" or normalized_context.get("pipeline") == "wiki_compile")

    for fact in normalized_facts:
        evaluation = evaluate_fact_against_rules(
            fact.get("text", ""),
            rules,
            threshold=threshold,
            require_semantic_similarity=require_semantic_similarity,
        )
        if not evaluation.get("has_conflict"):
            continue
        conflicts.append(
            {
                "source_memory_id": fact.get("source_memory_id"),
                "text": fact.get("text"),
                "severity": evaluation.get("severity"),
                "conflicts": evaluation.get("conflicts", []),
            }
        )

    report: Dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "memory_path": str(memory_path),
        "rule_count": len(rules),
        "fact_count": len(normalized_facts),
        "conflict_count": len(conflicts),
        "conflict_threshold": round(threshold, 4),
        "require_semantic_similarity": require_semantic_similarity,
        "conflicts": conflicts,
        "procedure_evolution_triggered": bool(conflicts),
        "context": normalized_context,
    }

    if write_report and conflicts:
        report_path = write_conflict_report(report, report_dir=report_dir)
        report["report_path"] = str(report_path)

    return report


def write_conflict_report(report: Dict[str, Any], *, report_dir: Path = DEFAULT_REPORT_DIR) -> Path:
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_index = report_dir / DEFAULT_REPORT_INDEX.name
    timestamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")
    report_path = report_dir / f"procedure_evolution_conflict_{timestamp}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    with report_index.open("a", encoding="utf-8") as fh:
        summary = dict(report)
        summary["report_path"] = str(report_path)
        fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return report_path


def load_gbrain_facts_for_source_ids(
    source_memory_ids: Sequence[str],
    *,
    user_id: str = "shared",
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Compatibility shim after gbrain migration.

    gbrain is the source of truth; callers should use gbrain-backed
    fusion_recall. Returning [] preserves conflict-checker behavior without
    invoking deprecated legacy memory tooling.
    """
    return []
