#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""Session-scoped active context buffer for delayed fusion writes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from skills.rainevo.scripts.memory_consolidation.fusion_write import enqueue_fusion_candidate
from skills.rainevo.scripts.memory_consolidation.interface_paths import ensure_rainevo_state_dir


class ActiveContext:
    def __init__(self, session_id: str, storage_dir: Optional[Path] = None):
        normalized = str(session_id or "default").strip() or "default"
        self.session_id = normalized
        self.storage_dir = Path(storage_dir or (ensure_rainevo_state_dir() / "active_context"))
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.storage_dir / f"{self._slugify(normalized)}.json"

    @staticmethod
    def _slugify(value: str) -> str:
        safe = []
        for char in str(value):
            safe.append(char if char.isalnum() or char in {"-", "_"} else "_")
        return "".join(safe) or "default"

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"session_id": self.session_id, "items": []}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        items = payload.get("items")
        if not isinstance(items, list):
            items = []
        return {"session_id": self.session_id, "items": items}

    def _save(self, payload: Dict[str, Any]) -> None:
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def push(
        self,
        text: str,
        *,
        source_memory_id: str = "",
        source_file: str = "active_context",
        source_type: str = "session_message",
        user_id: str = "shared",
        agent_id: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        created_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = self._load()
        item = {
            "text": str(text or "").strip(),
            "source_memory_id": str(source_memory_id or "").strip(),
            "source_file": source_file,
            "source_type": source_type,
            "user_id": user_id,
            "agent_id": agent_id,
            "created_at": created_at or datetime.now(timezone.utc).isoformat(),
            "metadata": dict(metadata or {}),
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }
        payload["items"].append(item)
        self._save(payload)
        return item

    def get(self) -> List[Dict[str, Any]]:
        payload = self._load()
        return list(payload.get("items") or [])

    def drain_to_fusion(self, *, dry_run: bool = False) -> Dict[str, Any]:
        payload = self._load()
        items = list(payload.get("items") or [])
        if not items:
            return {"ok": True, "drained": 0, "results": []}

        results: List[Dict[str, Any]] = []
        remaining: List[Dict[str, Any]] = []
        success = True

        for item in items:
            result = enqueue_fusion_candidate(
                item.get("text", ""),
                source_memory_id=str(item.get("source_memory_id") or ""),
                source_file=str(item.get("source_file") or "active_context"),
                source_type=str(item.get("source_type") or "session_message"),
                user_id=str(item.get("user_id") or "shared"),
                created_at=str(item.get("created_at") or ""),
                routing_tags=dict(item.get("metadata") or {}),
                agent_id=str(item.get("agent_id") or ""),
                dry_run=dry_run,
            )
            if result.get("ok"):
                results.append(result)
            else:
                success = False
                remaining.append(item)
                results.append(result)

        if dry_run:
            return {"ok": success, "drained": len(items), "results": results, "dry_run": True}

        self._save({"session_id": self.session_id, "items": remaining})
        return {
            "ok": success,
            "drained": len(items) - len(remaining),
            "remaining": len(remaining),
            "results": results,
        }


def push(session_id: str, text: str, **kwargs: Any) -> Dict[str, Any]:
    return ActiveContext(session_id).push(text, **kwargs)


def get(session_id: str) -> List[Dict[str, Any]]:
    return ActiveContext(session_id).get()


def drain_to_fusion(session_id: str, **kwargs: Any) -> Dict[str, Any]:
    return ActiveContext(session_id).drain_to_fusion(**kwargs)
