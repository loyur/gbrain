"""sf.core.utils — 通用工具函数。

从 common.normalization 等现有模块转发，避免重复实现。
"""

from __future__ import annotations

import functools
import time
import logging
from typing import Any, Callable, TypeVar

# 从现有模块转发，保持单一真相来源
from skills.SupremeFormless.core.normalization import normalize_ts_code  # noqa: F401

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


# ---------------------------------------------------------------------------
# 重试装饰器
# ---------------------------------------------------------------------------
def retry(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> Callable[[F], F]:
    """可配置的指数退避重试装饰器。

    Usage::

        @retry(max_attempts=3, delay=0.5)
        def fetch_data():
            ...
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            _delay = delay
            last_exc: BaseException | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    last_exc = exc
                    if attempt < max_attempts:
                        logger.warning(
                            "%s attempt %d/%d failed: %s; retrying in %.1fs",
                            func.__name__, attempt, max_attempts, exc, _delay,
                        )
                        time.sleep(_delay)
                        _delay *= backoff
            raise last_exc  # type: ignore[misc]
        return wrapper  # type: ignore[return-value]
    return decorator


# ---------------------------------------------------------------------------
# ts_code 列表批量标准化
# ---------------------------------------------------------------------------
def normalize_codes(codes: list[str]) -> list[str]:
    """批量标准化股票代码，过滤无效值。"""
    result: list[str] = []
    seen: set[str] = set()
    for raw in codes:
        normed = normalize_ts_code(raw)
        if normed and normed not in seen:
            seen.add(normed)
            result.append(normed)
    return result


__all__ = [
    "normalize_ts_code",
    "normalize_codes",
    "retry",
]
