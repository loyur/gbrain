"""Backward-compatible import path for rainevo active context."""

from typing import Any, Dict, List

from skills.rainevo.core import active_context as _core

enqueue_fusion_candidate = _core.enqueue_fusion_candidate


class ActiveContext(_core.ActiveContext):
    def drain_to_fusion(self, **kwargs: Any) -> Dict[str, Any]:
        _core.enqueue_fusion_candidate = enqueue_fusion_candidate
        return super().drain_to_fusion(**kwargs)


def push(session_id: str, text: str, **kwargs: Any) -> Dict[str, Any]:
    return ActiveContext(session_id).push(text, **kwargs)


def get(session_id: str) -> List[Dict[str, Any]]:
    return ActiveContext(session_id).get()


def drain_to_fusion(session_id: str, **kwargs: Any) -> Dict[str, Any]:
    return ActiveContext(session_id).drain_to_fusion(**kwargs)


__all__ = ["ActiveContext", "push", "get", "drain_to_fusion", "enqueue_fusion_candidate"]
