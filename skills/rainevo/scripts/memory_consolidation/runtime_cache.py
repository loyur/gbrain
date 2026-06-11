#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Runtime Cache — In-process cache for fusion recall results.

Provides get_runtime_cache() for L0 cache layer in recall_two_layer().
Uses a simple dict-based cache with TTL support.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional


class RuntimeCache:
    """Simple thread-safe in-process cache with TTL."""

    def __init__(self, default_ttl: float = 300.0):
        """default_ttl in seconds."""
        self._store: Dict[str, Dict[str, Any]] = {}
        self._default_ttl = default_ttl
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if time.time() > entry.get("expires", 0):
                del self._store[key]
                return None
            return entry["value"]

    def set(self, key: str, value: Any, ttl: Optional[float] = None) -> None:
        expires = time.time() + (ttl if ttl is not None else self._default_ttl)
        with self._lock:
            self._store[key] = {"value": value, "expires": expires}

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def size(self) -> int:
        with self._lock:
            return len(self._store)


# Module-level singleton
_cache_instance: Optional[RuntimeCache] = None
_cache_lock = threading.Lock()


def get_runtime_cache() -> RuntimeCache:
    """Get the module-level runtime cache instance."""
    global _cache_instance
    if _cache_instance is None:
        with _cache_lock:
            if _cache_instance is None:
                _cache_instance = RuntimeCache(default_ttl=300.0)
    return _cache_instance
