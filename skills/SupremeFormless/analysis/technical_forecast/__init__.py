# -*- coding: utf-8 -*-
"""
Technical Forecast — 历史相似走势回测 + 概率预测
"""
from __future__ import annotations

from .fetcher import fetch_history
from .similarity import build_recent_window, build_candidate_windows, calc_similarities
from .forecaster import estimate, predict

__all__ = ["fetch_history", "build_recent_window", "build_candidate_windows",
           "calc_similarities", "estimate", "predict"]
