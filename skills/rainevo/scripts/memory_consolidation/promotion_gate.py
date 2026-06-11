#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Promotion gate for escalating repeatedly recalled facts into durable rules."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

try:
    from recall_frequency_scorer import score_recall_hotspots
except ImportError:  # pragma: no cover - package import fallback
    from .recall_frequency_scorer import score_recall_hotspots

_WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
RECALL_LOG_DIR = _WORKSPACE_ROOT / "memory" / ".recall-log"
PROMOTION_PROPOSAL_PATH = _WORKSPACE_ROOT / "state" / "rainevo" / "promotion_candidates.jsonl"
LOOKBACK_DAYS = max(1, int(os.environ.get("RAINEVO_PROMOTION_LOOKBACK_DAYS", "14")))
DEFAULT_HEAT_THRESHOLD = float(os.environ.get("RAINEVO_PROMOTION_HEAT_THRESHOLD", "0.8"))
DEFAULT_MIN_SESSION_COUNT = max(1, int(os.environ.get("RAINEVO_PROMOTION_MIN_SESSIONS", "3")))
_SESSION_KEYS = (
    "session_id",
    "requester_session",
    "conversation_id",
    "chat_id",
    "thread_id",
)


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


@lru_cache(maxsize=1)
def _hotspot_score_map() -> Dict[str, float]:
    scores: Dict[str, float] = {}
    for item in score_recall_hotspots():
        fact_id = str(item.get("source_memory_id") or "").strip()
        if not fact_id:
            continue
        scores[fact_id] = min(max(_safe_float(item.get("score")), 0.0), 1.0)
    return scores


def _iter_recent_recall_entries(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    current = now or datetime.now().astimezone()
    entries: List[Dict[str, Any]] = []
    for days_ago in range(LOOKBACK_DAYS):
        day = (current - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        path = RECALL_LOG_DIR / f"recall-{day}.jsonl"
        if not path.exists():
            continue
        try:
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        item = json.loads(raw)
                    except Exception:
                        continue
                    if isinstance(item, dict):
                        entries.append(item)
        except Exception:
            continue
    return entries


def _extract_session_keys(entry: Dict[str, Any]) -> tuple[Set[str], str]:
    keys: Set[str] = set()
    for field in _SESSION_KEYS:
        value = str(entry.get(field) or "").strip()
        if value:
            keys.add(value)
    metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
    for field in _SESSION_KEYS:
        value = str(metadata.get(field) or "").strip()
        if value:
            keys.add(value)
    if keys:
        return keys, "explicit_session_id"

    query_hash = str(entry.get("query_hash") or "").strip()
    if query_hash:
        return {f"query:{query_hash}"}, "query_hash_proxy"
    return set(), "missing"


def evaluate_promotion_candidate(
    fact_id: str,
    *,
    hotspot_score: Optional[float] = None,
    recall_entries: Optional[Iterable[Dict[str, Any]]] = None,
    session_ids: Optional[Iterable[str]] = None,
    heat_threshold: float = DEFAULT_HEAT_THRESHOLD,
    min_sessions: int = DEFAULT_MIN_SESSION_COUNT,
) -> Dict[str, Any]:
    normalized_fact_id = str(fact_id or "").strip()
    if not normalized_fact_id:
        return {
            "fact_id": "",
            "should_promote": False,
            "reason": "missing_fact_id",
            "hotspot_score": 0.0,
            "stable_session_count": 0,
            "session_count_mode": "missing",
            "heat_threshold": heat_threshold,
            "min_sessions": min_sessions,
        }

    resolved_hotspot_score = _safe_float(
        _hotspot_score_map().get(normalized_fact_id, 0.0) if hotspot_score is None else hotspot_score
    )

    resolved_session_ids: Set[str] = {
        str(value).strip() for value in (session_ids or []) if str(value).strip()
    }
    session_count_mode = "explicit_arg" if resolved_session_ids else "missing"

    if not resolved_session_ids:
        for entry in recall_entries or _iter_recent_recall_entries():
            entry_fact_id = str(entry.get("source_memory_id") or "").strip()
            if entry_fact_id != normalized_fact_id:
                continue
            entry_keys, inferred_mode = _extract_session_keys(entry)
            if entry_keys:
                resolved_session_ids.update(entry_keys)
                if session_count_mode == "missing":
                    session_count_mode = inferred_mode

    stable_session_count = len(resolved_session_ids)
    meets_heat = resolved_hotspot_score >= heat_threshold
    meets_stability = stable_session_count >= min_sessions
    should_promote = meets_heat and meets_stability

    if should_promote:
        reason = "hotspot_and_cross_session_stable"
    elif not meets_heat:
        reason = "recall_heat_below_threshold"
    else:
        reason = "insufficient_session_stability"

    return {
        "fact_id": normalized_fact_id,
        "should_promote": should_promote,
        "reason": reason,
        "hotspot_score": round(resolved_hotspot_score, 4),
        "stable_session_count": stable_session_count,
        "session_ids": sorted(resolved_session_ids),
        "session_count_mode": session_count_mode,
        "heat_threshold": round(float(heat_threshold), 4),
        "min_sessions": int(min_sessions),
        "meets_heat": meets_heat,
        "meets_stability": meets_stability,
    }


def should_promote_to_memory(
    fact_id: str,
    *,
    hotspot_score: Optional[float] = None,
    recall_entries: Optional[Iterable[Dict[str, Any]]] = None,
    session_ids: Optional[Iterable[str]] = None,
    heat_threshold: float = DEFAULT_HEAT_THRESHOLD,
    min_sessions: int = DEFAULT_MIN_SESSION_COUNT,
) -> bool:
    evaluation = evaluate_promotion_candidate(
        fact_id,
        hotspot_score=hotspot_score,
        recall_entries=recall_entries,
        session_ids=session_ids,
        heat_threshold=heat_threshold,
        min_sessions=min_sessions,
    )
    return bool(evaluation.get("should_promote"))


def build_promotion_suggestion(
    fact_id: str,
    text: str,
    *,
    evaluation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    gate = evaluation or evaluate_promotion_candidate(fact_id)
    return {
        "fact_id": str(fact_id or "").strip(),
        "suggestion": "建议晋升到 MEMORY.md 或长期规则层",
        "reason": gate.get("reason"),
        "hotspot_score": gate.get("hotspot_score"),
        "stable_session_count": gate.get("stable_session_count"),
        "session_count_mode": gate.get("session_count_mode"),
        "text_excerpt": str(text or "")[:200],
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def append_promotion_proposal(proposal: Dict[str, Any], path: Path = PROMOTION_PROPOSAL_PATH) -> Optional[Path]:
    if not isinstance(proposal, dict) or not proposal:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(proposal, ensure_ascii=False) + "\n")
    return path
