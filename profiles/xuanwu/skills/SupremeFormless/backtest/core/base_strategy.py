# -*- coding: utf-8 -*-
"""回测策略基类。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BacktestStrategy(ABC):
    """最小回测策略接口。"""

    @abstractmethod
    def generate_signals(self, trade_date: str, state: dict[str, Any]) -> list[dict[str, Any]]:
        """根据日期和状态生成交易信号。"""

    def get_name(self) -> str:
        return self.__class__.__name__
