#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Feishu notification formatting for intraday kuaixun."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from .kuaixun_client import FastNewsItem
from .news_matcher import StockHit, describe_hits

DISCLAIMER = "⚠️ 仅作信息提醒，不构成交易指令"


def _send_feishu_message(message: str) -> bool:
    """Load notify.py directly to avoid importing modules/__init__.py side effects."""
    notify_path = Path(__file__).resolve().parents[1] / "modules" / "operations" / "notify.py"
    spec = importlib.util.spec_from_file_location("sf_operations_notify", str(notify_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load notify helper: {notify_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return bool(module.send_feishu_message(message))


def send_stock_hit(item: FastNewsItem, hits: list[StockHit], detail_text: str = "") -> bool:
    summary = item.summary or _first_line(detail_text)
    message = "\n".join(
        part
        for part in (
            f"【盘中快讯｜持仓命中】{item.title}",
            f"时间：{item.show_time}",
            f"命中：{describe_hits(hits)}",
            f"摘要：{summary}" if summary else "",
            f"链接：{item.detail_url}" if item.detail_url else "",
            DISCLAIMER,
        )
        if part
    )
    return _send_feishu_message(message)


def send_major_news(item: FastNewsItem, decision: dict[str, Any]) -> bool:
    message = _format_major_message(item, decision)
    return _send_feishu_message(message)


def send_major_news_batch(items: list[tuple[FastNewsItem, dict[str, Any]]]) -> bool:
    if not items:
        return True
    blocks = [_format_major_message(item, decision) for item, decision in items]
    return _send_feishu_message("\n\n---\n\n".join(blocks))


def _format_major_message(item: FastNewsItem, decision: dict[str, Any]) -> str:
    return "\n".join(
        part
        for part in (
            f"【盘中快讯｜重大新闻】{item.title}",
            f"时间：{item.show_time}",
            f"级别：{decision.get('severity', '')}/5",
            f"影响范围：{decision.get('market_scope', '')}",
            f"理由：{decision.get('reason', '')}",
            f"链接：{item.detail_url}" if item.detail_url else "",
        )
        if part
    )


def _first_line(text: str, limit: int = 240) -> str:
    compact = " ".join(str(text or "").split())
    return compact[:limit]
