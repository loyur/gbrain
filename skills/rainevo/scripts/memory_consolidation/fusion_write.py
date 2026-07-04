#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Fusion Write — Unified write entry point for rainevo-backed rainevo writes.

P0 fixes applied (2026-04-09):
  P0-1: rainevo-only write semantics after ontology retirement
  P0-2: JSONL as canonical pending queue (SQLite deprecated for pending)
  P0-3: idempotency key + file-based processing lock
  P0-4: processed records carry execution metadata

Canonical path:
  /Users/loyuruan/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py

Usage:
  python3 skills/rainevo/scripts/memory_consolidation/fusion_write.py write "text" \
    --source-memory-id manual:xxx \
    --source-file manual \
    --source-type manual \
    --user-id shared

  python3 skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending
  python3 skills/rainevo/scripts/memory_consolidation/fusion_write.py enqueue "text" --source-memory-id xxx
  python3 skills/rainevo/scripts/memory_consolidation/fusion_write.py batch_from_file /path/to/input.jsonl
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import math
import os
import re
import sys
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, TypedDict

_SCRIPT_DIR = Path(__file__).resolve().parent
_WORKSPACE_ROOT = _SCRIPT_DIR.parents[3]

for _p in (str(_WORKSPACE_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from paths import WORKSPACE_ROOT
from recall_frequency_scorer import score_recall_hotspots
from promotion_gate import (
    append_promotion_proposal,
    build_promotion_suggestion,
    evaluate_promotion_candidate,
)
from skills.rainevo.scripts.memory_consolidation.interface_paths import (
    ensure_rainevo_state_dir,
    get_dreams_dir,
    get_fusion_pending_queue,
    get_fusion_processed_queue,
    get_rainevo_state_dir,
)
from skills.rainevo.scripts.engine import engine_bin

sys.path.insert(0, str(_SCRIPT_DIR))

LOGGER = logging.getLogger("fusion_write")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

# ── Queue paths ──────────────────────────────────────────────────────────────

DREAMS_DIR = get_dreams_dir()
PENDING_QUEUE = get_fusion_pending_queue()
PROCESSED_QUEUE = get_fusion_processed_queue()
LOCK_FILE = get_rainevo_state_dir() / ".fusion_write.lock"
# SQLite kept only as audit/archive, NOT as pending retry source
_SQLITE_ARCHIVE = WORKSPACE_ROOT / "memory" / "fusion_outbox.sqlite"
RECALL_LOG_DIR = WORKSPACE_ROOT / "memory" / ".recall-log"
RECALL_LOOKBACK_DAYS = 7
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")

# ── Retry backoff constants ──────────────────────────────────────────────────
_BACKOFF_BASE_SECS = 5          # initial delay seconds
_BACKOFF_MAX_SECS = 300         # cap at 5 minutes
_BACKOFF_MULTIPLIER = 2.0       # exponential factor per retry
_JITTER_RATIO = 0.3            # ±15% random jitter
_OLLAMA_HEALTH_CHECK_ENABLED = False  # Ollama removed, Zhipu embedding via rainevo
_OLLAMA_HEALTH_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434") + "/api/tags"

# ── Fusion fitness constants ─────────────────────────────────────────────────
_FITNESS_RECALL_WEIGHT = 0.40
_FITNESS_FRESHNESS_WEIGHT = 0.25
_FITNESS_ACTIONABILITY_WEIGHT = 0.20
_FITNESS_COST_WEIGHT = 0.15
_FITNESS_COST_CAP = 500.0
_FITNESS_TOKEN_COST_MULTIPLIER = 1.5
_FITNESS_FRESHNESS_DECAY = 0.03
_HIGH_ACTIONABILITY_KEYWORDS = (
    "规则", "铁律", "必须", "禁止", "严禁", "务必", "流程", "步骤", "sop",
    "should", "must", "never", "required", "forbidden", "policy", "checklist",
)
_MEDIUM_ACTIONABILITY_KEYWORDS = (
    "可能", "也许", "考虑", "建议", "可选", "倾向", "可以", "maybe",
    "consider", "suggest", "optional", "should consider",
)


def _compute_backoff_delay(retry_count: int) -> float:
    """Exponential backoff with ±jitter, capped at _BACKOFF_MAX_SECS."""
    raw = _BACKOFF_BASE_SECS * (_BACKOFF_MULTIPLIER ** retry_count)
    capped = min(raw, _BACKOFF_MAX_SECS)
    jitter = capped * _JITTER_RATIO
    import random
    return capped + random.uniform(-jitter, jitter)


def _check_ollama_healthy() -> bool:
    """Return True if Ollama is reachable (or if check is disabled)."""
    if not _OLLAMA_HEALTH_CHECK_ENABLED:
        return True
    try:
        import urllib.request
        req = urllib.request.Request(
            _OLLAMA_HEALTH_URL,
            headers={"Content-Type": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


class FailureAnalysis(TypedDict, total=False):
    failure_reason: str
    recall_relevance_score: float
    content_overlap_score: float
    improvement_suggestion: str
    alternative_path: str


class FusionFitness(TypedDict, total=False):
    recall_relevance: float
    freshness: float
    actionability: float
    token_cost_estimate: float
    composite_score: float
    routing_tags: Dict[str, Any]


# ── Idempotency helpers ──────────────────────────────────────────────────────

def compute_idempotency_key(source_memory_id: str, text: str) -> str:
    """SHA256 of (source_memory_id + normalized text)."""
    content = f"{source_memory_id}::{text.strip()}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def load_processed_idempotency_keys() -> set:
    """Load all idempotency keys from processed queue for dedup."""
    keys: set = set()
    if not PROCESSED_QUEUE.exists():
        return keys
    try:
        for line in PROCESSED_QUEUE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if rec.get("_meta"):
                    continue
                key = rec.get("idempotency_key") or rec.get("_idempotency_key")
                if key:
                    keys.add(key)
                # Also index by source_memory_id for backward compat
                smid = rec.get("source_memory_id") or rec.get("entry", {}).get("source_memory_id")
                if smid:
                    keys.add(f"smid:{smid}")
            except json.JSONDecodeError:
                continue
    except Exception:
        pass
    return keys


def load_pending_source_memory_ids() -> set:
    """Load all source_memory_ids currently in pending queue."""
    ids: set = set()
    if not PENDING_QUEUE.exists():
        return ids
    try:
        for line in PENDING_QUEUE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                smid = rec.get("source_memory_id")
                if smid:
                    ids.add(smid)
            except json.JSONDecodeError:
                continue
    except Exception:
        pass
    return ids


# ── File lock for queue consumption ──────────────────────────────────────────

class QueueLock:
    """File-based lock to prevent concurrent queue consumption."""

    def __init__(self, lock_path: Path = LOCK_FILE):
        self._path = lock_path
        self._fd = None

    def __enter__(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._fd = open(self._path, "w")
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError):
            self._fd.close()
            self._fd = None
            raise RuntimeError("Another fusion_write process holds the queue lock")
        return self

    def __exit__(self, *exc):
        if self._fd:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except OSError:
                pass
            self._fd.close()
        return False


def _append_jsonl_record(path: Path, record: Dict[str, Any]) -> None:
    """Append a JSONL record durably."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _iter_jsonl_records(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    if not path.exists():
        return records
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            raw = line.strip()
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                records.append(record)
    except Exception:
        return records
    return records


# ── CLAIM-CONFIRM status helpers ─────────────────────────────────────────────

# Valid status transitions:
#   claim → confirmed  (审批通过)
#   claim → rejected   (审批拒绝, 直接 drop)
#   confirmed → completed  (fusion_write 执行完成)
# Legacy entries without "status" field → treated as "pending" and retained until review.

_VALID_TRANSITIONS: Dict[str, set] = {
    "pending": {"confirmed", "rejected"},
    "claim": {"confirmed", "rejected"},
    "confirmed": {"completed"},
    "rejected": set(),
    "completed": set(),
}


def get_effective_status(entry: Dict[str, Any]) -> str:
    """Return the status of a queue entry, defaulting legacy records to pending.

    Legacy records (pre-CLAIM-CONFIRM) have no ``status`` field. They still
    represent work in the pending queue, but must be reviewed/confirmed before
    retry processing writes them.
    """
    return str(entry.get("status") or "pending").strip().lower()


def validate_status_transition(current: str, target: str) -> bool:
    """Check if a status transition is valid."""
    allowed = _VALID_TRANSITIONS.get(current, set())
    return target in allowed


def update_queue_entry_status(
    target_keys: Set[str],
    new_status: str,
    review_note: str = "",
) -> Dict[str, Any]:
    """Update status of specific entries in the pending queue.

    Args:
        target_keys: Set of idempotency_keys to update.
        new_status: Target status (confirmed, rejected, completed).
        review_note: Optional review note.

    Returns:
        Dict with updated count, skipped count, and per-entry results.
    """
    try:
        with QueueLock():
            entries = _read_pending_entries()
            if not entries:
                return {"ok": True, "empty": True, "updated": 0, "skipped": 0, "results": []}

            remaining: List[Dict[str, Any]] = []
            results: List[Dict[str, Any]] = []
            updated = 0
            skipped = 0
            now_iso = datetime.now(timezone.utc).isoformat()

            for entry in entries:
                key = entry.get("idempotency_key", "")
                current_status = get_effective_status(entry)

                if key not in target_keys:
                    remaining.append(entry)
                    continue

                if not validate_status_transition(current_status, new_status):
                    remaining.append(entry)
                    skipped += 1
                    results.append({
                        "idempotency_key": key[:12],
                        "source_memory_id": entry.get("source_memory_id", ""),
                        "status": "skipped",
                        "reason": f"invalid transition: {current_status} → {new_status}",
                    })
                    continue

                entry["status"] = new_status
                if new_status == "confirmed":
                    entry["confirmed_time"] = now_iso
                elif new_status == "completed":
                    entry["executed_time"] = now_iso
                if review_note:
                    entry["review_note"] = review_note

                if new_status == "rejected":
                    # Drop rejected entries from queue
                    updated += 1
                    results.append({
                        "idempotency_key": key[:12],
                        "source_memory_id": entry.get("source_memory_id", ""),
                        "status": "rejected",
                        "review_note": review_note,
                    })
                else:
                    remaining.append(entry)
                    updated += 1
                    results.append({
                        "idempotency_key": key[:12],
                        "source_memory_id": entry.get("source_memory_id", ""),
                        "status": new_status,
                    })

            _rewrite_pending_queue(remaining)
            return {
                "ok": True, "empty": False,
                "updated": updated, "skipped": skipped,
                "results": results,
            }
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except Exception:
        return 0.0


@lru_cache(maxsize=1)
def _recall_hotspot_score_map() -> Dict[str, float]:
    scores: Dict[str, float] = {}
    for item in score_recall_hotspots():
        source_memory_id = str(item.get("source_memory_id") or "").strip()
        if not source_memory_id:
            continue
        scores[source_memory_id] = min(max(_safe_float(item.get("score")), 0.0), 1.0)
    return scores


def _parse_datetime(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except Exception:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _compute_actionability_score(text: str) -> float:
    text_lower = str(text or "").lower()
    if any(keyword in text_lower for keyword in _HIGH_ACTIONABILITY_KEYWORDS):
        return 0.9
    if any(keyword in text_lower for keyword in _MEDIUM_ACTIONABILITY_KEYWORDS):
        return 0.6
    return 0.2


def _fitness_route_for_score(composite_score: float) -> Dict[str, str]:
    """Map composite score to a write route.

    New entries store ``composite_score`` on a 0..1 scale; tolerate legacy or
    external callers that pass 0..100 scores.
    """
    score = _safe_float(composite_score)
    if score <= 1.0:
        high_threshold = 0.70
        medium_threshold = 0.50
    else:
        high_threshold = 70.0
        medium_threshold = 50.0

    if score >= high_threshold:
        return {"route": "wiki_first", "reason": "high_fitness"}
    if score >= medium_threshold:
        return {"route": "full_write", "reason": "medium_fitness"}
    return {"route": "skip", "reason": "low_fitness"}


def _compute_fitness(
    text: str,
    source_memory_id: str,
    created_at: Optional[str],
    *,
    now: Optional[datetime] = None,
) -> FusionFitness:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    created_dt = _parse_datetime(created_at)

    recall_relevance = _recall_hotspot_score_map().get(source_memory_id, 0.0)

    if created_dt is None:
        freshness = 1.0
    else:
        age_days = max((now_utc - created_dt).total_seconds() / 86400.0, 0.0)
        freshness = math.exp(-_FITNESS_FRESHNESS_DECAY * age_days)

    actionability = _compute_actionability_score(text)
    token_cost_estimate = len(str(text or "")) * _FITNESS_TOKEN_COST_MULTIPLIER
    cost_efficiency = 1.0 - min(token_cost_estimate / _FITNESS_COST_CAP, 1.0)

    composite_score = (
        _FITNESS_RECALL_WEIGHT * recall_relevance
        + _FITNESS_FRESHNESS_WEIGHT * freshness
        + _FITNESS_ACTIONABILITY_WEIGHT * actionability
        + _FITNESS_COST_WEIGHT * cost_efficiency
    )

    return FusionFitness(
        recall_relevance=round(recall_relevance, 4),
        freshness=round(freshness, 4),
        actionability=round(actionability, 4),
        token_cost_estimate=round(token_cost_estimate, 2),
        composite_score=round(composite_score, 4),
        routing_tags=_fitness_route_for_score(composite_score),
    )


def _tokenize_text(text: str) -> Set[str]:
    tokens: Set[str] = set()
    for raw_token in _TOKEN_RE.findall(str(text or "").lower()):
        token = raw_token.strip("_-")
        if not token:
            continue
        tokens.add(token)
        if all("\u4e00" <= ch <= "\u9fff" for ch in token) and len(token) > 1:
            for idx in range(len(token) - 1):
                tokens.add(token[idx : idx + 2])
    return tokens


def _jaccard_similarity(left: Set[str], right: Set[str]) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def _load_recent_recall_entries(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    now = now or datetime.now().astimezone()
    entries: List[Dict[str, Any]] = []
    for days_ago in range(RECALL_LOOKBACK_DAYS):
        day = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        log_path = RECALL_LOG_DIR / f"recall-{day}.jsonl"
        entries.extend(_iter_jsonl_records(log_path))
    return entries


def _path_hint_tokens(value: str) -> Set[str]:
    parts = re.split(r"[^A-Za-z0-9\u4e00-\u9fff]+", str(value or "").lower())
    return {part for part in parts if part}


def _build_memory_text_index() -> Dict[str, str]:
    text_index: Dict[str, str] = {}
    for record in _iter_jsonl_records(PENDING_QUEUE):
        source_memory_id = str(record.get("source_memory_id") or "").strip()
        text = str(record.get("text") or "").strip()
        if source_memory_id and text:
            text_index.setdefault(source_memory_id, text)

    for record in _iter_jsonl_records(PROCESSED_QUEUE):
        entry = record.get("entry") if isinstance(record.get("entry"), dict) else {}
        if not isinstance(entry, dict):
            entry = {}
        source_memory_id = str(
            record.get("source_memory_id")
            or entry.get("source_memory_id")
            or ""
        ).strip()
        text = str(entry.get("text") or record.get("text") or "").strip()
        if source_memory_id and text:
            text_index.setdefault(source_memory_id, text)
    return text_index


def _memory_tokens_for_recall_entry(
    entry: Dict[str, Any],
    text_index: Dict[str, str],
) -> Set[str]:
    source_memory_id = str(entry.get("source_memory_id") or "").strip()
    path = str(entry.get("path") or "").strip()
    tokens: Set[str] = set()
    if source_memory_id:
        tokens |= _tokenize_text(text_index.get(source_memory_id, ""))
        tokens |= _path_hint_tokens(source_memory_id)
    if path:
        tokens |= _path_hint_tokens(Path(path).name)
    return tokens


def _summarize_query_pattern_tokens(
    recall_entries: List[Dict[str, Any]],
    text_index: Dict[str, str],
) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for entry in recall_entries:
        query_hash = str(entry.get("query_hash") or "").strip()
        if not query_hash:
            continue
        grouped.setdefault(query_hash, []).append(entry)

    patterns: List[Dict[str, Any]] = []
    for query_hash, items in grouped.items():
        tokens: Set[str] = set()
        for item in items[:10]:
            tokens |= _memory_tokens_for_recall_entry(item, text_index)
        if not tokens:
            continue
        avg_score = sum(_safe_float(item.get("final_score")) for item in items) / max(len(items), 1)
        patterns.append(
            {
                "query_hash": query_hash,
                "tokens": tokens,
                "count": len(items),
                "avg_score": avg_score,
            }
        )

    patterns.sort(key=lambda item: (item["count"], item["avg_score"]), reverse=True)
    return patterns[:10]


def _normalize_failure_reasons(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _analyze_failure(
    entry: Dict[str, Any],
    *,
    failure_reasons: Optional[List[str]] = None,
    now: Optional[datetime] = None,
) -> FailureAnalysis:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    text = str(entry.get("text") or "")
    source_memory_id = str(entry.get("source_memory_id") or "").strip()
    entry_tokens = _tokenize_text(text)

    recall_score = 0.0
    try:
        hotspot_scores = _recall_hotspot_score_map()
        recall_score = hotspot_scores.get(source_memory_id, 0.0)
    except Exception:
        hotspot_scores = {}

    created_at = _parse_datetime(entry.get("created_at"))
    if created_at is None:
        age_days = 0.0
        age_score = 1.0
    else:
        age_days = max((now_utc - created_at).total_seconds() / 86400.0, 0.0)
        age_score = math.exp(-0.05 * age_days)

    text_index = _build_memory_text_index()
    recall_entries = _load_recent_recall_entries(now=now_utc.astimezone())
    content_overlap_score = 0.0
    for recall_entry in recall_entries:
        other_source_memory_id = str(recall_entry.get("source_memory_id") or "").strip()
        if not other_source_memory_id or other_source_memory_id == source_memory_id:
            continue
        other_score = hotspot_scores.get(other_source_memory_id, 0.0)
        if other_score <= 0:
            continue
        other_tokens = _memory_tokens_for_recall_entry(recall_entry, text_index)
        content_overlap_score = max(
            content_overlap_score,
            _jaccard_similarity(entry_tokens, other_tokens),
        )

    query_patterns = _summarize_query_pattern_tokens(recall_entries, text_index)
    query_pattern_score = 0.0
    for pattern in query_patterns:
        query_pattern_score = max(
            query_pattern_score,
            _jaccard_similarity(entry_tokens, pattern.get("tokens", set())),
        )

    failure_reason = "unknown"
    alternative_path = "skip"
    improvement_suggestion = "建议人工复核失败原因，并确认是否仍值得进入长期双写层。"

    if recall_score < 0.03:
        failure_reason = "recall_frequency_too_low"
        alternative_path = "wiki_first"
        improvement_suggestion = "近期 recall 热度过低，先沉淀到 wiki/raw 或专题文档，等待更多复用信号后再进入 fusion_write。"
    elif content_overlap_score < 0.2:
        failure_reason = "content_overlap_low"
        alternative_path = "defer"
        improvement_suggestion = "与近期高频 recall 主题重叠偏低，建议暂缓写入，补充更明确的复用场景或上下文后再重试。"
    elif age_score < 0.1:
        failure_reason = "age_too_old"
        alternative_path = "rewrite"
        improvement_suggestion = "候选条目创建时间较久，建议重写为更新版本，保留当前有效事实后再写入长期层。"
    elif query_pattern_score < 0.15:
        failure_reason = "query_pattern_mismatch"
        alternative_path = "defer"
        improvement_suggestion = "与近期 recall query pattern 匹配偏弱，建议改写为更贴近当前检索问题的表达，或等待更明确的召回需求。"

    if failure_reasons:
        improvement_suggestion = f"{improvement_suggestion} 最近错误: {'; '.join(str(item) for item in failure_reasons[:2])}"

    return FailureAnalysis(
        failure_reason=failure_reason,
        recall_relevance_score=round(recall_score, 4),
        content_overlap_score=round(content_overlap_score, 4),
        improvement_suggestion=improvement_suggestion,
        alternative_path=alternative_path,
    )


# ── Routing tags extraction (unchanged) ──────────────────────────────────────

def _generate_source_memory_id(
    source_type: str,
    source_file: str,
) -> str:
    """Generate a stable source_memory_id if not provided."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    short = os.urandom(4).hex()
    return f"{source_type}:{source_file}:{ts}:{short}"


def _extract_routing_tags_auto(text: str) -> Dict[str, Any]:
    """Auto-extract routing tags from text using simple heuristics."""
    tags: Dict[str, Any] = {
        "domain": "general",
        "topic": [],
        "type": "fact",
        "is_core": False,
    }

    text_lower = text.lower()

    domain_map = {
        "trading": ["交易", "买入", "卖出", "持仓", "止损", "头寸", "策略", "trade", "buy", "sell", "position", "stop"],
        "finance": ["财报", "估值", "营收", "利润", "股价", "市值", "financial", "revenue", "earnings", "stock"],
        "memory": ["记忆", "recall", "rainevo", "沉淀", "蒸馏"],
        "system": ["配置", "cron", "部署", "修复", "bug", "config", "deploy", "system"],
    }
    for domain, keywords in domain_map.items():
        if any(kw in text_lower for kw in keywords):
            tags["domain"] = domain
            break

    if any(w in text_lower for w in ["决定", "决策", "decision", "选中", "采用"]):
        tags["type"] = "decision"
    elif any(w in text_lower for w in ["感觉", "认为", "可能", "似乎", "opinion", "think", "probably"]):
        tags["type"] = "opinion"
    elif any(w in text_lower for w in ["流程", "步骤", "procedure", "workflow", "工作流"]):
        tags["type"] = "procedure"
    elif any(w in text_lower for w in ["事件", "发生", "发生了", "event", "发生"]):
        tags["type"] = "event"

    if any(w in text_lower for w in ["重要", "关键", "核心", "critical", "key", "important", "blocking"]):
        tags["is_core"] = True

    topic_keywords = {
        "tushare": ["tushare", "行情", "收盘"],
        "weibo": ["微博", "热搜", "超话"],
        "dxwx": ["大象无形", "情绪", "散户"],
        "rainevo": ["rainevo", "记忆", "recall", "fusion"],
        "feishu": ["飞书", "feishu", "文档"],
        "github": ["github", "pr", "issue"],
    }
    for topic, keywords in topic_keywords.items():
        if any(kw in text_lower for kw in keywords):
            tags["topic"].append(topic)

    tags["topic"] = list(set(tags["topic"]))
    return tags


# ── rainevo write ─────────────────────────────────────────────────────────────

def _slugify_rainevo_component(value: str, fallback: str = "memory") -> str:
    """Return a rainevo-safe slug component."""
    raw = str(value or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    if not slug:
        slug = fallback
    return slug[:96].strip("-") or fallback


def _conclusion_task_slug(task: str) -> str:
    """为 conclusion 文件名生成可读、限长的 task slug。

    区别于通用 _slugify_rainevo_component：
    - 保留中文（commit message 主题常含中文）
    - 剥离 commit 噪声前缀（auto:/feat:/fix:/scripts/cron/... 路径）
    - 限长 40 字符，避免文件名过长不可读
    """
    raw = str(task or "").strip()
    # 剥离 commit 类型/路径噪声前缀
    raw = re.sub(r"^(auto\s*[:：]\s*)?(feat|fix|chore|docs|refactor|test)\s*[\(（][^)）]*[\)）]\s*[:：]\s*", "", raw)
    raw = re.sub(r"^(auto\s*[:：]\s*)?", "", raw)
    raw = re.sub(r"^(scripts|skills|config|rules)/+", "", raw)
    raw = re.sub(r"^cron/no_agent/+", "", raw)
    raw = re.sub(r"\.(sh|py|md|yaml|yml)$", "", raw.strip())
    # slugify：保留中英文+数字，其余转 -
    slug = re.sub(r"[^\w\u4e00-\u9fff]+", "-", raw, flags=re.UNICODE).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:40].strip("-") or "task"



def _rainevo_slug_for_memory(source_memory_id: str, text: str) -> str:
    """Stable page slug for one fused memory unit."""
    base = _slugify_rainevo_component(source_memory_id, "memory")
    digest = hashlib.sha256(f"{source_memory_id}::{text.strip()}".encode("utf-8")).hexdigest()[:12]
    return f"rainevo/{base}-{digest}"


def _frontmatter_scalar(value: str) -> str:
    return json.dumps(str(value or ""), ensure_ascii=False)


def _frontmatter_list(values: List[str]) -> str:
    return "[" + ", ".join(json.dumps(str(v), ensure_ascii=False) for v in values if str(v or "").strip()) + "]"


def _build_rainevo_page_content(
    text: str,
    source_memory_id: str,
    source_file: str,
    source_type: str,
    user_id: str = "shared",
    created_at: Optional[str] = None,
    routing_tags: Optional[Dict[str, Any]] = None,
    agent_id: str = "",
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> str:
    """Build markdown page content with rainevo frontmatter."""
    routing_tags = routing_tags or _extract_routing_tags_auto(text)
    tags = ["rainevo", "fusion"]
    for key in ("domain", "topic", "type"):
        value = routing_tags.get(key) if isinstance(routing_tags, dict) else None
        values = value if isinstance(value, list) else [value]
        for item in values:
            token = _slugify_rainevo_component(str(item or ""), "")
            if token and token not in tags:
                tags.append(token)

    title_source = source_memory_id or (text.strip().splitlines()[0] if text.strip() else "rainevo memory")
    title = f"rainevo: {title_source}"[:120]
    created_at = created_at or datetime.now(timezone.utc).isoformat()
    metadata = dict(extra_metadata or {})
    metadata.update({
        "source_memory_id": source_memory_id,
        "source_file": source_file,
        "source_type": source_type,
        "user_id": user_id,
        "created_at": created_at,
        "routing_tags": routing_tags,
    })
    if agent_id:
        metadata["agent_id"] = agent_id

    frontmatter_lines = [
        "---",
        "type: note",
        f"title: {_frontmatter_scalar(title)}",
        f"tags: {_frontmatter_list(tags)}",
        f"source_memory_id: {_frontmatter_scalar(source_memory_id)}",
        f"source_file: {_frontmatter_scalar(source_file)}",
        f"source_type: {_frontmatter_scalar(source_type)}",
        f"user_id: {_frontmatter_scalar(user_id)}",
        f"created_at: {_frontmatter_scalar(created_at)}",
        f"metadata_json: {_frontmatter_scalar(json.dumps(metadata, ensure_ascii=False, sort_keys=True))}",
    ]
    if agent_id:
        frontmatter_lines.append(f"agent_id: {_frontmatter_scalar(agent_id)}")
    frontmatter_lines.append("auto_link: true")
    frontmatter_lines.append("---")

    body = text.strip()
    return "\n".join(frontmatter_lines) + "\n\n" + body + "\n"


def _write_to_rainevo(
    text: str,
    source_memory_id: str,
    source_file: str,
    source_type: str,
    user_id: str = "shared",
    routing_tags: Optional[Dict[str, Any]] = None,
    agent_id: str = "",
    extra_metadata: Optional[Dict[str, Any]] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Write a memory unit to rainevo via the local CLI."""
    import subprocess

    slug = _rainevo_slug_for_memory(source_memory_id, text)
    content = _build_rainevo_page_content(
        text=text,
        source_memory_id=source_memory_id,
        source_file=source_file,
        source_type=source_type,
        user_id=user_id,
        created_at=created_at,
        routing_tags=routing_tags,
        agent_id=agent_id,
        extra_metadata=extra_metadata,
    )
    cmd = [engine_bin(), "put", slug]
    env = os.environ.copy()
    env["PATH"] = "/Users/loyuruan/.hermes/venvs/hermes-runtime/bin:" + env.get("PATH", "")
    try:
        result = subprocess.run(
            cmd,
            input=content,
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(WORKSPACE_ROOT),
            env=env,
            check=False,
        )
        if result.returncode != 0:
            return {
                "ok": False,
                "slug": slug,
                "error": f"rainevo put failed: {(result.stderr or result.stdout or '').strip()[:300]}",
            }
        return {"ok": True, "slug": slug, "stdout": (result.stdout or "").strip()}
    except subprocess.TimeoutExpired:
        return {"ok": False, "slug": slug, "error": "rainevo put timeout"}
    except Exception as exc:
        return {"ok": False, "slug": slug, "error": str(exc)}


# Fan-out raw material lands in macraw (NOT macwiki). macwiki is the
# compiled-only vault; raw must live in macraw so wiki_compile picks it up
# and lands the compiled page in macwiki, then gbrain sync ingests macwiki.
# Mirrors the conclusion route (_write_conclusion_to_macraw) and the
# hermes-session provider fix (commit 2a3e6728).
_WIKI_RAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"
# conclusion (任务经验结晶) 作为 raw 原料写入 macraw，经 wiki 编译任务编进
# macwiki 的对应板块，再通过 gbrain sync 进 DB。不走 gbrain put，避免
# put_page 的 write-through 把文件落盘到 macwiki 根的 rainevo/ 非法目录。
_MACRAW_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw"
_CONCLUSION_MACRAW_DIR = _MACRAW_ROOT / "ai" / "raw" / "经验沉淀"
_WIKI_RAW_ROUTE_ALLOWLIST = {"wiki_first", "full_write"}
_DOMAIN_TO_WIKI_DOMAIN = {
    "finance": "finance",
    "supremeformless": "finance",
    "trading": "finance",
    "procedure": "procedures",
    "procedures": "procedures",
    "process": "procedures",
    "workflow": "procedures",
    "infra": "ai",
    "memory": "ai",
    "rainevo": "ai",
    "system": "ai",
    "ai": "ai",
    "general": "ai",
}


def _wiki_domain_for_entry(entry: Dict[str, Any], domain: Optional[str] = None) -> str:
    """Return the wiki domain directory for a queue entry."""
    candidates: List[str] = []
    if str(entry.get("domain") or "").strip():
        candidates.append(str(entry.get("domain")).strip())

    routing_tags = entry.get("routing_tags")
    if isinstance(routing_tags, dict):
        tag_domain = routing_tags.get("domain")
        if isinstance(tag_domain, list):
            candidates.extend(str(item).strip() for item in tag_domain if str(item or "").strip())
        elif str(tag_domain or "").strip():
            candidates.append(str(tag_domain).strip())

    if str(domain or "").strip():
        candidates.append(str(domain).strip())

    atoms = entry.get("atoms")
    if isinstance(atoms, list):
        for atom in atoms:
            if isinstance(atom, dict) and str(atom.get("domain") or "").strip():
                candidates.append(str(atom.get("domain")).strip())

    for candidate in candidates:
        normalized = _slugify_rainevo_component(candidate, "ai")
        mapped = _DOMAIN_TO_WIKI_DOMAIN.get(normalized)
        if mapped:
            return mapped
    return "ai"


def _safe_wiki_filename_component(value: Any, fallback: str = "item") -> str:
    """Return a filesystem-safe filename component while preserving stable keys."""
    raw = str(value or "").strip()
    if not raw:
        raw = fallback
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip(".-_")
    return (safe or fallback)[:120]


def _entry_sources_for_wiki(entry: Dict[str, Any]) -> List[str]:
    sources: List[str] = []
    for key in ("source_memory_id", "source_file", "task"):
        value = str(entry.get(key) or "").strip()
        if value and value not in sources:
            sources.append(value)
    return sources


def _entry_date_for_wiki(entry: Dict[str, Any]) -> str:
    for key in ("date", "created_at", "enqueued_at"):
        value = str(entry.get(key) or "").strip()
        if not value:
            continue
        parsed = _parse_datetime(value)
        if parsed:
            return parsed.date().isoformat()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return value
    return datetime.now(timezone.utc).date().isoformat()


def _entry_title_for_wiki(entry: Dict[str, Any], slug: str) -> str:
    if entry.get("type") == "conclusion" and str(entry.get("task") or "").strip():
        return f"任务经验结晶：{str(entry.get('task')).strip()}"
    text = _entry_text_for_processing(entry)
    first_line = next((line.strip("# ") for line in text.splitlines() if line.strip()), "")
    return (first_line or slug or "rainevo conclusion")[:120]


def _write_to_wiki_raw(
    entry: Dict[str, Any],
    slug: str,
    domain: Optional[str],
    routing_tags: Optional[Dict[str, Any]],
    *,
    root: Path = _WIKI_RAW_ROOT,
) -> Dict[str, Any]:
    """Fan out a high-value fused memory entry to wiki/<domain>/raw/."""
    routing_tags = routing_tags if isinstance(routing_tags, dict) else {}
    route = str(routing_tags.get("route") or "").strip()
    if route not in _WIKI_RAW_ROUTE_ALLOWLIST:
        return {"ok": True, "skipped": True, "reason": f"route={route or 'missing'}"}

    wiki_domain = _wiki_domain_for_entry(entry, domain)
    raw_dir = root / wiki_domain / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    date_str = _entry_date_for_wiki(entry)
    idempotency_key = str(entry.get("idempotency_key") or "").strip()
    if not idempotency_key:
        idempotency_key = compute_idempotency_key(
            _source_memory_id_for_entry(entry, _entry_text_for_processing(entry)),
            _entry_text_for_processing(entry),
        )
    filename = "_".join(
        [
            _safe_wiki_filename_component(idempotency_key, "key"),
            _safe_wiki_filename_component(slug.replace("/", "-"), "slug"),
            _safe_wiki_filename_component(date_str, "date"),
        ]
    ) + ".md"
    path = raw_dir / filename

    title = _entry_title_for_wiki(entry, slug)
    entry_type = str(entry.get("type") or routing_tags.get("type") or "memento").strip() or "memento"
    if entry_type not in {"memento", "conclusion"}:
        entry_type = "conclusion" if entry.get("type") == "conclusion" else "memento"
    sources = _entry_sources_for_wiki(entry)
    body = _entry_text_for_processing(entry).strip()

    frontmatter = "\n".join(
        [
            "---",
            f"title: {_frontmatter_scalar(title)}",
            f"domain: {_frontmatter_scalar(wiki_domain)}",
            f"date: {_frontmatter_scalar(date_str)}",
            f"sources: {_frontmatter_list(sources)}",
            f"type: {_frontmatter_scalar(entry_type)}",
            "---",
        ]
    )
    path.write_text(frontmatter + "\n\n" + body + "\n", encoding="utf-8")
    try:
        log_path = path.relative_to(WORKSPACE_ROOT)
    except ValueError:
        log_path = path
    LOGGER.info(
        "wiki raw write ok path=%s route=%s domain=%s",
        log_path,
        route,
        wiki_domain,
    )
    return {"ok": True, "path": str(path), "route": route, "domain": wiki_domain}


def _write_conclusion_to_macraw(entry: Dict[str, Any], text: str, smid: str) -> Dict[str, Any]:
    """Write a task conclusion to macraw as raw material for later wiki compile.

    Conclusions (review_gate crystallizations) are low-value runtime records.
    Instead of ``gbrain put`` (whose write-through pollutes the macwiki vault
    root with a non-canonical ``rainevo/`` directory), write them to macraw so
    the standard wiki compile pipeline picks them up and lands the compiled
    page in the correct macwiki domain/category.

    Returns a dict shaped like ``fusion_write``'s result so the pending-queue
    consumer treats it as a successful write.
    """
    task = str(entry.get("task") or "unknown-task").strip()
    date_str = str(entry.get("date") or datetime.now(timezone(timedelta(hours=8))).date().isoformat()).strip()
    task_slug = _conclusion_task_slug(task)

    _CONCLUSION_MACRAW_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"conclusion-{date_str}-{task_slug}.md"
    path = _CONCLUSION_MACRAW_DIR / filename

    atoms = entry.get("atoms") if isinstance(entry.get("atoms"), list) else []
    domains = sorted({str(a.get("domain") or "").strip() for a in atoms if isinstance(a, dict) and a.get("domain")})
    frontmatter = "\n".join([
        "---",
        f"title: {_frontmatter_scalar(f'任务经验结晶：{task}')}",
        "domain: ai",
        f"date: {_frontmatter_scalar(date_str)}",
        f"sources: {_frontmatter_list(['review_gate', 'auto_crystallize'])}",
        "type: conclusion",
        f"source_memory_id: {_frontmatter_scalar(smid)}",
        "---",
    ])
    body = text.strip()
    path.write_text(frontmatter + "\n\n" + body + "\n", encoding="utf-8")
    try:
        log_path = path.relative_to(WORKSPACE_ROOT)
    except ValueError:
        log_path = path
    LOGGER.info("conclusion macraw write ok path=%s task=%s", log_path, task_slug)
    return {
        "ok": True,
        "rainevo_ok": True,
        "rainevo": {"ok": True, "skip": True, "reason": "macraw_conclusion"},
        "write_status": "completed",
        "dual_write_status": "completed",
        "overall_status": "completed",
        "idempotency_key": str(entry.get("idempotency_key") or ""),
        "source_memory_id": smid,
        "macraw_path": str(path),
        "wiki_raw": {"ok": True, "skipped": True, "reason": "macraw_conclusion_route"},
    }


# ── Gbrain write status ──────────────────────────────────────────────────────

def _determine_write_status(rainevo_ok: bool) -> Tuple[str, bool]:
    """Return (status, is_success) for the rainevo-only write path."""
    if rainevo_ok:
        return "rainevo_success", True
    return "rainevo_failed", False


def _determine_overall_status(
    rainevo_ok: bool,
    *,
    already_processed: bool = False,
    retry_exhausted: bool = False,
) -> str:
    """Return SKILL.md-aligned overall status."""
    if retry_exhausted:
        return "failed"
    if already_processed or rainevo_ok:
        return "completed"
    return "degraded"


def _result_rainevo_ok(result: Dict[str, Any]) -> bool:
    """Return rainevo success from a result payload."""
    return bool(result.get("rainevo_ok", result.get("rainevo", {}).get("ok", False)))


def fusion_write(
    text: str,
    source_memory_id: str = "",
    source_file: str = "manual",
    source_type: str = "manual",
    user_id: str = "shared",
    created_at: Optional[str] = None,
    routing_tags: Optional[Dict[str, Any]] = None,
    agent_id: str = "",
    skip_idempotency_check: bool = False,
) -> Dict[str, Any]:
    """Write memory to rainevo.

    Returns dict with write_status plus dual_write_status as a legacy alias for
    older queue consumers.
    """
    if not text or not text.strip():
        return {"ok": False, "error": "empty text"}

    if not source_memory_id:
        source_memory_id = _generate_source_memory_id(source_type, source_file)

    if not created_at:
        created_at = datetime.now(timezone.utc).isoformat()

    # P0-3: compute idempotency key
    idempotency_key = compute_idempotency_key(source_memory_id, text)

    # P0-3: dedup check (unless explicitly skipped)
    if not skip_idempotency_check:
        processed_keys = load_processed_idempotency_keys()
        smid_tag = f"smid:{source_memory_id}"
        if idempotency_key in processed_keys or smid_tag in processed_keys:
            LOGGER.info(
                "Idempotency: skipping duplicate source_memory_id=%s key=%s",
                source_memory_id, idempotency_key[:12],
            )
            return {
                "ok": True,
                "idempotency_key": idempotency_key,
                "source_memory_id": source_memory_id,
                "source": "idempotent_hit",
                "write_status": "already_processed",
                "dual_write_status": "already_processed",
                "overall_status": "completed",
                "skip_reason": "duplicate",
                "rainevo_ok": True,
                "rainevo": {"ok": True, "skip": True},
            }

    rainevo_result = _write_to_rainevo(
        text, source_memory_id, source_file, source_type, user_id, routing_tags, agent_id, created_at=created_at
    )
    rainevo_ok = rainevo_result.get("ok", False)

    write_status, ok = _determine_write_status(rainevo_ok)
    overall_status = _determine_overall_status(rainevo_ok)

    now_iso = datetime.now(timezone.utc).isoformat()
    failure_reasons: List[str] = []
    if not rainevo_ok:
        failure_reasons.append(f"rainevo: {rainevo_result.get('error', 'unknown')}")

    return {
        "ok": ok,
        "write_status": write_status,
        "dual_write_status": write_status,
        "overall_status": overall_status,
        "idempotency_key": idempotency_key,
        "source_memory_id": source_memory_id,
        "routing_tags": routing_tags or _extract_routing_tags_auto(text),
        "rainevo_ok": rainevo_ok,
        "rainevo": rainevo_result,
        "failure_reasons": failure_reasons if failure_reasons else None,
        "processed_at": now_iso,
    }


# ── P0-2: JSONL canonical queue ──────────────────────────────────────────────

def _build_queue_entry(
    text: str,
    source_memory_id: str,
    source_file: str,
    source_type: str,
    user_id: str,
    created_at: Optional[str],
    routing_tags: Optional[Dict[str, Any]],
    agent_id: str,
) -> Dict[str, Any]:
    """Build a canonical pending-queue entry."""
    if not text or not text.strip():
        return {"error": "empty text"}

    if not source_memory_id:
        source_memory_id = _generate_source_memory_id(source_type, source_file)

    created_at = created_at or datetime.now(timezone.utc).isoformat()
    idempotency_key = compute_idempotency_key(source_memory_id, text)
    fitness = _compute_fitness(text, source_memory_id, created_at)
    promotion_gate = evaluate_promotion_candidate(source_memory_id)

    now_iso = datetime.now(timezone.utc).isoformat()
    entry: Dict[str, Any] = {
        "text": text,
        "source_memory_id": source_memory_id,
        "source_file": source_file,
        "source_type": source_type,
        "user_id": user_id,
        "created_at": created_at,
        "idempotency_key": idempotency_key,
        "fitness": fitness,
        "promotion_gate": promotion_gate,
        "enqueued_at": now_iso,
        "status": "claim",
        "claim_time": now_iso,
        "confirmed_time": None,
        "executed_time": None,
        "review_note": "",
    }
    if promotion_gate.get("should_promote"):
        entry["promotion_suggestion"] = build_promotion_suggestion(
            source_memory_id,
            text,
            evaluation=promotion_gate,
        )
    if routing_tags:
        entry["routing_tags"] = routing_tags
    if agent_id:
        entry["agent_id"] = agent_id
    return entry


def _detect_duplicate_reason(
    entry: Dict[str, Any],
    *,
    pending_entries: Optional[List[Dict[str, Any]]] = None,
    current_index: Optional[int] = None,
) -> Optional[str]:
    """Check whether an entry already exists in pending or processed."""
    source_memory_id = str(entry.get("source_memory_id", ""))
    idempotency_key = str(entry.get("idempotency_key", ""))

    if pending_entries is None:
        pending_smids = load_pending_source_memory_ids()
        if source_memory_id in pending_smids:
            return "already_pending"
    elif source_memory_id or idempotency_key:
        for idx, other in enumerate(pending_entries):
            if current_index is not None and idx == current_index:
                continue
            other_smid = str(other.get("source_memory_id", ""))
            other_key = str(other.get("idempotency_key", ""))
            if source_memory_id and other_smid == source_memory_id:
                return "already_pending"
            if idempotency_key and other_key == idempotency_key:
                return "already_pending"

    processed_keys = load_processed_idempotency_keys()
    smid_tag = f"smid:{source_memory_id}"
    if idempotency_key in processed_keys or smid_tag in processed_keys:
        return "already_processed"
    return None


def _append_review_note(entry: Dict[str, Any], note: str) -> None:
    """Append a semicolon-delimited review note without duplicating tokens."""
    note = str(note or "").strip()
    if not note:
        return

    current = str(entry.get("review_note") or "").strip()
    parts = [part.strip() for part in current.split(";") if part.strip()]
    if note not in parts:
        parts.append(note)
    entry["review_note"] = "; ".join(parts)


def _auto_validate_entry(
    entry: Dict[str, Any],
    *,
    pending_entries: Optional[List[Dict[str, Any]]] = None,
    current_index: Optional[int] = None,
    source_memory_id_missing: Optional[bool] = None,
) -> Optional[str]:
    """Return an auto-confirm rejection reason, or None when the entry passes.

    Validation may annotate ``review_note`` with non-blocking warnings.
    """
    text = _entry_text_for_processing(entry)
    if len(text.strip()) < 10:
        return "content_too_short"

    fitness = entry.get("fitness") if isinstance(entry.get("fitness"), dict) else {}
    if isinstance(fitness, dict) and "composite_score" in fitness:
        if _safe_float(fitness.get("composite_score")) < 0.15:
            return "low_composite_score"

    duplicate_reason = _detect_duplicate_reason(
        entry,
        pending_entries=pending_entries,
        current_index=current_index,
    )
    if duplicate_reason:
        return duplicate_reason

    entry_type = entry.get("type")
    if entry_type == "conclusion":
        has_domain = bool(entry.get("domain"))
        atoms = entry.get("atoms")
        if not has_domain and isinstance(atoms, list):
            has_domain = any(isinstance(atom, dict) and atom.get("domain") for atom in atoms)
        if not entry.get("task") or not has_domain:
            _append_review_note(entry, "invalid_conclusion_metadata")


    missing_source_memory_id = (
        source_memory_id_missing
        if source_memory_id_missing is not None
        else not entry.get("source_memory_id")
    )
    if entry.get("source_type") == "manual" and missing_source_memory_id:
        _append_review_note(entry, "warning: manual_without_source_memory_id")

    if len(text) > 2000:
        _append_review_note(entry, "long_content")

    return None


def _auto_confirm_rejection_reason(
    entry: Dict[str, Any],
    *,
    pending_entries: Optional[List[Dict[str, Any]]] = None,
    current_index: Optional[int] = None,
) -> Optional[str]:
    """Compatibility wrapper for the auto-confirm validation gate."""
    return _auto_validate_entry(
        entry,
        pending_entries=pending_entries,
        current_index=current_index,
    )


def auto_confirm_claim_entries() -> Dict[str, Any]:
    """Auto-confirm claim entries that pass lightweight quality gates."""
    try:
        with QueueLock():
            entries = _read_pending_entries()
            if not entries:
                return {"ok": True, "empty": True, "confirmed": 0, "rejected": 0, "skipped": 0, "results": []}

            remaining: List[Dict[str, Any]] = []
            results: List[Dict[str, Any]] = []
            confirmed = 0
            rejected = 0
            skipped = 0
            now_iso = datetime.now(timezone.utc).isoformat()

            for idx, entry in enumerate(entries):
                text = _entry_text_for_processing(entry)
                had_source_memory_id = bool(str(entry.get("source_memory_id") or "").strip())
                smid = _source_memory_id_for_entry(entry, text)
                key = str(entry.get("idempotency_key") or compute_idempotency_key(smid, text))
                if smid and entry.get("source_memory_id") != smid:
                    entry["source_memory_id"] = smid
                if key and entry.get("idempotency_key") != key:
                    entry["idempotency_key"] = key
                status = get_effective_status(entry)
                initial_review_note = str(entry.get("review_note") or "").strip()

                if status != "claim":
                    remaining.append(entry)
                    skipped += 1
                    results.append({
                        "idempotency_key": key[:12],
                        "source_memory_id": smid,
                        "status": "skipped",
                        "reason": f"status={status}",
                    })
                    continue

                reason = _auto_validate_entry(
                    entry,
                    pending_entries=entries,
                    current_index=idx,
                    source_memory_id_missing=not had_source_memory_id,
                )
                if reason:
                    entry["status"] = "rejected"
                    entry["rejected_time"] = now_iso
                    entry["review_note"] = f"auto-reject: {reason}"
                    rejected += 1
                    results.append({
                        "idempotency_key": key[:12],
                        "source_memory_id": smid,
                        "status": "rejected",
                        "reason": reason,
                    })
                    continue

                validation_review_note = str(entry.get("review_note") or "").strip()
                entry["status"] = "confirmed"
                entry["confirmed_time"] = now_iso
                entry["review_note"] = initial_review_note
                if validation_review_note != initial_review_note:
                    for note in [part.strip() for part in validation_review_note.split(";") if part.strip()]:
                        _append_review_note(entry, note)
                _append_review_note(entry, "auto-confirmed")
                remaining.append(entry)
                confirmed += 1
                results.append({
                    "idempotency_key": key[:12],
                    "source_memory_id": smid,
                    "status": "confirmed",
                })

            _rewrite_pending_queue(remaining)
            return {
                "ok": True,
                "empty": False,
                "confirmed": confirmed,
                "rejected": rejected,
                "skipped": skipped,
                "results": results,
            }
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}


def enqueue_fusion_candidate(
    text: str,
    source_memory_id: str = "",
    source_file: str = "manual",
    source_type: str = "manual",
    user_id: str = "shared",
    created_at: Optional[str] = None,
    routing_tags: Optional[Dict[str, Any]] = None,
    agent_id: str = "",
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Enqueue a candidate into the canonical JSONL pending queue.

    Returns the entry dict with idempotency_key and queue status.
    """
    entry_or_error = _build_queue_entry(
        text=text,
        source_memory_id=source_memory_id,
        source_file=source_file,
        source_type=source_type,
        user_id=user_id,
        created_at=created_at,
        routing_tags=routing_tags,
        agent_id=agent_id,
    )
    if "error" in entry_or_error:
        return {"ok": False, "error": entry_or_error["error"]}

    entry = entry_or_error
    idempotency_key = str(entry["idempotency_key"])
    source_memory_id = str(entry["source_memory_id"])

    try:
        with QueueLock():
            duplicate_reason = _detect_duplicate_reason(entry)
            if duplicate_reason:
                return {
                    "ok": True,
                    "skip_reason": duplicate_reason,
                    "source_memory_id": source_memory_id,
                    "idempotency_key": idempotency_key,
                    "entry": entry,
                    "dry_run": dry_run,
                }

            if dry_run:
                return {
                    "ok": True,
                    "dry_run": True,
                    "source_memory_id": source_memory_id,
                    "idempotency_key": idempotency_key,
                    "entry": entry,
                }

            _append_jsonl_record(PENDING_QUEUE, entry)
            promotion_suggestion = entry.get("promotion_suggestion")
            if isinstance(promotion_suggestion, dict):
                append_promotion_proposal(promotion_suggestion)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}

    LOGGER.info("Enqueued candidate smid=%s key=%s", source_memory_id, idempotency_key[:12])
    return {"ok": True, "source_memory_id": source_memory_id, "idempotency_key": idempotency_key, "entry": entry}


# ── P0-4: Processed queue with execution metadata ────────────────────────────

def _write_to_processed_queue(
    entry: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    """Append a processed record with full execution metadata."""
    now_iso = datetime.now(timezone.utc).isoformat()
    rainevo_ok = _result_rainevo_ok(result)
    overall_status = str(
        result.get(
            "overall_status",
            _determine_overall_status(rainevo_ok),
        )
    )
    processed_record: Dict[str, Any] = {
        "entry": entry,
        "fitness": result.get("fitness") or entry.get("fitness"),
        "rainevo_ok": rainevo_ok,
        "overall_status": overall_status,
        "failure_analysis": result.get("failure_analysis") or entry.get("failure_analysis"),
        "result": {
            "ok": result.get("ok", False),
            "write_status": result.get("write_status") or result.get("dual_write_status"),
            "dual_write_status": result.get("dual_write_status"),
            "overall_status": overall_status,
            "idempotency_key": result.get("idempotency_key"),
            "fitness": result.get("fitness") or entry.get("fitness"),
            "rainevo_ok": rainevo_ok,
            "failure_reasons": result.get("failure_reasons"),
            "failure_analysis": result.get("failure_analysis") or entry.get("failure_analysis"),
        },
        "processed_at": now_iso,
        "idempotency_key": result.get("idempotency_key", ""),
        "source_memory_id": entry.get("source_memory_id") or result.get("source_memory_id", ""),
    }

    _append_jsonl_record(PROCESSED_QUEUE, processed_record)


def _entry_text_for_processing(entry: Dict[str, Any]) -> str:
    """Return writeable text for supported pending-queue record shapes."""
    text = str(entry.get("text") or "").strip()
    if text:
        return text

    if entry.get("type") == "conclusion":
        atoms = entry.get("atoms")
        if isinstance(atoms, list):
            lines: List[str] = []
            for atom in atoms:
                if not isinstance(atom, dict):
                    continue
                content = str(atom.get("content") or "").strip()
                if not content:
                    continue
                domain = str(atom.get("domain") or entry.get("domain") or "").strip()
                prefix = f"[{domain}] " if domain else ""
                lines.append(f"- {prefix}{content}")
            if lines:
                task = str(entry.get("task") or "unknown-task").strip()
                date_str = str(entry.get("date") or "").strip()
                heading = f"# 任务经验结晶：{task}"
                if date_str:
                    heading += f"（{date_str}）"
                return heading + "\n" + "\n".join(lines)

    # NewsEvent: build summary from fields
    if entry.get("type") == "NewsEvent":
        parts: List[str] = []
        for key in ("title", "event", "theme", "risk", "reason", "sentiment"):
            val = str(entry.get(key) or "").strip()
            if val:
                parts.append(f"{key}: {val}")
        if parts:
            return "\n".join(parts)

    # unknown type: build summary from available fields
    if entry.get("type") == "unknown" or not entry.get("type"):
        parts = []
        for key, value in entry.items():
            if key in ("idempotency_key", "source_memory_id", "status", "type", "fitness",
                       "promotion_gate", "enqueued_at", "claim_time", "confirmed_time",
                       "executed_time", "review_note", "retry_count", "last_error",
                       "last_attempt_at", "failure_analysis", "gbrain_path", "auto_confirmed"):
                continue
            if not value:
                continue
            if isinstance(value, str) and len(value) > 200:
                parts.append(f"{key}: {value[:200]}...")
            elif isinstance(value, (list, dict)):
                parts.append(f"{key}: {json.dumps(value, ensure_ascii=False)[:200]}")
            else:
                parts.append(f"{key}: {value}")
        if parts:
            return "\n".join(parts[:10])

    return ""


def _source_memory_id_for_entry(entry: Dict[str, Any], fallback_text: str) -> str:
    """Return a stable source_memory_id without changing idempotency semantics."""
    existing = str(entry.get("source_memory_id") or "").strip()
    if existing:
        return existing

    if entry.get("type") == "conclusion":
        task = _slugify_rainevo_component(str(entry.get("task") or "task"), "task")
        date_str = _slugify_rainevo_component(str(entry.get("date") or "date"), "date")
        return f"conclusion:{date_str}:{task}"

    return _generate_source_memory_id(str(entry.get("source_type") or "manual"), str(entry.get("source_file") or "manual"))


def _routing_tags_for_entry(entry: Dict[str, Any], text: str) -> Dict[str, Any]:
    routing_tags = entry.get("routing_tags")
    if isinstance(routing_tags, dict):
        tags = dict(routing_tags)
    elif entry.get("type") == "conclusion":
        atoms = entry.get("atoms")
        domains = []
        if isinstance(atoms, list):
            domains = [str(atom.get("domain") or "").strip() for atom in atoms if isinstance(atom, dict)]
        domains = [item for item in domains if item]
        tags = {
            "domain": domains[0] if domains else "process",
            "topic": ["rainevo", "auto_crystallize"],
            "type": "conclusion",
            "is_core": True,
        }
    else:
        tags = _extract_routing_tags_auto(text)

    fitness = entry.get("fitness") if isinstance(entry.get("fitness"), dict) else {}
    fitness_routing = fitness.get("routing_tags") if isinstance(fitness, dict) else None
    if isinstance(fitness_routing, dict) and fitness_routing.get("route"):
        tags.setdefault("route", fitness_routing.get("route"))
        tags.setdefault("route_reason", fitness_routing.get("reason"))
    elif isinstance(fitness, dict) and "composite_score" in fitness:
        score = _safe_float(fitness.get("composite_score"))
        route_info = _fitness_route_for_score(score)
        tags.setdefault("route", route_info.get("route"))
        tags.setdefault("route_reason", route_info.get("reason"))
    return tags


# ── P0-2: retry_pending from JSONL only ──────────────────────────────────────

def _read_pending_entries() -> List[Dict[str, Any]]:
    """Read all entries from the canonical JSONL pending queue."""
    if not PENDING_QUEUE.exists():
        return []
    entries: List[Dict[str, Any]] = []
    for line in PENDING_QUEUE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def _rewrite_pending_queue(entries: List[Dict[str, Any]]) -> None:
    """Atomically rewrite the pending queue with only the remaining entries."""
    tmp_path = PENDING_QUEUE.with_suffix(".jsonl.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    # Atomic rename
    os.replace(str(tmp_path), str(PENDING_QUEUE))


def _process_pending_entries(
    max_retries: int,
    *,
    target_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Process pending entries atomically under the queue lock."""
    try:
        with QueueLock():
            entries = _read_pending_entries()
            if not entries:
                return {
                    "ok": True,
                    "empty": True,
                    "completed": 0,
                    "still_pending": 0,
                    "skipped_duplicates": 0,
                    "results": [],
                }

            processed_keys = load_processed_idempotency_keys()
            remaining: List[Dict[str, Any]] = []
            results_summary: List[Dict[str, Any]] = []
            completed = 0
            failed = 0
            still_pending = 0
            skipped_dup = 0

            for entry in entries:
                text_for_processing = _entry_text_for_processing(entry)
                smid = _source_memory_id_for_entry(entry, text_for_processing)
                retry_count = entry.get("retry_count", 0)
                idempotency_key = entry.get(
                    "idempotency_key",
                    compute_idempotency_key(smid, text_for_processing),
                )
                if idempotency_key and entry.get("idempotency_key") != idempotency_key:
                    entry["idempotency_key"] = idempotency_key
                entry_status = get_effective_status(entry)

                # ── CLAIM-CONFIRM status gate ──────────────────────────────────
                # Only confirmed entries may be processed. Legacy/no-status entries
                # are retained for review instead of bypassing the validation gate.
                # claim entries → not yet confirmed, keep waiting
                if entry_status == "claim":
                    remaining.append(entry)
                    still_pending += 1
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "awaiting_confirmation",
                        "overall_status": "degraded",
                    })
                    continue
                # rejected entries → drop from queue
                if entry_status == "rejected":
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "rejected_dropped",
                        "overall_status": "failed",
                    })
                    continue
                # completed entries that somehow remain → skip
                if entry_status == "completed":
                    remaining.append(entry)
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "already_completed",
                        "overall_status": "completed",
                    })
                    continue
                if entry_status != "confirmed":
                    remaining.append(entry)
                    still_pending += 1
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": f"awaiting_confirmation:{entry_status}",
                        "overall_status": "degraded",
                    })
                    continue

                if target_keys is not None and idempotency_key not in target_keys:
                    remaining.append(entry)
                    continue

                smid_tag = f"smid:{smid}"
                if idempotency_key in processed_keys or smid_tag in processed_keys:
                    skipped_dup += 1
                    LOGGER.info("Retry: skipping already-processed smid=%s", smid)
                    duplicate_result = {
                        "ok": True,
                        "write_status": "already_processed",
                        "dual_write_status": "already_processed",
                        "overall_status": "completed",
                        "idempotency_key": idempotency_key,
                        "source_memory_id": smid,
                        "rainevo_ok": True,
                        "failure_reasons": None,
                    }
                    _write_to_processed_queue(entry, duplicate_result)
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "already_processed",
                        "overall_status": "completed",
                    })
                    continue

                if retry_count >= max_retries:
                    failure_analysis = entry.get("failure_analysis") or _analyze_failure(
                        entry,
                        failure_reasons=(
                            _normalize_failure_reasons(entry.get("last_error"))
                            or ["exceeded max retries"]
                        ),
                    )
                    entry["failure_analysis"] = failure_analysis
                    failed_result = {
                        "ok": False,
                        "write_status": "exceeded_max_retries",
                        "dual_write_status": "exceeded_max_retries",
                        "overall_status": "failed",
                        "idempotency_key": idempotency_key,
                        "source_memory_id": smid,
                        "rainevo_ok": False,
                        "failure_reasons": ["exceeded max retries"],
                        "failure_analysis": failure_analysis,
                    }
                    _write_to_processed_queue(entry, failed_result)
                    failed += 1
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "failed",
                        "overall_status": "failed",
                        "dual_write_status": "exceeded_max_retries",
                        "failure_analysis": failure_analysis,
                    })
                    continue

                # ── Backoff delay check ──────────────────────────────────────────
                last_attempt_str = entry.get("last_attempt_at")
                if last_attempt_str:
                    last_attempt = _parse_datetime(last_attempt_str)
                    if last_attempt:
                        now_utc = datetime.now(timezone.utc)
                        elapsed = (now_utc - last_attempt).total_seconds()
                        backoff = _compute_backoff_delay(retry_count)
                        if elapsed < backoff:
                            LOGGER.info(
                                "Retry: smid=%s skip for now (elapsed=%.1fs < backoff=%.1fs, retry=%d)",
                                smid, elapsed, backoff, retry_count,
                            )
                            remaining.append(entry)
                            still_pending += 1
                            results_summary.append({
                                "smid": smid,
                                "idempotency_key": idempotency_key,
                                "status": "backoff_pending",
                                "overall_status": "degraded",
                                "backoff_secs": round(backoff - elapsed, 1),
                            })
                            continue

                # ── Ollama health pre-check ─────────────────────────────────────
                if not _check_ollama_healthy():
                    LOGGER.warning(
                        "Retry: smid=%s Ollama unavailable, re-queueing (retry=%d)",
                        smid, retry_count,
                    )
                    remaining.append(entry)
                    still_pending += 1
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "ollama_unavailable",
                        "overall_status": "degraded",
                    })
                    continue

                if not text_for_processing:
                    entry["retry_count"] = retry_count + 1
                    entry["last_error"] = ["empty text"]
                    entry["last_attempt_at"] = datetime.now(timezone.utc).isoformat()
                    remaining.append(entry)
                    still_pending += 1
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "still_pending",
                        "overall_status": "degraded",
                        "dual_write_status": "empty_text",
                    })
                    continue

                if not isinstance(entry.get("fitness"), dict):
                    entry["fitness"] = _compute_fitness(
                        text_for_processing,
                        smid,
                        entry.get("created_at") or entry.get("date"),
                    )
                routing_tags = _routing_tags_for_entry(entry, text_for_processing)

                # Conclusion (review_gate 任务经验结晶): write to macraw as raw
                # material instead of gbrain put. gbrain put's write-through
                # would land the file in macwiki/rainevo/ (a non-canonical
                # vault-root directory). macraw → wiki compile → macwiki 板块
                # → gbrain sync is the correct Dual Vault path.
                if entry.get("type") == "conclusion":
                    result = _write_conclusion_to_macraw(entry, text_for_processing, smid)
                else:
                    result = fusion_write(
                        text=text_for_processing,
                        source_memory_id=smid,
                        source_file=entry.get("source_file", "pending_fusion_write.jsonl"),
                        source_type=entry.get("source_type", entry.get("type", "manual")),
                        user_id=entry.get("user_id", "shared"),
                        created_at=entry.get("created_at"),
                        routing_tags=routing_tags,
                        agent_id=entry.get("agent_id", ""),
                        skip_idempotency_check=True,
                    )

                    if result.get("rainevo_ok"):
                        try:
                            wiki_result = _write_to_wiki_raw(
                                entry,
                                str(result.get("rainevo", {}).get("slug") or ""),
                                str(entry.get("domain") or routing_tags.get("domain") or ""),
                                routing_tags,
                            )
                            result["wiki_raw"] = wiki_result
                        except Exception as exc:
                            LOGGER.warning("wiki raw write failed smid=%s: %s", smid, exc)
                            result["wiki_raw"] = {"ok": False, "error": str(exc)}

                if result.get("ok"):
                    # Mark as completed in the result
                    result["claim_status"] = "completed"
                    result["executed_time"] = datetime.now(timezone.utc).isoformat()
                    _write_to_processed_queue(entry, result)
                    completed += 1
                    processed_keys.add(idempotency_key)
                    processed_keys.add(smid_tag)
                    results_summary.append({
                        "smid": smid,
                        "idempotency_key": idempotency_key,
                        "status": "completed",
                        "overall_status": result.get("overall_status"),
                        "dual_write_status": result.get("dual_write_status"),
                    })
                    continue

                entry["retry_count"] = retry_count + 1
                entry["last_error"] = result.get("failure_reasons")
                entry["last_attempt_at"] = datetime.now(timezone.utc).isoformat()
                entry["failure_analysis"] = _analyze_failure(
                    entry,
                    failure_reasons=_normalize_failure_reasons(result.get("failure_reasons")),
                )
                remaining.append(entry)
                still_pending += 1
                results_summary.append({
                    "smid": smid,
                    "idempotency_key": idempotency_key,
                    "status": "still_pending",
                    "overall_status": result.get("overall_status", "degraded"),
                    "dual_write_status": result.get("dual_write_status"),
                    "failure_analysis": entry.get("failure_analysis"),
                })

            _rewrite_pending_queue(remaining)
            return {
                "ok": True,
                "empty": False,
                "completed": completed,
                "failed": failed,
                "still_pending": still_pending,
                "skipped_duplicates": skipped_dup,
                "results": results_summary,
            }
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}


def cmd_retry_pending(args):
    """Retry pending entries from the canonical JSONL queue."""
    max_retries: int = args.max_retries if hasattr(args, "max_retries") and args.max_retries else 3
    summary = _process_pending_entries(max_retries=max_retries)
    if not summary.get("ok"):
        print(f"⚠️ {summary.get('error')}")
        return
    if summary.get("empty"):
        print("No pending entries to retry (queue is empty)")
        return

    for item in summary.get("results", []):
        smid = item.get("smid")
        status = item.get("status")
        dual_write_status = item.get("dual_write_status")
        overall_status = item.get("overall_status")
        print(f"- smid={smid}: status={status}, overall_status={overall_status}, dual_write_status={dual_write_status}")

    print(
        f"\n📊 Retry summary: {summary.get('completed', 0)} completed, "
        f"{summary.get('failed', 0)} failed, "
        f"{summary.get('still_pending', 0)} still pending, "
        f"{summary.get('skipped_duplicates', 0)} skipped (duplicate)"
    )
    print(json.dumps(summary.get("results", []), ensure_ascii=False, indent=2))


# ── CLI commands ──────────────────────────────────────────────────────────────

def _parse_routing_tags_arg(raw_value: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw_value:
        return None
    parsed = json.loads(raw_value)
    if not isinstance(parsed, dict):
        raise ValueError("routing_tags must be a JSON object")
    return parsed


def _target_result(summary: Dict[str, Any], idempotency_key: str) -> Optional[Dict[str, Any]]:
    for item in summary.get("results", []):
        if item.get("idempotency_key") == idempotency_key:
            return item
    return None


def cmd_write(args):
    try:
        routing_tags = _parse_routing_tags_arg(args.routing_tags)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"Error parsing routing_tags JSON: {e}")
        return

    enqueue_result = enqueue_fusion_candidate(
        text=args.text,
        source_memory_id=args.source_memory_id or "",
        source_file=args.source_file,
        source_type=args.source_type,
        user_id=args.user_id,
        routing_tags=routing_tags,
        agent_id=args.agent_id or "",
        dry_run=bool(getattr(args, "dry_run", False)),
    )
    print(json.dumps(enqueue_result, ensure_ascii=False, indent=2))
    if not enqueue_result.get("ok"):
        print(f"\n❌ Write enqueue failed: {enqueue_result.get('error')}")
        return

    if enqueue_result.get("dry_run"):
        print(f"\n🧪 Dry run only: validated entry for smid={enqueue_result.get('source_memory_id')}")
        return

    if enqueue_result.get("skip_reason"):
        print(f"\n🔄 Skipped: {enqueue_result.get('skip_reason')} (smid: {enqueue_result.get('source_memory_id')})")
        return

    idempotency_key = str(enqueue_result.get("idempotency_key", ""))
    summary = _process_pending_entries(max_retries=3, target_keys={idempotency_key})
    if not summary.get("ok"):
        print(f"\n⚠️ Write processing failed: {summary.get('error')}")
        return

    result = _target_result(summary, idempotency_key)
    print(json.dumps(result or summary, ensure_ascii=False, indent=2))
    if not result:
        print("\n⚠️ Write submitted but no targeted result was found in retry summary")
        return

    status = result.get("status", "unknown")
    overall_status = result.get("overall_status", "unknown")
    dual_write_status = result.get("dual_write_status", "unknown")
    if status == "completed":
        print(f"\n✅ Fusion write complete (smid: {result.get('smid')})")
    elif status == "already_processed":
        print(f"\n🔄 Already processed (smid: {result.get('smid')})")
    else:
        print(f"\n⚠️ Write incomplete (smid: {result.get('smid')})")
    print(f"   overall_status: {overall_status}")
    print(f"   dual_write_status: {dual_write_status}")


def cmd_enqueue(args):
    """Enqueue a candidate into the JSONL pending queue."""
    try:
        routing_tags = _parse_routing_tags_arg(args.routing_tags)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"Error parsing routing_tags JSON: {e}")
        return

    result = enqueue_fusion_candidate(
        text=args.text,
        source_memory_id=args.source_memory_id or "",
        source_file=args.source_file,
        source_type=args.source_type,
        user_id=args.user_id,
        routing_tags=routing_tags,
        agent_id=args.agent_id or "",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("ok"):
        reason = result.get("skip_reason")
        if reason:
            print(f"\n🔄 Skipped: {reason} (smid: {result.get('source_memory_id')})")
        else:
            print(f"\n📤 Enqueued (smid: {result.get('source_memory_id')})")
    else:
        print(f"\n❌ Enqueue failed: {result.get('error')}")


def cmd_batch_from_file(args):
    """Batch process entries from a JSONL file."""
    file_path = Path(args.file_path).expanduser()
    if not file_path.exists():
        print(f"Input file not found: {file_path}")
        return

    raw_lines = file_path.read_text(encoding="utf-8").splitlines()
    entries: List[Dict[str, Any]] = []
    for line_no, raw_line in enumerate(raw_lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"Skipping invalid JSON on line {line_no}: {exc}")
            entries.append({"raw_line": raw_line, "entry": None, "line_no": line_no})
            continue
        entries.append({"raw_line": raw_line, "entry": entry, "line_no": line_no})

    if not entries:
        print(f"Input file is empty: {file_path}")
        return

    failed_lines: List[str] = []
    target_keys: Set[str] = set()
    raw_by_key: Dict[str, str] = {}

    for item in entries:
        entry = item["entry"]
        if entry is None:
            failed_lines.append(item["raw_line"])
            continue

        try:
            enqueue_result = enqueue_fusion_candidate(
                text=entry.get("text", ""),
                source_memory_id=entry.get("source_memory_id", ""),
                source_file=entry.get("source_file", "manual"),
                source_type=entry.get("source_type", "manual"),
                user_id=entry.get("user_id", "shared"),
                created_at=entry.get("created_at"),
                routing_tags=entry.get("routing_tags"),
                agent_id=entry.get("agent_id", ""),
            )
        except Exception as exc:
            print(f"Failed to enqueue line {item['line_no']}: {exc}")
            failed_lines.append(item["raw_line"])
            continue

        if not enqueue_result.get("ok"):
            print(f"Failed to enqueue line {item['line_no']}: {enqueue_result.get('error')}")
            failed_lines.append(json.dumps(entry, ensure_ascii=False))
            continue

        if enqueue_result.get("skip_reason"):
            LOGGER.info(
                "Batch: skipping %s smid=%s",
                enqueue_result.get("skip_reason"),
                enqueue_result.get("source_memory_id"),
            )
            continue

        idempotency_key = str(enqueue_result.get("idempotency_key", ""))
        target_keys.add(idempotency_key)
        raw_by_key[idempotency_key] = item["raw_line"]

    summary = {"results": [], "completed": 0, "still_pending": 0}
    if target_keys:
        target_list = list(target_keys)
        batch_size = 3
        for batch_start in range(0, len(target_list), batch_size):
            batch_keys = set(target_list[batch_start:batch_start + batch_size])
            batch_summary = _process_pending_entries(max_retries=3, target_keys=batch_keys)
            summary["results"].extend(batch_summary.get("results", []))
            summary["completed"] += batch_summary.get("completed", 0)
            summary["still_pending"] += batch_summary.get("still_pending", 0)
            if not batch_summary.get("ok", True):
                print(f"Batch processing failed after enqueue: {batch_summary.get('error')}")

    for result in summary.get("results", []):
        if result.get("status") == "still_pending":
            raw_line = raw_by_key.get(str(result.get("idempotency_key", "")))
            if raw_line:
                failed_lines.append(raw_line)

    # Write remaining failures back to input file
    with file_path.open("w", encoding="utf-8") as f:
        for line in failed_lines:
            f.write(line.rstrip("\n") + "\n")

    total = len([e for e in entries if e["entry"] is not None])
    successful = summary.get("completed", 0)
    failed = len(failed_lines)
    print(f"总共 {total} 条，成功 {successful} 条，失败 {failed} 条")
    print(f"成功条目已写入 {PROCESSED_QUEUE}")


def cmd_status(args):
    """Show queue status."""
    pending = _read_pending_entries()
    processed_keys = load_processed_idempotency_keys()

    print(f"Pending queue ({PENDING_QUEUE}):")
    print(f"  Entries: {len(pending)}")
    retry_counts = [e.get("retry_count", 0) for e in pending]
    if retry_counts:
        print(f"  Retry counts: min={min(retry_counts)}, max={max(retry_counts)}, avg={sum(retry_counts)/len(retry_counts):.1f}")

    print(f"\nProcessed queue ({PROCESSED_QUEUE}):")
    print(f"  Unique keys tracked: {len(processed_keys)}")

    # Format breakdown
    try:
        old_fmt = 0
        new_fmt = 0
        if PROCESSED_QUEUE.exists():
            for line in PROCESSED_QUEUE.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    if rec.get("_meta"):
                        continue
                    if "entry" in rec and "result" in rec:
                        new_fmt += 1
                    else:
                        old_fmt += 1
                except json.JSONDecodeError:
                    continue
        print(f"  Format: {old_fmt} old (pre-P0), {new_fmt} new (P0-4 with metadata)")
    except Exception:
        pass

    print(f"\nSQLite archive ({_SQLITE_ARCHIVE}):")
    print(f"  Exists: {_SQLITE_ARCHIVE.exists()}")
    print(f"  Note: SQLite is DEPRECATED for pending; only used as archive")


def cmd_confirm(args):
    """Confirm one or more pending entries (claim → confirmed)."""
    target_keys = _parse_target_keys_arg(args.idempotency_keys)
    if not target_keys:
        print("No idempotency_keys specified. Use --idempotency-keys key1,key2,...")
        return

    review_note = args.review_note or ""
    result = update_queue_entry_status(target_keys, "confirmed", review_note)
    if not result.get("ok"):
        print(f"❌ {result.get('error')}")
        return
    if result.get("empty"):
        print("Pending queue is empty")
        return
    for item in result.get("results", []):
        print(f"  {item['idempotency_key']}: {item['status']}")
    print(f"\n✅ Confirmed {result.get('updated', 0)} entries, skipped {result.get('skipped', 0)}")


def cmd_reject(args):
    """Reject one or more pending entries (claim → rejected, drop from queue)."""
    target_keys = _parse_target_keys_arg(args.idempotency_keys)
    if not target_keys:
        print("No idempotency_keys specified. Use --idempotency-keys key1,key2,...")
        return

    review_note = args.review_note or ""
    result = update_queue_entry_status(target_keys, "rejected", review_note)
    if not result.get("ok"):
        print(f"❌ {result.get('error')}")
        return
    if result.get("empty"):
        print("Pending queue is empty")
        return
    for item in result.get("results", []):
        print(f"  {item['idempotency_key']}: {item['status']}")
    print(f"\n🗑️ Rejected {result.get('updated', 0)} entries, skipped {result.get('skipped', 0)}")


def cmd_auto_confirm(args):
    """Auto-confirm claim entries that pass lightweight validation gates."""
    result = auto_confirm_claim_entries()
    if not result.get("ok"):
        print(f"❌ {result.get('error')}")
        return
    if result.get("empty"):
        print("Pending queue is empty")
        return

    for item in result.get("results", []):
        key = item.get("idempotency_key", "")
        status = item.get("status", "")
        reason = item.get("reason")
        if reason:
            print(f"  {key}: {status} ({reason})")
        else:
            print(f"  {key}: {status}")

    print(
        f"\n📊 auto_confirm summary: confirmed {result.get('confirmed', 0)} / "
        f"rejected {result.get('rejected', 0)} / skipped {result.get('skipped', 0)}"
    )


def cmd_review(args):
    """List entries awaiting review (status=claim)."""
    entries = _read_pending_entries()
    claim_entries = [e for e in entries if get_effective_status(e) == "claim"]
    confirmed_entries = [e for e in entries if get_effective_status(e) == "confirmed"]

    if not claim_entries and not confirmed_entries:
        print("No entries awaiting review")
        return

    if claim_entries:
        print(f"📋 Entries awaiting confirmation ({len(claim_entries)}):\n")
        for i, entry in enumerate(claim_entries, 1):
            key = entry.get("idempotency_key", "")[:12]
            smid = entry.get("source_memory_id", "")
            text = entry.get("text", "")[:80]
            claim_time = entry.get("claim_time", "")
            fitness = entry.get("fitness", {}).get("composite_score", "N/A")
            print(f"  {i}. [{key}] smid={smid}")
            print(f"     text: {text}...")
            print(f"     claim_time: {claim_time}")
            print(f"     fitness: {fitness}")
            print(f"     idempotency_key: {entry.get('idempotency_key', '')}")
            print()

    if confirmed_entries:
        print(f"✅ Entries confirmed (ready for processing) ({len(confirmed_entries)}):\n")
        for i, entry in enumerate(confirmed_entries, 1):
            key = entry.get("idempotency_key", "")[:12]
            smid = entry.get("source_memory_id", "")
            text = entry.get("text", "")[:80]
            print(f"  {i}. [{key}] smid={smid}")
            print(f"     text: {text}...")
            print()


def _parse_target_keys_arg(raw_value: Optional[str]) -> Set[str]:
    """Parse comma-separated idempotency_keys from CLI arg."""
    if not raw_value:
        return set()
    return {k.strip() for k in raw_value.split(",") if k.strip()}


def cmd_check_wiki_out(args) -> None:
    """Check wiki raw fan-out directories are writable."""
    domains = ["ai", "finance", "procedures"]
    results: List[Dict[str, Any]] = []
    for domain in domains:
        raw_dir = _WIKI_RAW_ROOT / domain / "raw"
        try:
            raw_dir.mkdir(parents=True, exist_ok=True)
            test_path = raw_dir / ".fusion_write_check.tmp"
            if not getattr(args, "dry_run", False):
                test_path.write_text("ok\n", encoding="utf-8")
                test_path.unlink(missing_ok=True)
            results.append({"domain": domain, "path": str(raw_dir), "writable": True})
        except Exception as exc:
            results.append({"domain": domain, "path": str(raw_dir), "writable": False, "error": str(exc)})

    for result in results:
        status = "ok" if result.get("writable") else "failed"
        print(f"wiki raw check {status}: domain={result.get('domain')} path={result.get('path')}")
        if result.get("error"):
            print(f"  error: {result.get('error')}")

    if not all(item.get("writable") for item in results):
        raise SystemExit(1)


def cmd_auto_crystallize(args) -> None:
    """Compatibility wrapper: enqueue task conclusions via auto_crystallize."""
    from skills.rainevo.scripts.memory_consolidation.auto_crystallize import _parse_conclusions, crystallize

    result = crystallize(
        task=args.task,
        verdict=args.verdict,
        conclusions=_parse_conclusions(args.conclusions),
        domain=args.domain,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    ensure_rainevo_state_dir()
    parser = argparse.ArgumentParser(description="Fusion Write - rainevo-backed rainevo writes")
    parser.add_argument(
        "--auto-crystallize",
        action="store_true",
        help="Enqueue task pass conclusions via auto_crystallize, then exit",
    )
    parser.add_argument("--task", help="Task name for --auto-crystallize")
    parser.add_argument("--verdict", choices=["pass", "pass-with-note"], help="Verdict for --auto-crystallize")
    parser.add_argument("--conclusions", help="Semicolon-separated conclusions for --auto-crystallize")
    parser.add_argument("--domain", choices=["supremeformless", "process", "infra"], help="Domain for --auto-crystallize")
    subparsers = parser.add_subparsers(dest="command")

    # write
    write_p = subparsers.add_parser("write", help="Enqueue then immediately process a single rainevo write")
    write_p.add_argument("text", help="Memory text to write")
    write_p.add_argument("--source-memory-id", default="", help="Stable provenance ID")
    write_p.add_argument("--source-file", default="manual", help="Source file identifier")
    write_p.add_argument("--source-type", default="manual", help="Source type: daily_memory|memory_md|weekly_distill|event|manual")
    write_p.add_argument("--user-id", default="shared")
    write_p.add_argument("--routing-tags", help="JSON object with routing tags")
    write_p.add_argument("--agent-id", default="", help="Source agent ID")
    write_p.add_argument("--dry-run", action="store_true", help="Validate and run idempotency checks without writing rainevo")
    write_p.set_defaults(func=cmd_write)

    # enqueue
    enqueue_p = subparsers.add_parser("enqueue", help="Enqueue candidate into JSONL pending queue")
    enqueue_p.add_argument("text", help="Memory text to enqueue")
    enqueue_p.add_argument("--source-memory-id", default="", help="Stable provenance ID")
    enqueue_p.add_argument("--source-file", default="manual")
    enqueue_p.add_argument("--source-type", default="manual")
    enqueue_p.add_argument("--user-id", default="shared")
    enqueue_p.add_argument("--routing-tags", help="JSON object with routing tags")
    enqueue_p.add_argument("--agent-id", default="")
    enqueue_p.set_defaults(func=cmd_enqueue)

    # retry_pending (JSONL only)
    retry_p = subparsers.add_parser("retry_pending", help="Retry pending entries from JSONL queue (NOT SQLite)")
    retry_p.add_argument("--max-retries", type=int, default=3, help="Max retries per entry")
    retry_p.set_defaults(func=cmd_retry_pending)

    # batch_from_file
    batch_p = subparsers.add_parser("batch_from_file", help="Batch write from JSONL file")
    batch_p.add_argument("file_path", help="Path to JSONL file")
    batch_p.set_defaults(func=cmd_batch_from_file)

    # status
    status_p = subparsers.add_parser("status", help="Show queue status")
    status_p.set_defaults(func=cmd_status)

    # confirm (CLAIM-CONFIRM)
    confirm_p = subparsers.add_parser("confirm", help="Confirm entries (claim → confirmed)")
    confirm_p.add_argument("--idempotency-keys", required=True, help="Comma-separated idempotency keys")
    confirm_p.add_argument("--review-note", default="", help="Optional review note")
    confirm_p.set_defaults(func=cmd_confirm)

    # reject (CLAIM-CONFIRM)
    reject_p = subparsers.add_parser("reject", help="Reject entries (claim → rejected, drop)")
    reject_p.add_argument("--idempotency-keys", required=True, help="Comma-separated idempotency keys")
    reject_p.add_argument("--review-note", default="", help="Optional review note")
    reject_p.set_defaults(func=cmd_reject)

    # auto_confirm (CLAIM-CONFIRM)
    auto_confirm_p = subparsers.add_parser("auto_confirm", help="Auto-confirm valid claim entries and reject invalid ones")
    auto_confirm_p.set_defaults(func=cmd_auto_confirm)

    # review (CLAIM-CONFIRM)
    review_p = subparsers.add_parser("review", help="List entries awaiting review (status=claim)")
    review_p.set_defaults(func=cmd_review)

    # check-wiki-out
    wiki_p = subparsers.add_parser("check-wiki-out", help="Check wiki raw fan-out directories are writable")
    wiki_p.add_argument("--dry-run", action="store_true", help="Create directories but skip test-file write")
    wiki_p.set_defaults(func=cmd_check_wiki_out)

    args = parser.parse_args()
    if args.auto_crystallize:
        missing = [name for name in ("task", "verdict", "conclusions", "domain") if not getattr(args, name)]
        if missing:
            parser.error(f"--auto-crystallize requires: {', '.join('--' + item for item in missing)}")
        cmd_auto_crystallize(args)
        return
    if not args.command:
        parser.print_help()
        sys.exit(1)
    args.func(args)


if __name__ == "__main__":
    main()
