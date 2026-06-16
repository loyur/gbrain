#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared anti-crawling helpers for content crawlers.

The helpers here are intentionally conservative: browser-like header jitter,
small random pacing, bounded sliding-window rate limiting, optional proxy
selection from environment, and exponential backoff retry wrappers for both sync
and async call sites.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any, TypeVar

try:  # Python 3.9 compatibility for system python3.
    from typing import ParamSpec
except ImportError:  # pragma: no cover - only used on older interpreters
    from typing_extensions import ParamSpec

import httpx
import requests

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_7_1) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; SM-S9280) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
]

ACCEPT_LANGUAGES = [
    "zh-CN,zh;q=0.9,en;q=0.8",
    "zh-CN,zh;q=0.9",
    "zh-CN,zh;q=0.8,en-US;q=0.6,en;q=0.4",
    "zh-Hans-CN,zh-Hans;q=0.9,en;q=0.7",
]

SEC_CH_UA_VARIANTS = [
    '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    '"Chromium";v="130", "Microsoft Edge";v="130", "Not_A Brand";v="99"',
    '"Not_A Brand";v="24", "Google Chrome";v="131", "Chromium";v="131"',
]

DEFAULT_RETRY_STATUSES = {429, 500, 502, 503, 504}
DEFAULT_RETRY_EXCEPTIONS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    requests.Timeout,
    requests.ConnectionError,
)


def get_random_user_agent() -> str:
    """Return one browser User-Agent from the shared rotation pool."""
    return random.choice(USER_AGENTS)


def _normal_jitter_delay(min_seconds: float, max_seconds: float) -> float:
    lower = max(0.0, float(min_seconds))
    upper = max(lower, float(max_seconds))
    if upper <= lower:
        return lower
    mean = (lower + upper) / 2
    sigma = max((upper - lower) / 6, 0.05)
    # Clamp a normal sample so delays feel human but stay bounded.
    return min(upper, max(lower, random.gauss(mean, sigma)))


def random_delay(min_seconds: float = 1.0, max_seconds: float = 3.5) -> float:
    """Sleep for a bounded random delay and return the actual seconds slept."""
    delay = _normal_jitter_delay(min_seconds, max_seconds)
    time.sleep(delay)
    return delay


async def async_random_delay(min_seconds: float = 1.0, max_seconds: float = 3.5) -> float:
    """Async variant of :func:`random_delay`."""
    delay = _normal_jitter_delay(min_seconds, max_seconds)
    await asyncio.sleep(delay)
    return delay


def random_request_jitter(base_headers: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return browser-like headers with randomized UA/language/sec-ch ordering.

    ``base_headers`` wins over defaults except User-Agent: if callers pass a
    User-Agent it is treated as the fallback and may still be rotated.
    """
    headers: dict[str, str] = {
        "User-Agent": get_random_user_agent(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Accept-Language": random.choice(ACCEPT_LANGUAGES),
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Sec-Ch-Ua": random.choice(SEC_CH_UA_VARIANTS),
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": random.choice(['"macOS"', '"Windows"', '"Linux"']),
    }
    if base_headers:
        headers.update(dict(base_headers))
        headers["User-Agent"] = get_random_user_agent()
        headers.setdefault("Accept-Language", random.choice(ACCEPT_LANGUAGES))

    pairs = list(headers.items())
    random.shuffle(pairs)
    return dict(pairs)


class RateLimiter:
    """Sliding-window rate limiter for sync and async crawler call sites."""

    def __init__(self, max_calls: int = 30, period_seconds: float = 60.0) -> None:
        if max_calls <= 0:
            raise ValueError("max_calls must be positive")
        if period_seconds <= 0:
            raise ValueError("period_seconds must be positive")
        self.max_calls = int(max_calls)
        self.period_seconds = float(period_seconds)
        self._calls: deque[float] = deque()

    def _delay_needed(self) -> float:
        now = time.monotonic()
        cutoff = now - self.period_seconds
        while self._calls and self._calls[0] <= cutoff:
            self._calls.popleft()
        if len(self._calls) < self.max_calls:
            self._calls.append(now)
            return 0.0
        wait = max(0.0, self.period_seconds - (now - self._calls[0]))
        self._calls.append(now + wait)
        return wait

    def wait(self) -> float:
        delay = self._delay_needed()
        if delay > 0:
            time.sleep(delay)
        return delay

    async def async_wait(self) -> float:
        delay = self._delay_needed()
        if delay > 0:
            await asyncio.sleep(delay)
        return delay


def _retryable_status_from_exception(exc: BaseException, statuses: set[int]) -> bool:
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    return isinstance(status_code, int) and status_code in statuses


def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    *,
    exceptions: tuple[type[BaseException], ...] = DEFAULT_RETRY_EXCEPTIONS,
    retry_statuses: Iterable[int] = DEFAULT_RETRY_STATUSES,
    jitter: float = 0.35,
    logger_: logging.Logger | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorate sync or async functions with exponential backoff retry."""
    statuses = set(retry_statuses)
    attempts = max(1, int(max_retries))
    log = logger_ or logger

    def should_retry(exc: BaseException) -> bool:
        return isinstance(exc, exceptions) or _retryable_status_from_exception(exc, statuses)

    def compute_delay(attempt_index: int) -> float:
        delay = min(float(max_delay), float(base_delay) * (2 ** attempt_index))
        if jitter > 0:
            delay += random.uniform(0.0, delay * jitter)
        return delay

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        if asyncio.iscoroutinefunction(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                for attempt in range(attempts):
                    try:
                        return await func(*args, **kwargs)  # type: ignore[misc]
                    except BaseException as exc:
                        if attempt >= attempts - 1 or not should_retry(exc):
                            raise
                        delay = compute_delay(attempt)
                        log.warning(
                            "%s retry %d/%d in %.1fs: %s",
                            func.__name__, attempt + 1, attempts, delay, exc,
                        )
                        await asyncio.sleep(delay)
                raise RuntimeError("unreachable retry state")

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            for attempt in range(attempts):
                try:
                    return func(*args, **kwargs)
                except BaseException as exc:
                    if attempt >= attempts - 1 or not should_retry(exc):
                        raise
                    delay = compute_delay(attempt)
                    log.warning(
                        "%s retry %d/%d in %.1fs: %s",
                        func.__name__, attempt + 1, attempts, delay, exc,
                    )
                    time.sleep(delay)
            raise RuntimeError("unreachable retry state")

        return sync_wrapper

    return decorator


async def retry_async_call(
    func: Callable[[], Awaitable[R]],
    *,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exceptions: tuple[type[BaseException], ...] = DEFAULT_RETRY_EXCEPTIONS,
    retry_statuses: Iterable[int] = DEFAULT_RETRY_STATUSES,
    label: str = "async_call",
) -> R:
    """Small helper for retrying an already-created async callable."""
    statuses = set(retry_statuses)
    attempts = max(1, int(max_retries))
    for attempt in range(attempts):
        try:
            return await func()
        except BaseException as exc:
            retryable = isinstance(exc, exceptions) or _retryable_status_from_exception(exc, statuses)
            if attempt >= attempts - 1 or not retryable:
                raise
            delay = min(float(max_delay), float(base_delay) * (2 ** attempt))
            delay += random.uniform(0.0, delay * 0.35)
            logger.warning("%s retry %d/%d in %.1fs: %s", label, attempt + 1, attempts, delay, exc)
            await asyncio.sleep(delay)
    raise RuntimeError("unreachable retry state")
