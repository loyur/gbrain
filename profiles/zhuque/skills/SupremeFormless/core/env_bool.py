#!/usr/bin/env python3
"""
env_bool - 环境变量布尔工具函数

提供安全的环境变量布尔值解析，用于控制特性开关、调试模式等。
"""
from __future__ import annotations

import os
from typing import Optional


# 常见真值
_TRUE_VALUES = frozenset({"1", "true", "yes", "on", "enabled", "y"})
# 常见假值
_FALSE_VALUES = frozenset({"0", "false", "no", "off", "disabled", "n", ""})


def env_bool(
    key: str,
    default: bool = False,
    *,
    true_values: frozenset = _TRUE_VALUES,
    false_values: frozenset = _FALSE_VALUES,
) -> bool:
    """
    从环境变量读取布尔值。

    Args:
        key: 环境变量名
        default: 默认值（变量不存在时返回）
        true_values: 视为 True 的值集合
        false_values: 视为 False 的值集合

    Returns:
        解析后的布尔值

    Examples:
        >>> # 设置 DEBUG=true 后
        >>> env_bool("DEBUG")
        True
        >>> # 变量不存在
        >>> env_bool("MISSING_VAR", default=True)
        True
    """
    value = os.environ.get(key)
    if value is None:
        return default

    normalized = value.strip().lower()
    if normalized in true_values:
        return True
    if normalized in false_values:
        return False

    # 未知值：记录警告并返回默认值
    import warnings
    warnings.warn(
        f"env_bool: 未知值 '{value}' for env var '{key}', "
        f"returning default={default}. "
        f"Expected one of {true_values | false_values}",
        stacklevel=2,
    )
    return default


def env_int(key: str, default: int = 0) -> int:
    """
    从环境变量读取整数值。

    Args:
        key: 环境变量名
        default: 默认值

    Returns:
        解析后的整数值，解析失败返回默认值
    """
    value = os.environ.get(key)
    if value is None:
        return default
    try:
        return int(value.strip())
    except ValueError:
        import warnings
        warnings.warn(
            f"env_int: 无法解析 '{value}' for env var '{key}', returning default={default}",
            stacklevel=2,
        )
        return default


def env_float(key: str, default: float = 0.0) -> float:
    """
    从环境变量读取浮点数值。

    Args:
        key: 环境变量名
        default: 默认值

    Returns:
        解析后的浮点值，解析失败返回默认值
    """
    value = os.environ.get(key)
    if value is None:
        return default
    try:
        return float(value.strip())
    except ValueError:
        import warnings
        warnings.warn(
            f"env_float: 无法解析 '{value}' for env var '{key}', returning default={default}",
            stacklevel=2,
        )
        return default


def env_str(key: str, default: str = "") -> str:
    """
    从环境变量读取字符串值。

    Args:
        key: 环境变量名
        default: 默认值

    Returns:
        环境变量值或默认值
    """
    return os.environ.get(key, default).strip()


def env_list(key: str, default: Optional[list] = None, sep: str = ",") -> list:
    """
    从环境变量读取列表值。

    Args:
        key: 环境变量名
        default: 默认值
        sep: 分隔符

    Returns:
        解析后的列表，空变量返回默认值
    """
    if default is None:
        default = []
    value = os.environ.get(key)
    if value is None or not value.strip():
        return default
    return [item.strip() for item in value.split(sep) if item.strip()]
