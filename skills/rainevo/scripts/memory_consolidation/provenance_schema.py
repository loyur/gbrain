#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
"""
Provenance Schema — Canonical definitions for summary provenance metadata.

Used by fusion_recall.py for consistent
provenance field naming and summary ID generation.
"""

from __future__ import annotations

import hashlib
from datetime import date
from enum import Enum
from typing import Optional


class NodeKind(str, Enum):
    """Provenance node kinds for summary ID generation."""
    DAILY_CHUNK = "daily_chunk"
    WEEKLY_UNIT = "weekly_unit"
    WEEKLY_SUMMARY = "weekly_summary"
    MONTHLY_SUMMARY = "monthly_summary"
    LONG_TERM = "long_term"


def make_summary_id(
    kind: NodeKind,
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    item: Optional[str] = None,
    seed: Optional[str] = None,
) -> str:
    """Generate a stable summary ID from provenance parameters.

    Format: {kind}:{start_date}_{end_date}:{item}:{digest}
    The digest ensures uniqueness per distinct content batch.
    """
    parts = [kind.value]
    if start_date:
        parts.append(str(start_date))
    if end_date:
        parts.append(str(end_date))
    if item:
        parts.append(str(item))
    if seed:
        digest = hashlib.sha256(str(seed).encode("utf-8")).hexdigest()[:12]
        parts.append(digest)

    return ":".join(parts)
