#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Optional Scrapling subprocess adapter.

Scrapling is intentionally kept outside the main SupremeFormless venv because
its dependency pins can conflict with the current Crawl4AI path.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import subprocess
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

WORKER_PATH = Path(__file__).with_name("scrapling_worker.py")
DEFAULT_TIMEOUT_SECONDS = 60


def _scrapling_python() -> Optional[str]:
    """Return the configured external Python executable, if enabled."""
    raw = (os.environ.get("SCRAPLING_PYTHON") or "").strip()
    if not raw:
        return None
    return raw


def _timeout_seconds(explicit: Optional[int]) -> int:
    if explicit is not None:
        try:
            return max(1, int(explicit))
        except (TypeError, ValueError):
            logger.warning("Invalid explicit Scrapling timeout %r; using default", explicit)
            return DEFAULT_TIMEOUT_SECONDS

    raw = os.environ.get("SCRAPLING_TIMEOUT_SECONDS")
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        return max(1, int(raw))
    except ValueError:
        logger.warning("Invalid SCRAPLING_TIMEOUT_SECONDS=%r; using default", raw)
        return DEFAULT_TIMEOUT_SECONDS


def fetch_with_scrapling(
    url: str,
    *,
    selectors: Optional[Dict[str, Any]] = None,
    backend: str = "static",
    adaptive: bool = False,
    adaptive_domain: Optional[str] = None,
    wait_selector: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
    headless: bool = True,
    solve_cloudflare: bool = False,
    proxy: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch a page through an isolated Scrapling worker.

    Returns None when the optional backend is not configured or when the worker
    fails. Callers should keep Crawl4AI/CloakBrowser as the primary fallback.
    """
    python = _scrapling_python()
    if not python:
        logger.info("Scrapling fallback skipped: SCRAPLING_PYTHON is not configured")
        return None

    timeout = _timeout_seconds(timeout_seconds)
    payload: Dict[str, Any] = {
        "url": url,
        "selectors": selectors or {},
        "backend": backend,
        "adaptive": adaptive,
        "adaptive_domain": adaptive_domain,
        "wait_selector": wait_selector,
        "timeout_ms": max(1000, int(timeout * 1000)),
        "headless": headless,
        "solve_cloudflare": solve_cloudflare,
        "proxy": proxy,
    }

    cmd = [python, str(WORKER_PATH)]
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=timeout + 5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Scrapling fallback failed to execute for %s: %s", url, exc)
        return None

    stdout = (proc.stdout or "").strip()
    if not stdout:
        logger.warning("Scrapling fallback returned no JSON for %s: %s", url, (proc.stderr or "").strip())
        return None

    try:
        result = json.loads(stdout.splitlines()[-1])
    except json.JSONDecodeError as exc:
        logger.warning("Scrapling fallback returned invalid JSON for %s: %s", url, exc)
        return None

    if proc.returncode != 0 or not result.get("success"):
        logger.warning("Scrapling fallback failed for %s: %s", url, result.get("error") or proc.stderr)
        return None
    return result
