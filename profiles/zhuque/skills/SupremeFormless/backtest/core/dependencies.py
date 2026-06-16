# -*- coding: utf-8 -*-
"""Optional dependency loaders for backtest modules."""

from __future__ import annotations


def require_pandas(context: str = "当前功能"):
    """Import pandas lazily with a consistent actionable error message."""
    try:
        import pandas as pd
    except ModuleNotFoundError as exc:
        raise ImportError(f"{context} 需要 pandas，请先在当前环境安装 pandas") from exc
    return pd
