# -*- coding: utf-8 -*-
"""
trade_audit — 交易行为审计独立模块。

参考 vibe-trading 的 analyze_trade_journal + behavioral-finance 思路，
基于 SupremeFormless 数据库交易记录实现行为偏差检测。
"""

from __future__ import annotations

from .reporter import main_audit

__all__ = ["main_audit"]
