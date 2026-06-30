#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票池类型常量 - 统一英文命名

重构后：推荐/备选 使用独立表（pool_recommend / pool_candidate）。
持仓池仍使用 stock_pool（pool_type='持仓'）。
代码层统一使用英文常量，通过 POOL_TABLE_MAP 映射到数据库表名。

阈值从 YAML 读取（向后兼容：YAML 不存在时 fallback 到默认值）。
"""

from __future__ import annotations

# ── YAML 驱动的可调阈值（向后兼容 fallback） ──
from skills.SupremeFormless.scoring.config import (
    get_recommend_threshold as _yaml_recommend_threshold,
    get_candidate_threshold as _yaml_candidate_threshold,
)

# === 英文常量（代码层统一使用） ===
POOL_RECOMMENDED = 'recommended_pool'   # 推荐池
POOL_CANDIDATE = 'candidate_pool'       # 备选池
POOL_PORTFOLIO = 'portfolio'            # 持仓池
POOL_LIVE = 'live_trading'              # 实盘池

# === 英文 → 独立表名映射 ===
POOL_TABLE_MAP = {
    POOL_RECOMMENDED: 'pool_recommend',
    POOL_CANDIDATE: 'pool_candidate',
    # POOL_PORTFOLIO 仍用 stock_pool（不在本次重构范围）
}

# === 英文 → 数据库中文值映射（兼容旧接口 / CLI） ===
POOL_DB_MAP = {
    POOL_RECOMMENDED: '推荐',
    POOL_CANDIDATE: '备选',
    POOL_PORTFOLIO: '持仓',
    POOL_LIVE: '实盘',
}

# === 数据库中文值 → 英文反向映射 ===
DB_POOL_MAP = {v: k for k, v in POOL_DB_MAP.items()}

# === CLI choices（同时接受英文和中文） ===
POOL_CLI_CHOICES = list(POOL_DB_MAP.keys()) + list(POOL_DB_MAP.values())

# === 评分阈值（从 YAML 读取，向后兼容） ===
SCORE_THRESHOLDS = {
    POOL_RECOMMENDED: _yaml_recommend_threshold(),   # >=此分进入推荐池
    POOL_CANDIDATE: _yaml_candidate_threshold(),     # 备选池阈值
}


def to_db(pool_type: str) -> str:
    """英文池名 → 数据库中文值"""
    return POOL_DB_MAP.get(pool_type, pool_type)


def from_db(pool_type: str) -> str:
    """数据库中文值 → 英文池名"""
    return DB_POOL_MAP.get(pool_type, pool_type)


def to_table(pool_type: str) -> str:
    """英文池名 → 独立表名。若该池类型没有独立表，返回 None。"""
    return POOL_TABLE_MAP.get(pool_type)


def all_db_values() -> list:
    """所有数据库中文池类型值"""
    return list(POOL_DB_MAP.values())
