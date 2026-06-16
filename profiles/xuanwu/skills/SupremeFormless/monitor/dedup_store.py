#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""File-backed deduplication state for intraday kuaixun monitoring."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .kuaixun_client import FastNewsItem

LOGGER = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))
SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_PATH = SKILL_ROOT / "run" / "intraday_kuaixun_monitor" / "state.json"


def make_dedup_key(item: FastNewsItem) -> str:
    if item.code:
        return f"emkuaixun:{item.code}"
    digest = hashlib.sha256(f"{item.title}{item.show_time}".encode("utf-8")).hexdigest()[:16]
    return f"emkuaixun:{digest}"


def _parse_clock(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=CST)
    return parsed.astimezone(CST)


def _sort_value(value: str) -> tuple[int, str]:
    raw = str(value or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if digits:
        try:
            return int(digits), raw
        except ValueError:
            pass
    return 0, raw


@dataclass
class DedupStore:
    path: Path = DEFAULT_STATE_PATH
    ttl_days: int = 3
    last_top_real_sort: str = ""
    sent: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | str = DEFAULT_STATE_PATH, ttl_days: int = 3) -> "DedupStore":
        state_path = Path(path)
        if not state_path.exists():
            return cls(path=state_path, ttl_days=ttl_days)
        try:
            raw = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            LOGGER.warning("failed to load kuaixun state %s: %s", state_path, exc)
            return cls(path=state_path, ttl_days=ttl_days)
        store = cls(
            path=state_path,
            ttl_days=ttl_days,
            last_top_real_sort=str(raw.get("last_top_real_sort") or ""),
            sent={str(k): str(v) for k, v in (raw.get("sent") or {}).items()},
        )
        store.prune()
        return store

    @property
    def is_first_run(self) -> bool:
        return not self.last_top_real_sort and not self.sent

    def save(self) -> None:
        self.prune()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_top_real_sort": self.last_top_real_sort,
            "sent": dict(sorted(self.sent.items())),
            "updated_at": datetime.now(CST).isoformat(timespec="seconds"),
        }
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(self.path)

    def prune(self) -> None:
        cutoff = datetime.now(CST) - timedelta(days=self.ttl_days)
        kept: dict[str, str] = {}
        for key, stamp in self.sent.items():
            parsed = _parse_clock(stamp)
            if parsed is None or parsed >= cutoff:
                kept[key] = stamp
        self.sent = kept

    def was_sent(self, item: FastNewsItem) -> bool:
        return make_dedup_key(item) in self.sent

    def mark_sent(self, item: FastNewsItem) -> None:
        self.sent[make_dedup_key(item)] = datetime.now(CST).isoformat(timespec="seconds")

    def filter_new(self, items: Iterable[FastNewsItem]) -> list[FastNewsItem]:
        baseline = _sort_value(self.last_top_real_sort)
        fresh = [
            item
            for item in items
            if _sort_value(item.real_sort) > baseline and make_dedup_key(item) not in self.sent
        ]
        return sorted(fresh, key=lambda item: _sort_value(item.real_sort))

    def update_watermark(self, items: Iterable[FastNewsItem]) -> None:
        top = self.last_top_real_sort
        top_value = _sort_value(top)
        for item in items:
            value = _sort_value(item.real_sort)
            if value > top_value:
                top = item.real_sort
                top_value = value
        self.last_top_real_sort = top

    def as_dict(self) -> dict[str, Any]:
        return {"last_top_real_sort": self.last_top_real_sort, "sent": self.sent}
