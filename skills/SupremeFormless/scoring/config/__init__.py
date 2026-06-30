# -*- coding: utf-8 -*-
"""策略配置 YAML 加载器 — 统一从 YAML 读取可调参数。

提供向后兼容：YAML 文件不存在时 fallback 到旧常量默认值。
供 parallel_score.py 和 pool/constants.py 等模块调用。
"""

from __future__ import annotations

import os
from typing import Any

# 尝试导入 yaml，失败时回退
try:
    import yaml  # type: ignore[import-untyped]
except ImportError:
    yaml = None  # type: ignore[assignment]

# ── 配置文件路径 ─────────────────────────────────────────────────────
_CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
_PROTOCOL_PATH = os.path.join(_CONFIG_DIR, "strategy_protocol.yaml")
_PARAMS_PATH = os.path.join(_CONFIG_DIR, "strategy_params.yaml")

# ── 默认值（与 YAML 一致，作为 fallback） ────────────────────────────
_DEFAULT_PARAMS: dict[str, Any] = {
    "tech_weight": 0.30,
    "fund_weight": 0.40,
    "data_weight": 0.10,
    "factor_weight_default": 0.20,
    "recommend_threshold": 80,
    "candidate_threshold": 50,
    "window_version": 1,
}

# ── 缓存 ─────────────────────────────────────────────────────────────
_cache: dict[str, Any] | None = None


def _load_params() -> dict[str, Any]:
    """从 strategy_params.yaml 加载参数，失败时返回默认值。"""
    global _cache
    if _cache is not None:
        return _cache

    if yaml is None:
        _cache = dict(_DEFAULT_PARAMS)
        return _cache

    if not os.path.isfile(_PARAMS_PATH):
        _cache = dict(_DEFAULT_PARAMS)
        return _cache

    try:
        with open(_PARAMS_PATH, "r", encoding="utf-8") as fh:
            data: dict[str, Any] = yaml.safe_load(fh) or {}
        # 用默认值填充缺失键
        params = dict(_DEFAULT_PARAMS)
        params.update(data)
        _cache = params
    except Exception:
        _cache = dict(_DEFAULT_PARAMS)

    return _cache


def load_param(key: str) -> Any:
    """加载单个参数值，不存在时返回 None。"""
    return _load_params().get(key)


def get_weight(name: str) -> float:
    """获取评分权重，返回 float。"""
    return float(load_param(name) or _DEFAULT_PARAMS.get(name, 0.0))


def get_threshold(name: str) -> int:
    """获取池阈值，返回 int。"""
    return int(load_param(name) or _DEFAULT_PARAMS.get(name, 80))


def reload() -> None:
    """清除缓存，下次调用时重新加载。"""
    global _cache
    _cache = None


# 导出缩写函数，保持调用简洁
def get_tech_weight() -> float:
    return get_weight("tech_weight")


def get_fund_weight() -> float:
    return get_weight("fund_weight")


def get_data_weight() -> float:
    return get_weight("data_weight")


def get_factor_weight_default() -> float:
    return get_weight("factor_weight_default")


def get_recommend_threshold() -> int:
    return get_threshold("recommend_threshold")


def get_candidate_threshold() -> int:
    return get_threshold("candidate_threshold")


def get_window_version() -> int:
    return int(load_param("window_version") or 1)
