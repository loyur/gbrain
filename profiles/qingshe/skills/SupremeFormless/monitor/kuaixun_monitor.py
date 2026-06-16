#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Main orchestration for intraday EastMoney kuaixun monitoring."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from .dedup_store import DEFAULT_STATE_PATH, DedupStore
from .kuaixun_client import EastMoneyKuaixunClient, FastNewsItem
from .news_matcher import (
    is_major_candidate,
    judge_major_news,
    load_stock_pool,
    match_stock_pool,
)
from .notifier import send_major_news, send_major_news_batch, send_stock_hit

LOGGER = logging.getLogger(__name__)
CST = timezone(timedelta(hours=8))


@dataclass
class RunSummary:
    status: str
    fetched: int = 0
    new_items: int = 0
    stock_hits: int = 0
    major_single: int = 0
    major_batch: int = 0
    skipped_reason: str = ""
    first_run: bool = False
    dry_run: bool = False


class IntradayKuaixunMonitor:
    """Poll kuaixun, match stock pools, classify major news, and notify Feishu."""

    def __init__(
        self,
        *,
        state_path: Path | str = DEFAULT_STATE_PATH,
        client: EastMoneyKuaixunClient | None = None,
        dry_run: bool = False,
        page_size: int = 20,
    ):
        self.state_path = Path(state_path)
        self.client = client or EastMoneyKuaixunClient()
        self.dry_run = dry_run
        self.page_size = page_size

    # Maximum extra pages to fetch when watermark not yet reached
    _MAX_EXTRA_PAGES = 3

    def run_once(self, *, ignore_time: bool = False, now: datetime | None = None) -> RunSummary:
        clock = now or datetime.now(CST)
        if not ignore_time and not is_trading_window(clock):
            return RunSummary(status="skipped", skipped_reason="outside_trading_window", dry_run=self.dry_run)

        store = DedupStore.load(self.state_path)

        # --- Water-level driven fetching ---
        # First fetch
        items, next_sort_end = self.client.fetch_page(page_size=self.page_size)
        if not items:
            return RunSummary(status="ok", fetched=0, dry_run=self.dry_run)

        # If not first run, keep pulling until we reach the watermark or hit extra-page limit
        if not store.is_first_run and store.last_top_real_sort:
            from .dedup_store import _sort_value
            watermark_val = _sort_value(store.last_top_real_sort)
            extra_pages = 0
            while extra_pages < self._MAX_EXTRA_PAGES:
                # Check if any fetched item has realSort <= watermark (already seen)
                reached = any(
                    _sort_value(item.real_sort) <= watermark_val
                    for item in items
                )
                if reached:
                    break
                if not next_sort_end:
                    break
                LOGGER.debug(
                    "watermark not reached, fetching extra page %d (sortEnd=%s)",
                    extra_pages + 1, next_sort_end,
                )
                extra_items, next_sort_end = self.client.fetch_page(
                    sort_end=next_sort_end, page_size=self.page_size,
                )
                if not extra_items:
                    break
                items.extend(extra_items)
                extra_pages += 1



        if store.is_first_run:
            store.update_watermark(items)
            if not self.dry_run:
                store.save()
            return RunSummary(status="ok", fetched=len(items), first_run=True, dry_run=self.dry_run)

        new_items = store.filter_new(items)
        summary = RunSummary(
            status="ok",
            fetched=len(items),
            new_items=len(new_items),
            dry_run=self.dry_run,
        )
        if not new_items:
            store.update_watermark(items)
            if not self.dry_run:
                store.save()
            return summary

        try:
            stock_pool = load_stock_pool()
        except Exception as exc:
            LOGGER.exception("failed to load kuaixun stock pool: %s", exc)
            stock_pool = {}

        severity_four: list[tuple[FastNewsItem, dict[str, Any]]] = []
        for item in new_items:
            detail_text = ""
            hits = match_stock_pool(item, stock_pool)
            if hits:
                detail_text = self.client.fetch_detail(item.code)
                if self._send_stock_hit(item, hits, detail_text):
                    store.mark_sent(item)
                    summary.stock_hits += 1
                continue

            if not is_major_candidate(item):
                continue

            detail_text = self.client.fetch_detail(item.code)
            decision = judge_major_news(item, detail_text)
            severity = int(decision.get("severity") or 1)
            if not decision.get("push") or severity < 3:
                continue
            if severity >= 5:
                if self._send_major_news(item, decision):
                    store.mark_sent(item)
                    summary.major_single += 1
            else:
                severity_four.append((item, decision))

        if severity_four and self._send_major_news_batch(severity_four):
            for item, _decision in severity_four:
                store.mark_sent(item)
            summary.major_batch = len(severity_four)

        store.update_watermark(items)
        if not self.dry_run:
            store.save()
        return summary

    def _send_stock_hit(self, item: FastNewsItem, hits: list[Any], detail_text: str) -> bool:
        if self.dry_run:
            LOGGER.info("[dry-run] stock hit would notify: %s", item.title)
            return True
        return send_stock_hit(item, hits, detail_text)

    def _send_major_news(self, item: FastNewsItem, decision: dict[str, Any]) -> bool:
        if self.dry_run:
            LOGGER.info("[dry-run] major news would notify: %s", item.title)
            return True
        return send_major_news(item, decision)

    def _send_major_news_batch(self, items: list[tuple[FastNewsItem, dict[str, Any]]]) -> bool:
        if self.dry_run:
            LOGGER.info("[dry-run] major-news batch would notify: %d items", len(items))
            return True
        return send_major_news_batch(items)


def is_trading_window(clock: datetime | None = None) -> bool:
    now = clock or datetime.now(CST)
    if now.weekday() >= 5:
        return False
    current = now.time()
    return time(9, 0) <= current <= time(15, 10)


