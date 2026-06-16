"""
active_context — 规则晋升网关 & 会话级活跃缓存

提供两个核心能力：
1. should_promote_to_memory(fact_id): 判断 fact 是否满足晋升到长期记忆的条件
2. ActiveContext: 会话级缓存，push 暂存、drain 批量写入 fusion 队列

数据源：
- Rainevo memory 的 source_memory_id / metadata 中的 recall_heat、verified_sessions
- pending_fusion_write.jsonl 作为 drain 目标
"""

from __future__ import annotations

import copy
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

LOGGER = logging.getLogger(__name__)

# ── 默认路径 ──────────────────────────────────────────────
_DEFAULT_STATE_DIR = Path.home() / ".hermes" / "workspace" / "state" / "rainevo"
_DEFAULT_PENDING_PATH = _DEFAULT_STATE_DIR / "pending_fusion_write.jsonl"

# ── 晋升阈值常量 ──────────────────────────────────────────
RECALL_HEAT_THRESHOLD: float = 0.8
MIN_VERIFIED_SESSIONS: int = 3


# ══════════════════════════════════════════════════════════
#  1. 晋升判断函数
# ══════════════════════════════════════════════════════════

def _fetch_fact_metadata(fact_id: str) -> Optional[Dict[str, Any]]:
    """从 Rainevo memory 获取 fact 的元数据（recall_heat、verified_sessions 等）。

    这里提供接口签名与默认 fallback 逻辑；实际 Rainevo 查询
    由调用方通过 monkey-patch 或子类注入 _fetch_fact_metadata。
    """
    # 默认实现：返回 None，表示无法判断
    # 实际部署时替换为 Rainevo memory 查询
    return None


def _fetch_fact_metadata_from_rainevo(fact_id: str) -> Optional[Dict[str, Any]]:
    """实际从 Rainevo memory 查询 fact 元数据的实现。

    Returns:
        dict with keys: recall_heat (float), verified_sessions (list[str])
        or None if not found.
    """
    try:
        from skills.rainevo.scripts.memory_consolidation.promotion_gate import evaluate_promotion_candidate

        evaluation = evaluate_promotion_candidate(fact_id)
        return {
            "recall_heat": float(evaluation.get("hotspot_score", 0.0)),
            "verified_sessions": list(evaluation.get("session_ids") or []),
        }
    except Exception as exc:
        LOGGER.debug("Rainevo metadata lookup failed for %s: %s", fact_id, exc)
        return None


def should_promote_to_memory(
    fact_id: str,
    *,
    recall_heat: Optional[float] = None,
    verified_sessions: Optional[List[str]] = None,
    _metadata_override: Optional[Dict[str, Any]] = None,
) -> bool:
    """判断一个 fact 是否满足晋升到长期记忆的条件。

    晋升规则（AND 逻辑，必须全部满足）：
    - recall_heat >= RECALL_HEAT_THRESHOLD (0.8)
    - 被 >= MIN_VERIFIED_SESSIONS (3) 个不同 session 验证为稳定

    Args:
        fact_id: Rainevo memory 中的记忆 ID
        recall_heat: 可选，直接传入热度值（跳过 Rainevo 查询）
        verified_sessions: 可选，直接传入验证 session 列表（跳过 Rainevo 查询）
        _metadata_override: 可选，完整元数据覆盖（用于测试注入）

    Returns:
        True 应晋升，False 不晋升
    """
    # 优先使用直接传入的参数（测试友好）
    if _metadata_override is not None:
        heat = float(_metadata_override.get("recall_heat", 0.0))
        sessions = list(_metadata_override.get("verified_sessions") or [])
    elif recall_heat is not None and verified_sessions is not None:
        heat = float(recall_heat)
        sessions = list(verified_sessions)
    else:
        # 从 Rainevo memory 查询
        meta = _fetch_fact_metadata(fact_id)
        if meta is None:
            meta = _fetch_fact_metadata_from_rainevo(fact_id)
        if meta is None:
            LOGGER.debug("Cannot determine promotion for %s: no metadata", fact_id)
            return False
        heat = meta.get("recall_heat", 0.0)
        sessions = meta.get("verified_sessions", [])

    # 规则 1: 召回热度阈值
    if heat < RECALL_HEAT_THRESHOLD:
        LOGGER.debug(
            "Fact %s not promoted: recall_heat=%.2f < %.2f",
            fact_id, heat, RECALL_HEAT_THRESHOLD,
        )
        return False

    # 规则 2: 跨 session 稳定性
    unique_sessions = set(str(s) for s in sessions)
    if len(unique_sessions) < MIN_VERIFIED_SESSIONS:
        LOGGER.debug(
            "Fact %s not promoted: %d unique sessions < %d",
            fact_id, len(unique_sessions), MIN_VERIFIED_SESSIONS,
        )
        return False

    LOGGER.info("Fact %s promoted: heat=%.2f, sessions=%d", fact_id, heat, len(unique_sessions))
    return True


# ══════════════════════════════════════════════════════════
#  2. ActiveContext 会话级活跃缓存
# ══════════════════════════════════════════════════════════

class ActiveContext:
    """会话级活跃缓存：当前 session 消息先入缓存，drain 时才写入 fusion 队列。

    用法：
        ctx = ActiveContext(session_id="sess-123")
        ctx.push({"text": "重要结论", ...})
        ctx.push({"text": "另一条结论", ...})
        count = ctx.drain_to_fusion()  # 批量写入 pending_fusion_write.jsonl
    """

    def __init__(
        self,
        session_id: str,
        pending_path: Optional[Path] = None,
    ) -> None:
        self.session_id = str(session_id or "default").strip() or "default"
        self._pending_path = Path(pending_path) if pending_path else _DEFAULT_PENDING_PATH
        self._buffer: List[Dict[str, Any]] = []

    def push(self, item: dict) -> None:
        """当前 session 消息先入缓存，不入库。

        Args:
            item: dict，至少包含 "text" 字段。会自动注入 session_id 和 captured_at。
        """
        enriched = dict(item or {})
        enriched.setdefault("session_id", self.session_id)
        enriched.setdefault("captured_at", datetime.now(timezone.utc).isoformat())
        self._buffer.append(enriched)

    def get(self) -> List[Dict[str, Any]]:
        """读取当前缓存所有内容（返回深拷贝，外部修改不影响缓存）。"""
        return copy.deepcopy(self._buffer)

    def drain_to_fusion(self, *, dry_run: bool = False) -> int:
        """将缓存批量 enqueue 到 pending_fusion_write.jsonl。

        卧龙 pass 收口时调用。

        Args:
            dry_run: True 时只返回数量，不实际写入。

        Returns:
            成功写入的条目数量。
        """
        if not self._buffer:
            return 0

        items_to_write = list(self._buffer)
        count = 0

        if dry_run:
            self._buffer.clear()
            return len(items_to_write)

        try:
            self._pending_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._pending_path, "a", encoding="utf-8") as f:
                for item in items_to_write:
                    line = json.dumps(item, ensure_ascii=False)
                    f.write(line + "\n")
                    count += 1
            # 写入成功后清空缓存
            self._buffer.clear()
        except Exception as exc:
            LOGGER.error("drain_to_fusion failed: %s", exc)
            # 写入失败，保留缓存中的条目
            # 但移除已成功写入的（简化处理：全部保留）
            return 0

        return count
