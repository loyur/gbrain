#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Procedure Evolution - Failure-driven procedural memory improvement.

借鉴 Mengram evolution.py 的 Failure-Driven Evolution 机制，在 rainevo 中实现：
1. 失败检测（detect_failure）
2. Episode 关联 Procedure（link_episode_to_procedure）
3. 失败驱动的 Procedure 进化（evolve_on_failure）
4. Pattern Detection（2+ 相似 episodes → 自动提取 procedure / suggestion）

存储：独立 JSONL 文件
- skills/rainevo/procedures/procedures.jsonl
- skills/rainevo/procedures/episodes.jsonl
- skills/rainevo/procedures/evolution_log.jsonl
- skills/rainevo/procedures/pattern_suggestions.jsonl

不依赖 ontology schema 扩展，fail-open 设计。

路径: skills/rainevo/scripts/memory_consolidation/procedure_evolution.py
"""

from __future__ import annotations

import fcntl
import json
import logging
import math
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── 路径 ──────────────────────────────────────────────────────────────────────
_THIS_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = _THIS_DIR.parents[3]
PROCEDURES_DIR = WORKSPACE_ROOT / "skills" / "rainevo" / "procedures"
PROCEDURES_FILE = PROCEDURES_DIR / "procedures.jsonl"
EPISODES_FILE = PROCEDURES_DIR / "episodes.jsonl"
EVOLUTION_LOG_FILE = PROCEDURES_DIR / "evolution_log.jsonl"
PATTERN_SUGGESTIONS_FILE = PROCEDURES_DIR / "pattern_suggestions.jsonl"
PROCEDURES_FILE = PROCEDURES_DIR / "procedures.jsonl"
EPISODES_FILE = PROCEDURES_DIR / "episodes.jsonl"
EVOLUTION_LOG_FILE = PROCEDURES_DIR / "evolution_log.jsonl"
PATTERN_SUGGESTIONS_FILE = PROCEDURES_DIR / "pattern_suggestions.jsonl"

LOGGER = logging.getLogger("procedure_evolution")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

# ── Failure Indicators（直接复用 Mengram evolution.py）─────────────────────────
FAILURE_INDICATORS = [
    "failed", "failure", "error", "broke", "crash", "crashed",
    "bug", "issue", "problem", "exception", "timeout", "timed out",
    "doesn't work", "didn't work", "not working", "stopped working",
    "couldn't", "unable to", "can't", "cannot", "rejected", "denied",
    "500", "404", "403", "rollback", "reverted", "downtime",
    "lost data", "corrupted", "panic", "segfault", "oom", "out of memory",
    "killed", "aborted", "hung", "stuck", "deadlock", "memory leak",
]

FAILURE_NEGATORS = [
    "fixed", "resolved", "solved", "no error", "worked", "works now",
    "succeeded", "recovered", "passing", "no issues", "successful",
]

# ── LLM Prompt ────────────────────────────────────────────────────────────────
EVOLVE_ON_FAILURE_PROMPT = """You are a procedure improvement assistant. A user followed a procedure but it failed.

PROCEDURE: {procedure_name}
TRIGGER: {trigger_condition}
CURRENT STEPS:
{steps_text}

FAILURE EPISODE:
- Summary: {episode_summary}
- Context: {episode_context}
- Outcome: {episode_outcome}
- Failed at step: {failed_at_step}

Analyze what went wrong and produce an improved version of the procedure.
You may add steps, remove steps, reorder steps, or modify existing steps.
Keep the procedure practical and concise.

Return ONLY valid JSON (no markdown, no explanation):
{{"new_steps": [...], "new_trigger": "...", "change_type": "...", "change_description": "...", "diff": {{"added":[], "removed":[], "modified":[]}}}}"""

DETECT_PATTERN_PROMPT = """Analyze these episodes and extract a common repeatable procedure if one exists.

EPISODES:
{episodes_text}

Rules:
- Extract a procedure if there is a clear repeatable pattern across 2+ episodes
- The procedure must have 2+ concrete steps
- Name it descriptively
- Focus on ACTIONS the user took
- confidence: 0.8+ = clear repeated workflow, 0.6-0.8 = likely, 0.4-0.6 = possible, <0.4 = skip

Return JSON:
{{"procedure": {{"name": "...", "trigger": "...", "steps": [...], "confidence": 0.0}}}}"""


# ═══════════════════════════════════════════════════════════════════════════════
# 存储层（JSONL）
# ═══════════════════════════════════════════════════════════════════════════════

def _ensure_dirs() -> None:
    PROCEDURES_DIR.mkdir(parents=True, exist_ok=True)


def _append_jsonl(path: Path, record: dict) -> None:
    _ensure_dirs()
    with open(path, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _read_jsonl(path: Path) -> List[dict]:
    if not path.exists():
        return []
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return records


def _gen_id(prefix: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:8]
    return f"{prefix}-{ts}-{short}"


# ═══════════════════════════════════════════════════════════════════════════════
# 核心函数
# ═══════════════════════════════════════════════════════════════════════════════

def detect_failure(text: str) -> bool:
    """检测文本中是否包含失败描述。

    用 FAILURE_INDICATORS 列表匹配，同时用 FAILURE_NEGATORS 抵消。
    处理三种情况：
    1. indicator 被 negator 包含（如 "issue" 在 "no issues" 内）→ 被抵消
    2. negator 在 indicator 之后出现 → 被抵消（已修复）
    3. 否则 → 确认失败

    Args:
        text: 待检测文本

    Returns:
        True if failure detected and not negated
    """
    if not text:
        return False

    text_lower = text.lower()

    # 找所有 indicator 及其 span
    indicator_spans: List[Tuple[int, int]] = []
    for kw in FAILURE_INDICATORS:
        pos = text_lower.find(kw)
        if pos != -1:
            indicator_spans.append((pos, pos + len(kw)))

    if not indicator_spans:
        return False

    # 找所有 negator 及其 span
    negator_spans: List[Tuple[int, int]] = []
    for kw in FAILURE_NEGATORS:
        pos = text_lower.find(kw)
        if pos != -1:
            negator_spans.append((pos, pos + len(kw)))

    if not negator_spans:
        return True

    # 检查每个 indicator 是否被某个 negator 抵消
    unredeemed_indicators = 0
    for i_start, i_end in indicator_spans:
        redeemed = False
        for n_start, n_end in negator_spans:
            # negator 包含 indicator（如 "no issues" 包含 "issue"）
            if n_start <= i_start and n_end >= i_end:
                redeemed = True
                break
            # negator 在 indicator 之后（如 "error...fixed"）
            if n_start >= i_end:
                redeemed = True
                break
        if not redeemed:
            unredeemed_indicators += 1

    return unredeemed_indicators > 0


def create_episode(
    summary: str,
    context: str = "",
    outcome: str = "failure",
    failed_at_step: Optional[int] = None,
    linked_procedure_id: Optional[str] = None,
    source_date: str = "",
) -> dict:
    """创建 failure episode 节点。

    Returns:
        episode dict
    """
    now = datetime.now(timezone.utc)
    episode = {
        "id": _gen_id("ep"),
        "type": "episode",
        "summary": summary,
        "context": context,
        "outcome": outcome,
        "failed_at_step": failed_at_step,
        "linked_procedure_id": linked_procedure_id,
        "source_date": source_date or now.strftime("%Y-%m-%d"),
        "created": now.isoformat(),
    }
    _append_jsonl(EPISODES_FILE, episode)
    LOGGER.info("created episode %s: %.60s", episode["id"], summary)
    return episode


def create_procedure(
    name: str,
    trigger: str,
    steps: List[Dict[str, Any]],
    source_episode_id: Optional[str] = None,
) -> dict:
    """创建初始 procedure。

    Returns:
        procedure dict
    """
    now = datetime.now(timezone.utc)
    proc = {
        "id": _gen_id("proc"),
        "name": name,
        "trigger": trigger,
        "steps": steps,
        "version": 1,
        "parent_id": None,
        "evolved_from_episode": source_episode_id,
        "success_count": 0,
        "fail_count": 0,
        "is_current": True,
        "created": now.isoformat(),
        "updated": now.isoformat(),
    }
    _append_jsonl(PROCEDURES_FILE, proc)
    LOGGER.info("created procedure %s v%d: %s", proc["id"], proc["version"], name)
    return proc


def get_procedure(procedure_id: str) -> Optional[dict]:
    """读取 procedure by ID（取最新版本）。"""
    for rec in reversed(_read_jsonl(PROCEDURES_FILE)):
        if rec.get("id") == procedure_id:
            return rec
    return None


def get_current_procedure_by_topic(topic: str) -> Optional[dict]:
    """按 topic/name 模糊匹配查找当前 procedure。

    用于从 episode topic 反查 related procedure。
    """
    topic_lower = topic.lower().strip()
    if not topic_lower:
        return None

    best: Optional[dict] = None
    best_score = 0
    for rec in _read_jsonl(PROCEDURES_FILE):
        if not rec.get("is_current", True):
            continue
        name_lower = rec.get("name", "").lower()
        trigger_lower = rec.get("trigger", "").lower()
        # 简单关键词重叠评分
        topic_words = set(re.findall(r'\w+', topic_lower))
        name_words = set(re.findall(r'\w+', name_lower + " " + trigger_lower))
        overlap = len(topic_words & name_words)
        if overlap > best_score:
            best_score = overlap
            best = rec
    return best if best_score >= 1 else None


def get_episode(episode_id: str) -> Optional[dict]:
    """读取 episode by ID。"""
    for rec in reversed(_read_jsonl(EPISODES_FILE)):
        if rec.get("id") == episode_id:
            return rec
    return None


def link_episode_to_procedure(
    episode_id: str,
    procedure_id: str,
    failed_at_step: Optional[int] = None,
) -> None:
    """将 episode 关联到 procedure。

    写入 relation 记录到 episodes.jsonl。
    """
    episode = get_episode(episode_id)
    if not episode:
        LOGGER.warning("episode %s not found, skip link", episode_id)
        return

    episode["linked_procedure_id"] = procedure_id
    if failed_at_step is not None:
        episode["failed_at_step"] = failed_at_step

    # 追加 link 记录（保持 JSONL append-only 语义）
    link_record = {
        "op": "link",
        "episode_id": episode_id,
        "procedure_id": procedure_id,
        "failed_at_step": failed_at_step,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    _append_jsonl(EPISODES_FILE, link_record)
    LOGGER.info("linked episode %s → procedure %s", episode_id, procedure_id)


def _current_procedures() -> List[dict]:
    """重建当前 procedures 视图（处理 append-only update op）。"""
    state: Dict[str, dict] = {}
    for rec in _read_jsonl(PROCEDURES_FILE):
        if not isinstance(rec, dict):
            continue
        if rec.get("op") == "update":
            pid = str(rec.get("id") or "").strip()
            if pid and pid in state:
                props = rec.get("properties") or {}
                if isinstance(props, dict):
                    state[pid].update(props)
                ts = rec.get("timestamp")
                if ts:
                    state[pid]["updated"] = ts
            continue
        pid = str(rec.get("id") or "").strip()
        if pid:
            state[pid] = dict(rec)
    return [p for p in state.values() if p.get("is_current", True)]


def _current_episodes() -> List[dict]:
    """重建当前 episodes 视图（处理 append-only link op）。"""
    state: Dict[str, dict] = {}
    for rec in _read_jsonl(EPISODES_FILE):
        if not isinstance(rec, dict):
            continue
        if rec.get("op") == "link":
            eid = str(rec.get("episode_id") or "").strip()
            if eid and eid in state:
                state[eid]["linked_procedure_id"] = rec.get("procedure_id")
                if rec.get("failed_at_step") is not None:
                    state[eid]["failed_at_step"] = rec.get("failed_at_step")
            continue
        if rec.get("type") != "episode":
            continue
        eid = str(rec.get("id") or "").strip()
        if eid:
            state[eid] = dict(rec)
    return list(state.values())


def _clean_text(text: str) -> str:
    return " ".join(str(text or "").split()).strip()


def _load_embedding_config() -> Tuple[str, str]:
    """读取 rainevo 当前 embedding 配置，供 pattern detection 聚类使用。"""
    default_base_url = "http://127.0.0.1:18084/v1"
    default_model = "hermes-embedding-bge-m3-1024"
    return default_base_url, default_model


def _topic_embedding_text(episode: dict) -> str:
    parts = [
        _clean_text(episode.get("summary", "")),
        _clean_text(episode.get("context", "")),
    ]
    return "\n".join([p for p in parts if p])[:1600]


def _embed_text(text: str, *, base_url: str, model: str) -> Optional[List[float]]:
    cleaned = _clean_text(text)
    if not cleaned:
        return None
    payload = json.dumps({"model": model, "input": cleaned}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/embeddings",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        LOGGER.warning("pattern detection embedding unavailable (%s): %s", model, exc)
        return None

    embedding = (data.get("data") or [{}])[0].get("embedding") or []
    if not isinstance(embedding, list) or not embedding:
        return None
    try:
        return [float(x) for x in embedding]
    except Exception:
        return None


def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _topic_key(text: str) -> str:
    cleaned = _clean_text(text)
    if not cleaned:
        return "misc"
    ascii_words = re.findall(r"[A-Za-z0-9_\-/\.]+", cleaned.lower())
    if ascii_words:
        return " ".join(ascii_words[:4])
    zh = re.sub(r"[^\u4e00-\u9fff]", "", cleaned)
    return zh[:8] or cleaned[:12].lower()


def _tokenize(text: str) -> List[str]:
    cleaned = _clean_text(text)
    tokens = set(re.findall(r"[A-Za-z0-9_\-/\.]+", cleaned.lower()))
    zh = re.sub(r"[^\u4e00-\u9fff]", "", cleaned)
    if zh:
        for i in range(len(zh) - 1):
            tokens.add(zh[i : i + 2])
        if len(zh) <= 4:
            tokens.add(zh)
    return [t for t in tokens if t]


def _similarity(a: str, b: str) -> float:
    a_clean = _clean_text(a)
    b_clean = _clean_text(b)
    if not a_clean or not b_clean:
        return 0.0
    ta = set(_tokenize(a_clean))
    tb = set(_tokenize(b_clean))
    jaccard = len(ta & tb) / len(ta | tb) if (ta or tb) else 0.0
    seq = SequenceMatcher(None, a_clean.lower(), b_clean.lower()).ratio()
    topic_bonus = 1.0 if _topic_key(a_clean) == _topic_key(b_clean) else 0.0
    return 0.50 * jaccard + 0.35 * seq + 0.15 * topic_bonus


def _episodes_text(episodes: List[dict]) -> str:
    lines: List[str] = []
    for idx, ep in enumerate(episodes, start=1):
        lines.append(f"Episode {idx}:")
        lines.append(f"- id: {ep.get('id', '')}")
        lines.append(f"- summary: {_clean_text(ep.get('summary', ''))}")
        context = _clean_text(ep.get("context", ""))
        if context:
            lines.append(f"- context: {context[:400]}")
        lines.append(f"- outcome: {ep.get('outcome', '')}")
        if ep.get("failed_at_step") is not None:
            lines.append(f"- failed_at_step: {ep.get('failed_at_step')}")
        lines.append("")
    return "\n".join(lines).strip()


def _parse_pattern_json(raw: str) -> Optional[dict]:
    if not raw:
        return None
    cleaned = raw.strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()

    candidate: Any = None
    try:
        candidate = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"(\{[\s\S]*\})", cleaned)
        if match:
            try:
                candidate = json.loads(match.group(1))
            except json.JSONDecodeError:
                candidate = None

    if not isinstance(candidate, dict):
        return None
    procedure = candidate.get("procedure")
    return procedure if isinstance(procedure, dict) else None


def _normalize_steps(steps: Any) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    if not isinstance(steps, list):
        return normalized
    for idx, item in enumerate(steps, start=1):
        if isinstance(item, dict):
            action = _clean_text(item.get("action") or item.get("step") or item.get("name") or "")
            detail = _clean_text(item.get("detail") or item.get("description") or "")
        else:
            action = _clean_text(str(item))
            detail = ""
        if not action:
            continue
        normalized.append({"step": idx, "action": action, "detail": detail})
    return normalized


def _heuristic_pattern(cluster: List[dict]) -> dict:
    topic = _topic_key(" ".join(_clean_text(ep.get("summary", "")) for ep in cluster))
    common_tokens: Optional[set[str]] = None
    for ep in cluster:
        current = set(_tokenize(_clean_text(ep.get("summary", "") + " " + ep.get("context", ""))))
        common_tokens = current if common_tokens is None else (common_tokens & current)
    common = sorted(common_tokens or [])[:5]
    label = " / ".join(common[:3]) if common else topic
    steps = [
        {"step": 1, "action": "收集上下文", "detail": "阅读相关报错、输入条件和当前状态"},
        {"step": 2, "action": "执行核心处理", "detail": f"围绕 {label or topic} 进行主要操作"},
        {"step": 3, "action": "验证结果", "detail": "检查结果是否符合预期，记录失败点或改动"},
    ]
    return {
        "name": f"{label or topic} 处理流程".strip(),
        "trigger": f"当遇到 {label or topic} 相关任务时",
        "steps": steps,
        "confidence": 0.45,
        "method": "heuristic",
    }


def _extract_pattern(cluster: List[dict]) -> dict:
    prompt = DETECT_PATTERN_PROMPT.format(episodes_text=_episodes_text(cluster))
    raw = _call_llm(prompt)
    if raw:
        parsed = _parse_pattern_json(raw)
        if parsed:
            parsed = dict(parsed)
            parsed["steps"] = _normalize_steps(parsed.get("steps"))
            try:
                parsed["confidence"] = float(parsed.get("confidence", 0.0) or 0.0)
            except Exception:
                parsed["confidence"] = 0.0
            parsed.setdefault("method", "llm")
            if parsed.get("name") and len(parsed.get("steps") or []) >= 2:
                return parsed
    return _heuristic_pattern(cluster)


def _cluster_unlinked_episodes(similarity_threshold: float = 0.65) -> List[List[dict]]:
    episodes = [
        ep for ep in _current_episodes()
        if not ep.get("linked_procedure_id")
    ]
    if len(episodes) < 2:
        return []

    episodes = sorted(episodes, key=lambda x: (x.get("source_date", ""), x.get("created", ""), x.get("id", "")))
    parent = list(range(len(episodes)))
    base_url, model = _load_embedding_config()
    embedding_cache: Dict[str, Optional[List[float]]] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    def embedding_for(ep: dict) -> Optional[List[float]]:
        episode_id = str(ep.get("id") or "")
        if episode_id not in embedding_cache:
            embedding_cache[episode_id] = _embed_text(
                _topic_embedding_text(ep),
                base_url=base_url,
                model=model,
            )
        return embedding_cache[episode_id]

    for i in range(len(episodes)):
        for j in range(i + 1, len(episodes)):
            text_i = _clean_text(episodes[i].get("summary", "") + " " + episodes[i].get("context", ""))
            text_j = _clean_text(episodes[j].get("summary", "") + " " + episodes[j].get("context", ""))
            emb_i = embedding_for(episodes[i])
            emb_j = embedding_for(episodes[j])
            if emb_i and emb_j:
                sim = _cosine_similarity(emb_i, emb_j)
            else:
                sim = _similarity(text_i, text_j)
            if sim >= similarity_threshold:
                union(i, j)

    groups: Dict[int, List[dict]] = {}
    for idx, ep in enumerate(episodes):
        root = find(idx)
        groups.setdefault(root, []).append(ep)

    clusters = [group for group in groups.values() if len(group) >= 2]
    clusters.sort(key=lambda c: max((ep.get("created", "") for ep in c), default=""), reverse=True)
    return clusters


def _call_llm(prompt: str) -> Optional[str]:
    """调用 LLM，fail-open 设计。

    使用 Rainevo 统一 LLM 路由，不可用时返回 None。
    """
    try:
        from skills.rainevo.core.llm_config import call_llm_str

        content = call_llm_str(prompt, max_tokens=2048, temperature=0.1)
        return content.strip() or None
    except Exception as exc:
        LOGGER.warning("LLM call exception (fail-open): %s", exc)
        return None


def _parse_evolution_json(raw: str) -> Optional[dict]:
    """解析 LLM 返回的进化 JSON，容错处理。"""
    if not raw:
        return None

    cleaned = raw.strip()
    # 剥离 markdown code fences
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    # 剥离 <think> 标签
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()

    # 尝试直接 JSON parse
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "new_steps" in data:
            return data
    except json.JSONDecodeError:
        pass

    # 尝试提取 {...} 块
    match = re.search(r"(\{[\s\S]*\})", cleaned)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict) and "new_steps" in data:
                return data
        except json.JSONDecodeError:
            pass

    LOGGER.warning("failed to parse evolution JSON: %.200s", raw)
    return None


def evolve_on_failure(procedure_id: str, episode_id: str) -> Optional[dict]:
    """失败驱动 procedure 进化主逻辑。

    流程:
    1. 从存储读取当前 procedure
    2. 读取 failure episode
    3. 调用 LLM 生成新 steps（EVOLVE_ON_FAILURE_PROMPT）
    4. 写入新的 procedure v2（parent_id = 旧版本）
    5. 写入 evolution_log
    6. 返回 {new_version, change_type, diff}

    Args:
        procedure_id: 当前 procedure ID
        episode_id: failure episode ID

    Returns:
        evolution result dict, or None on failure (fail-open)
    """
    # 1. 读取当前 procedure
    proc = get_procedure(procedure_id)
    if not proc:
        LOGGER.warning("procedure %s not found, skip evolution", procedure_id)
        return None

    # 2. 读取 failure episode
    episode = get_episode(episode_id)
    if not episode:
        LOGGER.warning("episode %s not found, skip evolution", episode_id)
        return None

    # 3. 格式化 steps
    steps = proc.get("steps", [])
    if not steps:
        LOGGER.warning("procedure %s has no steps, skip evolution", procedure_id)
        return None

    steps_lines = []
    for s in steps:
        if isinstance(s, dict):
            step_num = s.get("step", "?")
            action = s.get("action", "")
            detail = s.get("detail", "")
            steps_lines.append(f"  Step {step_num}: {action} — {detail}")
        else:
            steps_lines.append(f"  - {s}")
    steps_text = "\n".join(steps_lines)

    # 4. 构造 prompt
    prompt = EVOLVE_ON_FAILURE_PROMPT.format(
        procedure_name=proc.get("name", "Unknown"),
        trigger_condition=proc.get("trigger", "N/A"),
        steps_text=steps_text,
        episode_summary=episode.get("summary", ""),
        episode_context=episode.get("context", ""),
        episode_outcome=episode.get("outcome", "failure"),
        failed_at_step=episode.get("failed_at_step", "unknown"),
    )

    # 5. 调用 LLM
    raw = _call_llm(prompt)
    if not raw:
        LOGGER.warning("LLM returned empty for procedure evolution (fail-open)")
        return None

    # 6. 解析结果
    result = _parse_evolution_json(raw)
    if not result:
        LOGGER.warning("failed to parse evolution result (fail-open)")
        return None

    new_steps = result.get("new_steps", [])
    if not new_steps:
        LOGGER.warning("LLM returned empty new_steps, skip")
        return None

    # 7. 创建新版本 procedure
    old_version = proc.get("version", 1)
    now = datetime.now(timezone.utc)

    # 标记旧版本为非当前
    old_update = {
        "op": "update",
        "id": procedure_id,
        "properties": {"is_current": False},
        "timestamp": now.isoformat(),
    }
    _append_jsonl(PROCEDURES_FILE, old_update)

    new_proc = {
        "id": procedure_id,  # 同一 procedure ID
        "name": proc.get("name", ""),
        "trigger": result.get("new_trigger") or proc.get("trigger", ""),
        "steps": new_steps,
        "version": old_version + 1,
        "parent_id": proc.get("id"),
        "evolved_from_episode": episode_id,
        "success_count": proc.get("success_count", 0),
        "fail_count": proc.get("fail_count", 0) + 1,
        "is_current": True,
        "created": proc.get("created", now.isoformat()),
        "updated": now.isoformat(),
    }
    _append_jsonl(PROCEDURES_FILE, new_proc)

    # 8. 写入 evolution log
    evolution_record = {
        "procedure_id": procedure_id,
        "episode_id": episode_id,
        "change_type": result.get("change_type", "step_modified"),
        "change_description": result.get("change_description", ""),
        "diff": result.get("diff", {}),
        "version_before": old_version,
        "version_after": old_version + 1,
        "timestamp": now.isoformat(),
    }
    _append_jsonl(EVOLUTION_LOG_FILE, evolution_record)

    LOGGER.info(
        "evolved procedure %s: v%d → v%d (%s)",
        procedure_id, old_version, old_version + 1,
        result.get("change_type", "step_modified"),
    )

    return {
        "new_version": old_version + 1,
        "change_type": result.get("change_type", "step_modified"),
        "change_description": result.get("change_description", ""),
        "diff": result.get("diff", {}),
    }


def check_and_evolve(text: str, topic: str = "", source_date: str = "") -> Optional[dict]:
    """一站式失败检测 + episode 创建 + procedure 关联 + 进化。

    供 consolidate_daily.py 调用的高层 API。

    Args:
        text: 当日 summary 或 context 文本
        topic: 用于查找相关 procedure 的主题关键词
        source_date: 来源日期 YYYY-MM-DD

    Returns:
        evolution result dict, or None if no failure detected / no procedure found / fail-open
    """
    # 1. 失败检测
    if not detect_failure(text):
        return None

    LOGGER.info("failure detected in text: %.60s...", text)

    # 2. 查找相关 procedure
    related_proc = None
    if topic:
        related_proc = get_current_procedure_by_topic(topic)
    # 兜底：用 text 前 50 字尝试匹配
    if not related_proc and text:
        related_proc = get_current_procedure_by_topic(text[:50])

    # 3. 创建 episode
    episode = create_episode(
        summary=text[:200],
        context=text,
        outcome="failure",
        linked_procedure_id=related_proc.get("id") if related_proc else None,
        source_date=source_date,
    )

    # 4. 如果有关联 procedure，触发进化
    if related_proc:
        link_episode_to_procedure(episode["id"], related_proc["id"])
        return evolve_on_failure(related_proc["id"], episode["id"])

    LOGGER.info("no related procedure found for episode %s, saved for future pattern detection", episode["id"])
    return None


def detect_pattern_and_create_procedure(similarity_threshold: float = 0.65) -> Optional[dict]:
    """从相似 episodes 自动创建 procedure 或 suggestion。"""
    clusters = _cluster_unlinked_episodes(similarity_threshold=similarity_threshold)
    if not clusters:
        LOGGER.info("no unlinked episode clusters found for pattern detection")
        return None

    current_names = {(_clean_text(p.get("name", "")).lower()) for p in _current_procedures()}

    for cluster in clusters:
        extracted = _extract_pattern(cluster)
        steps = _normalize_steps(extracted.get("steps"))
        confidence = float(extracted.get("confidence", 0.0) or 0.0)
        name = _clean_text(extracted.get("name", ""))
        trigger = _clean_text(extracted.get("trigger", "")) or "当遇到类似任务时"
        if not name or len(steps) < 2:
            continue

        if name.lower() in current_names:
            LOGGER.info("pattern detection skipped existing procedure name: %s", name)
            continue

        episode_ids = [ep.get("id") for ep in cluster if ep.get("id")]
        base_record = {
            "episode_ids": episode_ids,
            "cluster_size": len(cluster),
            "confidence": confidence,
            "method": extracted.get("method", "unknown"),
            "name": name,
            "trigger": trigger,
            "steps": steps,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if confidence >= 0.6:
            proc = create_procedure(
                name=name,
                trigger=trigger,
                steps=steps,
                source_episode_id=episode_ids[0] if episode_ids else None,
            )
            for ep_id in episode_ids:
                link_episode_to_procedure(ep_id, proc["id"])
            log_record = {
                "op": "pattern_create",
                "procedure_id": proc["id"],
                **base_record,
            }
            _append_jsonl(EVOLUTION_LOG_FILE, log_record)
            LOGGER.info("pattern detection created procedure %s from %d episodes", proc["id"], len(cluster))
            return {
                "action": "created",
                "procedure": proc,
                "episode_ids": episode_ids,
                "confidence": confidence,
                "method": extracted.get("method", "unknown"),
            }

        if confidence >= 0.4:
            suggestion = {
                "id": _gen_id("psug"),
                "status": "suggested",
                **base_record,
            }
            _append_jsonl(PATTERN_SUGGESTIONS_FILE, suggestion)
            LOGGER.info("pattern detection created suggestion %s from %d episodes", suggestion["id"], len(cluster))
            return {
                "action": "suggested",
                "suggestion": suggestion,
                "episode_ids": episode_ids,
                "confidence": confidence,
                "method": extracted.get("method", "unknown"),
            }

        LOGGER.info("pattern detection skipped low-confidence cluster: %.2f", confidence)

    return None


# ═══════════════════════════════════════════════════════════════════════════════
# CLI 入口
# ═══════════════════════════════════════════════════════════════════════════════

def _demo() -> None:
    """演示用法。"""
    print("=== detect_failure 测试 ===")
    tests = [
        ("deploy crashed with OOM", True),
        ("everything worked fine", False),
        ("error 500 but then fixed", False),
        ("rollback due to deadlock", True),
        ("it works now, no issues", False),
        ("the service hung and timed out", True),
        ("", False),
    ]
    for text, expected in tests:
        result = detect_failure(text)
        status = "✓" if result == expected else "✗"
        print(f"  {status} detect_failure({text!r:.50}) = {result} (expected {expected})")

    print("\n=== Procedure 操作测试 ===")
    proc = create_procedure(
        name="测试部署流程",
        trigger="需要部署时",
        steps=[
            {"step": 1, "action": "构建", "detail": "npm run build"},
            {"step": 2, "action": "部署", "detail": "rsync to server"},
        ],
    )
    print(f"  created: {proc['id']} v{proc['version']}")

    episode = create_episode(
        summary="部署失败 OOM",
        context="npm run build 时内存溢出",
        outcome="failure",
        failed_at_step=1,
        linked_procedure_id=proc["id"],
    )
    print(f"  episode: {episode['id']}")

    print("\n  (跳过 LLM 调用 — 需要 dxwx.llm 配置)")
    print("  调用 evolve_on_failure() / detect_pattern_and_create_procedure() 可在真实数据上验证")


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Procedure evolution and pattern detection")
    parser.add_argument("--demo", action="store_true", help="run built-in demo")
    parser.add_argument("--detect-patterns", action="store_true", help="detect repeated patterns from episodes")
    parser.add_argument("--threshold", type=float, default=0.65, help="similarity threshold for clustering")
    parser.add_argument("--json", action="store_true", help="emit JSON result")
    args = parser.parse_args(argv)

    if args.detect_patterns:
        result = detect_pattern_and_create_procedure(similarity_threshold=args.threshold)
        if args.json:
            print(json.dumps(result or {"action": "none"}, ensure_ascii=False, indent=2))
        elif result:
            print(f"[{result.get('action')}] confidence={result.get('confidence')} method={result.get('method')}")
        else:
            print("no pattern detected")
        return 0

    if args.demo:
        _demo()
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
