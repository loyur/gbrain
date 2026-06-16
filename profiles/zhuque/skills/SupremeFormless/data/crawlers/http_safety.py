#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HTTP request safety helpers.

Provides conservative human-like pacing, User-Agent rotation, retry/backoff for
transient throttling, and a single request wrapper shared by core crawlers.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Mapping, MutableMapping, Optional, Tuple
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT: Tuple[int, int] = (10, 20)
DEFAULT_RETRY_STATUSES = {429, 503}
DEFAULT_MAX_RETRIES = 6
DETAIL_DELAY_RANGE = (4.0, 10.0)
LIST_DELAY_RANGE = (2.0, 8.0)
COOLDOWN_REQUESTS = 20
COOLDOWN_RANGE = (30.0, 60.0)
BACKOFF_DELAYS = (2.0, 4.0, 8.0, 16.0, 30.0)

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
]


def _origin_for(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/"


def _merge_headers(url: str, headers: Optional[Mapping[str, str]] = None, *, referer: str = "") -> dict[str, str]:
    merged = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": referer or _origin_for(url),
    }
    if headers:
        merged.update(dict(headers))
    if not merged.get("Referer"):
        merged.pop("Referer", None)
    return merged


def _sleep_delay(delay_range: tuple[float, float], *, skip_delay: bool = False) -> None:
    if skip_delay:
        return
    lower, upper = delay_range
    time.sleep(random.uniform(float(lower), float(upper)))


def _maybe_cooldown(counter: MutableMapping[str, int] | None, *, skip_delay: bool = False) -> None:
    if skip_delay or counter is None:
        return
    count = int(counter.get("count", 0)) + 1
    counter["count"] = count
    if count % COOLDOWN_REQUESTS == 0:
        time.sleep(random.uniform(*COOLDOWN_RANGE))


def _safe_request(
    session: requests.Session | None,
    method: str,
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    referer: str = "",
    timeout: tuple[int, int] | int | float = REQUEST_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
    retry_statuses: set[int] | None = None,
    delay_range: tuple[float, float] = LIST_DELAY_RANGE,
    request_counter: MutableMapping[str, int] | None = None,
    skip_delay: bool = False,
    logger_: logging.Logger | None = None,
    **kwargs: Any,
) -> Optional[requests.Response]:
    """Send one HTTP request with crawler anti-blocking safeguards.

    Args:
        session: Reused ``requests.Session`` instance for connection pooling.
        method: HTTP method, for example ``"GET"`` or ``"POST"``.
        url: Absolute target URL.
        headers: Per-request headers merged over complete browser-like defaults.
        referer: Optional explicit Referer; defaults to the URL origin.
        timeout: Request timeout. Default is ``(10, 20)`` for connect/read.
        If session is ``None``, a temporary ``requests.Session`` is created.
        max_retries: Maximum retry attempts for retryable status/errors.
        retry_statuses: HTTP statuses that trigger exponential backoff. Defaults to 429/503.
        delay_range: Random pre-request delay range; use longer ranges for detail pages.
        request_counter: Mutable counter used to trigger cooldown every 20 requests.
        skip_delay: Disable sleep, useful for tests or very first handshake requests.
        logger_: Optional logger override.
        **kwargs: Forwarded to ``requests.Session.request``.

    Returns:
        ``requests.Response`` when a response is received, otherwise ``None`` after
        retries are exhausted. 429/503 back off as 2s → 4s → 8s → 16s → 30s.
    """
    if session is None:
        session = requests.Session()
    log = logger_ or logger
    retryable = retry_statuses or DEFAULT_RETRY_STATUSES
    attempts = max(1, int(max_retries))
    last_response: Optional[requests.Response] = None

    for attempt in range(1, attempts + 1):
        if attempt == 1:
            _sleep_delay(delay_range, skip_delay=skip_delay)
        request_headers = _merge_headers(url, headers, referer=referer)
        try:
            response = session.request(
                method,
                url,
                headers=request_headers,
                timeout=timeout,
                **kwargs,
            )
            _maybe_cooldown(request_counter, skip_delay=skip_delay)
            last_response = response
            if response.status_code not in retryable:
                return response
            if attempt >= attempts:
                log.warning("Request throttled/exhausted %s %s: status=%s", method, url, response.status_code)
                return response
            delay = BACKOFF_DELAYS[min(attempt - 1, len(BACKOFF_DELAYS) - 1)]
            log.warning(
                "Request retryable status %s %s: status=%s attempt=%d/%d backoff=%.0fs",
                method,
                url,
                response.status_code,
                attempt,
                attempts,
                delay,
            )
            if not skip_delay:
                time.sleep(delay)
        except (requests.Timeout, requests.ConnectionError) as exc:
            _maybe_cooldown(request_counter, skip_delay=skip_delay)
            if attempt >= attempts:
                log.warning("Request failed/exhausted %s %s: %s", method, url, exc)
                return last_response
            delay = BACKOFF_DELAYS[min(attempt - 1, len(BACKOFF_DELAYS) - 1)]
            log.warning(
                "Request transient error %s %s: %s attempt=%d/%d backoff=%.0fs",
                method,
                url,
                exc,
                attempt,
                attempts,
                delay,
            )
            if not skip_delay:
                time.sleep(delay)
        except requests.RequestException as exc:
            _maybe_cooldown(request_counter, skip_delay=skip_delay)
            log.warning("Request failed %s %s: %s", method, url, exc)
            return last_response

    return last_response
