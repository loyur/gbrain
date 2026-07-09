#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大象无形 - 批量评分模块 (Batch Scoring Module)
支持多进程/线程并发，整合现有评分模块

P0优先级功能：
1. 支持批量评分：一次对多只股票进行评分
2. 使用多进程/线程并发提升效率
3. 整合现有评分模块 (parallel_score.py)

Usage:
    python batch_scoring.py --stocks 600519.SH,000858.SZ,601318.SH
    python batch_scoring.py --pool 推荐
    python batch_scoring.py --pool all --workers 10
    python batch_scoring.py --file stocks.txt --output scores.json
"""

import os
import sys
import json
import time
import argparse
import asyncio
import importlib.util
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple, Any, Union
from dataclasses import dataclass, asdict
from pathlib import Path
import types

# 添加路径：支持在 skills/SupremeFormless 目录下直接执行且不依赖 PYTHONPATH。
_FILE_DIR = os.path.dirname(os.path.abspath(__file__))
_SF_ROOT = os.path.dirname(os.path.dirname(_FILE_DIR))
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(_SF_ROOT))
for _path in (
    _WORKSPACE_ROOT,
    _SF_ROOT,
    os.path.join(_SF_ROOT, 'modules'),
):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pandas as pd
import numpy as np
import psycopg
try:
    from psycopg_pool import ConnectionPool
except ModuleNotFoundError:
    class ConnectionPool:  # type: ignore[override]
        """轻量兜底：本地缺少 psycopg_pool 时退回直连。"""

        def __init__(self, conninfo: str, min_size: int = 1, max_size: int = 5):
            self.conninfo = conninfo

        def getconn(self):
            return psycopg.connect(self.conninfo)

        def putconn(self, conn):
            try:
                conn.close()
            except Exception:
                pass

SCORING_DIR = Path(__file__).resolve().parent


def _load_scoring_submodule(module_name: str):
    package_name = 'scoring.three_dimension'
    root_package_name = 'scoring'

    if root_package_name not in sys.modules:
        root_pkg = types.ModuleType(root_package_name)
        root_pkg.__path__ = [str(SCORING_DIR.parent)]
        sys.modules[root_package_name] = root_pkg

    if package_name not in sys.modules:
        pkg = types.ModuleType(package_name)
        pkg.__path__ = [str(SCORING_DIR)]
        sys.modules[package_name] = pkg

    full_name = f'{package_name}.{module_name}'
    if full_name in sys.modules:
        return sys.modules[full_name]

    spec = importlib.util.spec_from_file_location(full_name, SCORING_DIR / f'{module_name}.py')
    if spec is None or spec.loader is None:
        raise ImportError(f'无法加载 scoring 子模块: {module_name}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


from skills.SupremeFormless.scoring import pool_rules as _pool_rules
DEMOTE_TOTAL_THRESHOLD = _pool_rules.DEMOTE_TOTAL_THRESHOLD
DEMOTE_TREND_THRESHOLD = _pool_rules.DEMOTE_TREND_THRESHOLD
DEMOTE_MIN_STREAK_DAYS = _pool_rules.DEMOTE_MIN_STREAK_DAYS
WATCH_POOL_TREND_DELTA_THRESHOLD = _pool_rules.WATCH_POOL_TREND_DELTA_THRESHOLD
classify_recommend_pool_action = _pool_rules.classify_recommend_pool_action

try:
    _parallel_score = _load_scoring_submodule('parallel_score')
    ParallelStockScoring = _parallel_score.ParallelStockScoring
except (ModuleNotFoundError, FileNotFoundError) as exc:
    missing_optional = isinstance(exc, FileNotFoundError) or exc.name in {'talib', 'psycopg_pool'}
    if not missing_optional:
        raise

    class ParallelStockScoring:  # type: ignore[override]
        """缺少可选依赖或旧 parallel_score.py 时的兜底评分器，保证评分入口不中断。"""

        def __init__(self, db_conn: str):
            self.db_conn = db_conn

        def get_stock_name(self, ts_code: str) -> str:
            return ts_code

        def calculate_market_sentiment(self) -> float:
            return 50.0

        def calculate_total_score(
            self,
            ts_code: str,
            market_sentiment: float = 50.0,
            use_realtime: bool = False,
        ) -> Dict[str, Any]:
            return {
                'tech_score': 50.0,
                'news_score': 50.0,
                'data_score': 50.0,
                'fund_score': 50.0,
                'news_bonus': {
                    'sentiment': 'neutral',
                    'score': 0.0,
                    'reasoning': 'fallback scorer',
                    'news_count': 0,
                    'model': '',
                    'fallback': True,
                },
                'total_score': 50.0,
                'used_tushare_fallback': False,
                'used_realtime_quote': False,
                'realtime_quote_time': None,
                'realtime_dimensions': [],
                'historical_dimensions': ['tech', 'news', 'fund', 'data'],
            }
from skills.SupremeFormless.scoring.pool.constants import (
    POOL_RECOMMENDED, POOL_CANDIDATE, POOL_PORTFOLIO,
    to_db, from_db, to_table,
)


POOL_TYPE_MAP = {
    'recommend': POOL_RECOMMENDED,
    'backup': POOL_CANDIDATE,
    'hold': POOL_PORTFOLIO,
    # 兼容中文输入
    '推荐': POOL_RECOMMENDED,
    '备选': POOL_CANDIDATE,
    '持仓': POOL_PORTFOLIO,
}


def normalize_pool_type(pool_type: str) -> str:
    """标准化股票池类型（英文转中文，all 保持不变）。"""
    return POOL_TYPE_MAP.get(pool_type, pool_type)


def normalize_trade_date_text(value: Optional[Union[str, date, datetime]] = None) -> str:
    """Normalize a trade date value to YYYYMMDD text."""
    if value is None:
        raw = os.environ.get("SCORE_TRADE_DATE") or datetime.now().strftime("%Y%m%d")
    elif isinstance(value, datetime):
        raw = value.strftime("%Y%m%d")
    elif isinstance(value, date):
        raw = value.strftime("%Y%m%d")
    else:
        raw = str(value)

    compact = raw.strip().replace("-", "")[:8]
    if len(compact) != 8 or not compact.isdigit():
        raise ValueError(f"invalid trade_date: {value!r}")
    return compact


def trade_date_text_to_date(value: Optional[Union[str, date, datetime]] = None) -> date:
    return datetime.strptime(normalize_trade_date_text(value), "%Y%m%d").date()


def resolve_trade_date_from_db(
    db_conn: str,
    requested: Optional[Union[str, date, datetime]] = None,
    *,
    verbose: bool = True,
) -> str:
    """Return requested trade date if stock_daily has data, else latest prior trade date."""
    requested_text = normalize_trade_date_text(requested)
    try:
        with psycopg.connect(db_conn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT d
                    FROM (
                        SELECT DISTINCT replace(trade_date::text, '-', '') AS d
                        FROM public.stock_daily
                        WHERE trade_date IS NOT NULL
                    ) x
                    WHERE d <= %s
                    ORDER BY d DESC
                    LIMIT 1
                    """,
                    (requested_text,),
                )
                row = cur.fetchone()
                resolved = str(row[0]) if row and row[0] else None
                if resolved is None:
                    cur.execute(
                        """
                        SELECT MAX(d)
                        FROM (
                            SELECT DISTINCT replace(trade_date::text, '-', '') AS d
                            FROM public.stock_daily
                            WHERE trade_date IS NOT NULL
                        ) x
                        """
                    )
                    row = cur.fetchone()
                    resolved = str(row[0]) if row and row[0] else None
    except Exception as exc:
        if verbose:
            print(f"[BatchScoring] 交易日回退检查失败，使用请求日期 {requested_text}: {exc}")
        return requested_text

    if not resolved:
        return requested_text
    if resolved != requested_text and verbose:
        print(f"[BatchScoring] {requested_text} 非交易日或缺少 stock_daily，回退到最近交易日 {resolved}")
    return resolved


def cross_sectional_normalize(scores_dict: dict) -> dict:
    """跨股票 z-score 归一化，映射到 0-100

    对每个评分维度在全部股票间做 z-score 标准化，
    使评分具有真实的排名意义。

    Args:
        scores_dict: {ts_code: raw_score, ...}
    Returns:
        {ts_code: normalized_score, ...}
    """
    if not scores_dict:
        return {}
    values = np.array(list(scores_dict.values()), dtype=float)
    mean = np.nanmean(values)
    std = np.nanstd(values)
    if std < 1e-6:
        return {k: 50.0 for k in scores_dict}
    z = (values - mean) / std
    z_clipped = np.clip(z, -3.0, 3.0)
    normalized = (z_clipped / 3.0) * 40.0 + 50.0
    return dict(zip(scores_dict.keys(), normalized))


def stretch_total_scores(
    results: List['ScoreResult'],
    mean: float | None = None,
    std: float | None = None,
) -> None:
    """对合成后的 total_score 做横截面 z-score 拉伸（原地修改）。

    维度层（tech/fund/data）各自归一化为 SD≈13.33，但加权平均合成 total 时
    方差被压缩（实测 SD≈6.5）。此函数在合成后对 total 再做一次 z-score→[0,100]
    拉伸，把 [45,60] 窄带展开为全分布，恢复区分度。变换单调、保均值，不改变排序。

    拉伸输入取 pre_stretch_total_score（维度归一化后、未拉伸的合成分）。若该字段为
    None（未经 _apply_cross_sectional_normalization 的批次，如纯 quick_score），则
    退回用当前 total_score 并固化为 pre_stretch。这样无论被调用几次，都基于同一个
    未拉伸输入做拉伸，避免叠加（double-stretch）。

    Args:
        results: ScoreResult 列表（仅对 error is None 的项拉伸）
        mean: 外部基准均值（单股查询用历史基准）；None 时用当前批次均值
        std: 外部基准标准差；None 时用当前批次标准差
    """
    valid = [r for r in results if r.error is None]
    if len(valid) < 2:
        return

    # 固化 pre_stretch_total_score（首次拉伸时），后续一律从 pre_stretch 读，保证幂等
    for r in valid:
        if r.pre_stretch_total_score is None:
            r.pre_stretch_total_score = r.total_score

    values = np.array([float(r.pre_stretch_total_score) for r in valid], dtype=float)
    if mean is None:
        mean = float(np.nanmean(values))
    if std is None:
        std = float(np.nanstd(values))
    if std < 1e-6:
        return  # 常数列无需拉伸

    z = (values - mean) / std
    z_clipped = np.clip(z, -3.0, 3.0)
    stretched = z_clipped / 3.0 * 40.0 + 50.0

    for r, new_score in zip(valid, stretched):
        r.total_score = round(float(new_score), 2)
        r.total_score_stretched = True


@dataclass
class ScoreResult:
    """评分结果数据类"""
    ts_code: str
    name: str = ""
    tech_score: float = 50.0
    news_score: float = 50.0
    news_sentiment_present: bool = False
    data_score: float = 50.0
    fund_score: float = 50.0
    factor_score: float = 50.0
    # 注意: market_sentiment/trending_score 为展示或独立调池字段，不参与 total_score 计算
    # total_score = clamp(tech*0.30 + fund*0.40 + data*0.10 + factor*0.20 + news_bonus_effective)
    market_sentiment: float = 50.0
    news_bonus: Optional[dict[str, Any]] = None
    trending_score: Optional[float] = None
    trending_is_valid: bool = False
    pnl_score: float = 50.0
    total_score: float = 50.0
    rank: int = 0
    error: Optional[str] = None
    scored_at: str = ""
    # Tushare fallback 标记，用于避免失真分数参与调池判定
    used_tushare_fallback: bool = False
    pool_action: Optional[str] = None
    pool_reason: Optional[Union[str, list[str]]] = None
    watch_pool: bool = False
    trend_delta: float = 0.0
    demote_streak_days: int = 0
    used_realtime_quote: bool = False
    realtime_quote_time: Optional[str] = None
    realtime_dimensions: Optional[list[str]] = None
    historical_dimensions: Optional[list[str]] = None
    data_health_risk: bool = False
    data_health_detail: Optional[dict[str, Any]] = None
    # 横截面归一化前的原始分数（用于回测对比）
    raw_tech_score: Optional[float] = None
    raw_fund_score: Optional[float] = None
    raw_data_score: Optional[float] = None
    raw_total_score: Optional[float] = None
    # 维度归一化后、total 拉伸前的合成分；拉伸输入基准，保证多次拉伸幂等不叠加
    pre_stretch_total_score: Optional[float] = None
    # total_score 是否经过合成后 z-score 拉伸（区分仅维度归一化的中间态）
    total_score_stretched: bool = False

    def to_dict(self) -> Dict:
        d = asdict(self)
        # 序列化时排除内部字段
        d.pop('used_tushare_fallback', None)
        return d


class BatchStockScoring:
    """
    批量股票评分器
    
    特性：
    - 支持多进程/线程并发
    - 自动缓存大盘情绪（所有股票共享）
    - 支持进度回调
    - 结果持久化到数据库
    """
    
    def __init__(self, 
                 db_conn: str = None,
                 max_workers: int = None,
                 use_processes: bool = False,
                 cache_ttl: int = 300,
                 prefetch_latest_pnl: bool = True,
                 use_realtime: bool = False):
        """
        初始化批量评分器
        
        Args:
            db_conn: 数据库连接字符串
            max_workers: 最大并发数，默认CPU核心数
            use_processes: 是否使用多进程（默认多线程）
            cache_ttl: 缓存有效期（秒）
        """
        self.db_conn_str = db_conn or self._get_db_url()
        self.max_workers = max_workers or min(mp.cpu_count() * 2, 20)
        self.use_processes = use_processes
        self.cache_ttl = cache_ttl
        self.prefetch_latest_pnl = prefetch_latest_pnl
        self.use_realtime = use_realtime
        self.requested_trade_date = trade_date_text_to_date()
        
        # 创建连接池
        self.conn_pool = ConnectionPool(
            conninfo=self.db_conn_str,
            min_size=1,
            max_size=self.max_workers + 5
        )
        self.effective_trade_date = self._resolve_effective_trade_date(self.requested_trade_date)
        self.using_trade_date_fallback = self.effective_trade_date != self.requested_trade_date
        self.trade_date_str = self._compact_trade_date(self.effective_trade_date)
        os.environ["SCORE_TRADE_DATE"] = self.trade_date_str
        if self.using_trade_date_fallback and not self.use_realtime:
            print(
                "⚠️ 当前日期无 stock_daily 行情，评分日期回退到最近交易日: "
                f"{self.effective_trade_date.isoformat()}"
            )
            self._delete_neutral_scores_for_requested_fallback_date()
        
        # 缓存大盘情绪（所有股票共享）
        self._market_sentiment: Optional[float] = None
        self._market_sentiment_time: Optional[float] = None
        
        # 复用评分器实例（避免每只股票 new 一个连接池）
        self._scorer: Optional[ParallelStockScoring] = None
        
        # 并发控制：信号量限制同时进行的评分数量
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._rate_limit = 10  # 每秒最大请求数
        self._min_interval = 1.0 / self._rate_limit  # 最小请求间隔
        
    def _get_db_url(self) -> str:
        """获取数据库连接URL"""
        try:
            from skills.SupremeFormless.core import Config
            return Config.get_db_url()
        except:
            host = os.environ.get('DB_HOST', '127.0.0.1')
            port = os.environ.get('DB_PORT', '5432')
            dbname = os.environ.get('DB_NAME', 'supremeformless')
            user = os.environ.get('DB_USER', 'postgres')
            password = os.environ.get('DB_PASSWORD', '')
            return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"
    
    def _get_connection(self):
        """从连接池获取连接"""
        return self.conn_pool.getconn()
    
    def _put_connection(self, conn):
        """归还连接到连接池"""
        if conn:
            try:
                conn.rollback()
            except:
                pass
        self.conn_pool.putconn(conn)

    @staticmethod
    def _compact_trade_date(trade_date: date) -> str:
        return trade_date.strftime('%Y%m%d')

    @staticmethod
    def _date_from_compact(value: str) -> Optional[date]:
        try:
            return datetime.strptime(value, '%Y%m%d').date()
        except (TypeError, ValueError):
            return None

    def _resolve_effective_trade_date(self, requested_date: date) -> date:
        """如果请求日期无 stock_daily 行情，回退到最近一个有行情的交易日。"""
        requested = self._compact_trade_date(requested_date)
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                WITH trade_dates AS (
                    SELECT DISTINCT left(replace(trade_date::text, '-', ''), 8) AS trade_date
                    FROM public.stock_daily
                    WHERE trade_date IS NOT NULL
                )
                SELECT trade_date
                FROM trade_dates
                WHERE trade_date <= %s
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (requested,),
            )
            row = cur.fetchone()
            if not row or not row[0]:
                return requested_date
            return self._date_from_compact(str(row[0])) or requested_date
        except Exception as exc:
            print(f"⚠️ 交易日检测失败，继续使用当前日期 {requested}: {exc}")
            return requested_date
        finally:
            cur.close()
            self._put_connection(conn)

    def _delete_neutral_scores_for_requested_fallback_date(self) -> int:
        """清理非交易日请求日期遗留的全 50 中性评分，避免报告误读最新日期。"""
        requested = self.requested_trade_date
        if requested == self.effective_trade_date:
            return 0

        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                DELETE FROM public.stock_score
                WHERE trade_date = %s
                  AND COALESCE(tech_score, 50) = 50
                  AND COALESCE(news_score, 50) = 50
                  AND COALESCE(data_score, 50) = 50
                  AND COALESCE(fund_score, 50) = 50
                  AND COALESCE(total_score, 50) = 50
                  AND COALESCE(market_sentiment, 50) = 50
                  AND fallback_flags IS NULL
                """,
                (requested,),
            )
            deleted = cur.rowcount or 0
            conn.commit()
            if deleted:
                print(
                    "🧹 已清理非交易日请求日期的全 50 残留评分: "
                    f"{requested.isoformat()} {deleted} 条"
                )
            return deleted
        except Exception as exc:
            conn.rollback()
            print(f"⚠️ 清理非交易日全 50 残留评分失败: {exc}")
            return 0
        finally:
            cur.close()
            self._put_connection(conn)

    def _fetch_cached_score_results(self, stocks: List[str]) -> Dict[str, ScoreResult]:
        """非交易日回退时，读取最近交易日已入库的三维评分。"""
        unique_codes = list(dict.fromkeys([code for code in stocks if code]))
        if not unique_codes:
            return {}

        compact_date = self._compact_trade_date(self.effective_trade_date)
        conn = self._get_connection()
        cur = conn.cursor()
        cached: Dict[str, ScoreResult] = {}
        try:
            cur.execute(
                """
                WITH latest_scores AS (
                    SELECT DISTINCT ON (ss.ts_code)
                        ss.ts_code,
                        ss.tech_score,
                        ss.news_score,
                        ss.data_score,
                        ss.fund_score,
                        ss.total_score,
                        ss.market_sentiment,
                        ss.rank_score,
                        ss.created_at,
                        ss.fallback_flags
                    FROM public.stock_score ss
                    WHERE ss.ts_code = ANY(%s)
                      AND left(replace(ss.trade_date::text, '-', ''), 8) = %s
                    ORDER BY ss.ts_code, ss.created_at DESC NULLS LAST
                ),
                latest_pnl AS (
                    SELECT DISTINCT ON (ps.ts_code)
                        ps.ts_code,
                        ps.score
                    FROM public.stock_pnl_score_daily ps
                    WHERE ps.ts_code = ANY(%s)
                      AND left(replace(ps.trade_date::text, '-', ''), 8) <= %s
                    ORDER BY ps.ts_code, left(replace(ps.trade_date::text, '-', ''), 8) DESC
                )
                SELECT
                    s.ts_code,
                    s.tech_score,
                    s.news_score,
                    s.data_score,
                    s.fund_score,
                    s.total_score,
                    s.market_sentiment,
                    s.rank_score,
                    s.created_at,
                    s.fallback_flags,
                    p.score
                FROM latest_scores s
                LEFT JOIN latest_pnl p ON p.ts_code = s.ts_code
                """,
                (unique_codes, compact_date, unique_codes, compact_date),
            )
            for row in cur.fetchall():
                ts_code = str(row[0])
                cached[ts_code] = ScoreResult(
                    ts_code=ts_code,
                    name=ts_code,
                    tech_score=float(row[1]) if row[1] is not None else 50.0,
                    news_score=float(row[2]) if row[2] is not None else 50.0,
                    data_score=float(row[3]) if row[3] is not None else 50.0,
                    fund_score=float(row[4]) if row[4] is not None else 50.0,
                    total_score=float(row[5]) if row[5] is not None else 50.0,
                    market_sentiment=float(row[6]) if row[6] is not None else 50.0,
                    rank=int(row[7]) if row[7] is not None else 0,
                    scored_at=str(row[8]) if row[8] is not None else "",
                    news_bonus=(
                        row[9].get('news_bonus')
                        if isinstance(row[9], dict) and isinstance(row[9].get('news_bonus'), dict)
                        else None
                    ),
                    pnl_score=float(row[10]) if row[10] is not None else 50.0,
                )
        except Exception as exc:
            print(f"⚠️ 读取最近交易日评分失败: {exc}")
            return {}
        finally:
            cur.close()
            self._put_connection(conn)

        return cached
    
    def _get_scorer(self) -> ParallelStockScoring:
        """获取复用评分器实例（线程安全）"""
        if self._scorer is None:
            self._scorer = ParallelStockScoring(self.db_conn_str)
        return self._scorer
    
    def get_market_sentiment(self, force_refresh: bool = False) -> float:
        """
        获取大盘情绪分（带缓存）
        
        Args:
            force_refresh: 强制刷新缓存
            
        Returns:
            大盘情绪分 (0-100)
        """
        now = time.time()
        
        # 检查缓存是否有效
        if (not force_refresh and 
            self._market_sentiment is not None and 
            self._market_sentiment_time is not None and
            now - self._market_sentiment_time < self.cache_ttl):
            return self._market_sentiment
        
        # 计算大盘情绪（复用评分器避免重复建连接池）
        scorer = self._get_scorer()
        self._market_sentiment = scorer.calculate_market_sentiment()
        self._market_sentiment_time = now
        
        return self._market_sentiment
    
    def _fetch_pnl_scores_batch(self, ts_codes: List[str]) -> Dict[str, float]:
        """批量预加载 PNL 评分，消除 N+1 查询。

        Args:
            ts_codes: 股票代码列表

        Returns:
            Dict mapping ts_code -> latest pnl_score (默认 50.0)
        """
        if not ts_codes:
            return {}

        unique_codes = list(dict.fromkeys(ts_codes))
        pnl_map: Dict[str, float] = {}

        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT DISTINCT ON (ts_code)
                    ts_code, score
                FROM stock_pnl_score_daily
                WHERE ts_code = ANY(%s)
                ORDER BY ts_code, trade_date DESC
                """,
                (unique_codes,),
            )
            for ts_code, score in cur.fetchall():
                pnl_map[ts_code] = float(score) if score is not None else 50.0
        except Exception as e:
            print(f"[BatchScoring] 批量预加载 PNL 失败: {e}")
        finally:
            if cur:
                cur.close()
            if conn:
                self._put_connection(conn)

        # 未查询到的默认 50.0
        for code in unique_codes:
            if code not in pnl_map:
                pnl_map[code] = 50.0

        return pnl_map

    def _score_single_stock(self, ts_code: str, pnl_map: Dict[str, float] = None) -> ScoreResult:
        """
        评分单只股票（用于多进程/线程）
        
        Args:
            ts_code: 股票代码
            pnl_map: 预加载的 PNL 评分字典（可选，用于消除 N+1）
            
        Returns:
            ScoreResult对象
        """
        try:
            # 复用评分器实例（ConnectionPool 线程安全）
            scorer = self._get_scorer()

            # 获取股票名称
            name = scorer.get_stock_name(ts_code)

            # 获取大盘情绪（从缓存）
            market_sentiment = self.get_market_sentiment()

            # 计算评分
            if self.use_realtime:
                scores = scorer.calculate_total_score(ts_code, market_sentiment, use_realtime=True)
            else:
                scores = scorer.calculate_total_score(ts_code, market_sentiment)

            # 使用预加载的 PNL 评分（消除 N+1）
            pnl_score = 50.0
            if pnl_map is not None:
                pnl_score = pnl_map.get(ts_code, 50.0)
            elif self.prefetch_latest_pnl:
                conn = None
                cur = None
                try:
                    conn = self._get_connection()
                    cur = conn.cursor()
                    cur.execute(
                        """
                        SELECT score
                        FROM stock_pnl_score_daily
                        WHERE ts_code=%s
                        ORDER BY trade_date DESC
                        LIMIT 1
                        """,
                        (ts_code,)
                    )
                    row = cur.fetchone()
                    if row and row[0] is not None:
                        pnl_score = float(row[0])
                except Exception:
                    pnl_score = 50.0
                finally:
                    if cur:
                        cur.close()
                    if conn:
                        self._put_connection(conn)

            # 检测 Tushare fallback
            used_tushare = scores.get('used_tushare_fallback', False)
            
            return ScoreResult(
                ts_code=ts_code,
                name=name,
                tech_score=scores.get('tech_score', 50.0),
                news_score=scores.get('news_score', 50.0),
                news_sentiment_present=bool(scores.get('news_sentiment_present', False)),
                data_score=scores.get('data_score', 50.0),
                fund_score=scores.get('fund_score', 50.0),
                factor_score=scores.get('factor_score', 50.0),
                market_sentiment=market_sentiment,
                news_bonus=scores.get('news_bonus') if isinstance(scores.get('news_bonus'), dict) else None,
                pnl_score=pnl_score,
                total_score=scores.get('total_score', 50.0),
                scored_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                used_tushare_fallback=used_tushare,
                used_realtime_quote=bool(scores.get('used_realtime_quote', False)),
                realtime_quote_time=scores.get('realtime_quote_time'),
                realtime_dimensions=scores.get('realtime_dimensions'),
                historical_dimensions=scores.get('historical_dimensions'),
            )
            
        except Exception as e:
            return ScoreResult(
                ts_code=ts_code,
                name=ts_code,
                error=str(e),
                scored_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            )

    @staticmethod
    def _apply_cross_sectional_normalization(results: List['ScoreResult']) -> None:
        """对成功评分的结果做横截面 z-score 归一化（原地修改）。

        归一化维度：tech_score, fund_score, data_score。
        factor_score 和 news_bonus 不做归一化（有独立含义）。
        归一化后按 tech*0.30 + fund*0.40 + data*0.10 + factor*0.20 + news_bonus_effective
        重新计算 total_score。
        """
        valid = [r for r in results if r.error is None]
        if len(valid) < 2:
            return  # 少于 2 只无需归一化

        # 收集原始分数
        tech_raw = {r.ts_code: r.tech_score for r in valid}
        fund_raw = {r.ts_code: r.fund_score for r in valid}
        data_raw = {r.ts_code: r.data_score for r in valid}

        # z-score 归一化
        tech_norm = cross_sectional_normalize(tech_raw)
        fund_norm = cross_sectional_normalize(fund_raw)
        data_norm = cross_sectional_normalize(data_raw)

        # 写回并重算 total_score
        for r in valid:
            # 保留原始分数（维度归一化前，供回测对比）
            r.raw_tech_score = r.tech_score
            r.raw_fund_score = r.fund_score
            r.raw_data_score = r.data_score
            r.raw_total_score = r.total_score

            # 替换为归一化分数
            r.tech_score = round(tech_norm.get(r.ts_code, r.tech_score), 2)
            r.fund_score = round(fund_norm.get(r.ts_code, r.fund_score), 2)
            r.data_score = round(data_norm.get(r.ts_code, r.data_score), 2)

            # 重算 total_score：tech*0.30 + fund*0.40 + data*0.10 + factor*0.20 + news_bonus*0.33
            base_score = (
                r.tech_score * 0.30
                + r.fund_score * 0.40
                + r.data_score * 0.10
                + r.factor_score * 0.20
            )
            news_bonus_score = 0.0
            if isinstance(r.news_bonus, dict):
                raw_bonus = r.news_bonus.get('score')
                if raw_bonus is not None:
                    try:
                        news_bonus_score = float(raw_bonus) * 0.33
                    except (TypeError, ValueError):
                        pass
            r.total_score = round(max(0.0, min(100.0, base_score + news_bonus_score)), 2)

        # 合成后对 total 再做一次 z-score 拉伸，恢复被加权平均压缩的区分度。
        # 此处用当前批次基准；四池全量评分会在 _run_pool_scoring_sequence 末尾用全池
        # 基准统一重拉一次（apply_total_score_stretch），覆盖各池子集基准。
        stretch_total_scores(valid)

    def score_stocks(self,
                     stocks: List[str],
                     progress_callback=None) -> List[ScoreResult]:
        """
        批量评分股票（多线程版本）
        
        优化：预加载 PNL 评分到内存字典，消除 N+1 查询。
        
        Args:
            stocks: 股票代码列表
            progress_callback: 进度回调函数 (completed, total, result)
            
        Returns:
            ScoreResult列表
        """
        if not stocks:
            return []

        cached_results: Dict[str, ScoreResult] = {}
        stocks_to_score = stocks
        if self.using_trade_date_fallback and not self.use_realtime:
            cached_results = self._fetch_cached_score_results(stocks)
            stocks_to_score = [code for code in stocks if code not in cached_results]
            if cached_results:
                print(
                    f"📦 已读取最近交易日 {self.effective_trade_date.isoformat()} "
                    f"入库评分: {len(cached_results)}/{len(set(stocks))} 只"
                )
            if not stocks_to_score:
                results = list(cached_results.values())
                results.sort(key=lambda x: x.total_score, reverse=True)
                for i, result in enumerate(results):
                    result.rank = i + 1
                return results
            print(f"⚠️ 最近交易日评分缺失 {len(stocks_to_score)} 只，将继续实时计算缺口")
        
        results = []
        total = len(stocks_to_score)
        completed = 0
        
        print(f"🔄 开始批量评分: {total}只股票, {self.max_workers}并发, 速率限制{self._rate_limit}/秒")
        start_time = time.time()
        last_request_time = 0  # 上次请求时间
        
        # 预获取大盘情绪（缓存）
        self.get_market_sentiment()
        scorer = self._get_scorer()
        if hasattr(scorer, "prefetch_stock_names"):
            scorer.prefetch_stock_names(stocks_to_score)
        if hasattr(scorer, "prefetch_stock_rows"):
            scorer.prefetch_stock_rows(stocks_to_score)
        
        # 【P1 优化】批量预加载 PNL 评分，消除 N+1
        pnl_map = {}
        if self.prefetch_latest_pnl:
            print(f"📦 预加载 PNL 评分...")
            pnl_map = self._fetch_pnl_scores_batch(stocks_to_score)
            print(f"   已缓存 {len(pnl_map)} 只股票的 PNL 评分")
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # 提交所有任务（传递预加载的 pnl_map）
            future_to_stock = {
                executor.submit(self._score_single_stock, ts_code, pnl_map): ts_code 
                for ts_code in stocks_to_score
            }
            
            # 处理完成的任务
            for future in as_completed(future_to_stock):
                # 速率控制：确保请求间隔
                current_time = time.time()
                elapsed_since_last = current_time - last_request_time
                if elapsed_since_last < self._min_interval:
                    time.sleep(self._min_interval - elapsed_since_last)
                last_request_time = time.time()
                
                result = future.result()
                results.append(result)
                completed += 1
                
                # 进度回调
                if progress_callback:
                    progress_callback(completed, total, result)
                
                # 打印进度
                if completed % 10 == 0 or completed == total:
                    elapsed = time.time() - start_time
                    speed = completed / elapsed if elapsed > 0 else 0
                    eta = (total - completed) / speed if speed > 0 else 0
                    print(f"   进度: {completed}/{total} ({completed/total*100:.1f}%) "
                          f"| 速度: {speed:.1f}只/秒 | 预计剩余: {eta:.0f}秒")
        
        elapsed = time.time() - start_time
        print(f"✅ 批量评分完成: {len(results)}只, 耗时{elapsed:.1f}秒, "
              f"平均{len(results)/elapsed:.1f}只/秒")
        
        # 按总分排序
        results = list(cached_results.values()) + results

        # 横截面归一化（z-score 跨股排名）
        self._apply_cross_sectional_normalization(results)

        valid_results = [r for r in results if r.error is None]
        valid_results.sort(key=lambda x: x.total_score, reverse=True)
        
        # 添加排名
        for i, r in enumerate(valid_results):
            r.rank = i + 1
        
        # 合并错误结果
        error_results = [r for r in results if r.error is not None]
        return valid_results + error_results
    
    def score_stocks_process(self, 
                            stocks: List[str],
                            progress_callback=None) -> List[ScoreResult]:
        """
        批量评分股票（多进程版本）
        
        注意：多进程模式下无法共享数据库连接池，
        每个进程会创建独立连接
        
        Args:
            stocks: 股票代码列表
            progress_callback: 进度回调函数
            
        Returns:
            ScoreResult列表
        """
        if not stocks:
            return []

        if self.using_trade_date_fallback:
            cached_results = self._fetch_cached_score_results(stocks)
            if len(cached_results) == len(set(stocks)):
                results = list(cached_results.values())
                results.sort(key=lambda x: x.total_score, reverse=True)
                for i, result in enumerate(results):
                    result.rank = i + 1
                print(
                    f"📦 已读取最近交易日 {self.effective_trade_date.isoformat()} "
                    f"入库评分: {len(results)} 只"
                )
                return results
        
        # 多进程模式下，先获取大盘情绪并序列化传递
        scorer = ParallelStockScoring(self.db_conn_str)
        market_sentiment = scorer.calculate_market_sentiment()
        
        results = []
        total = len(stocks)
        completed = 0
        
        print(f"🔄 开始批量评分(多进程): {total}只股票, {self.max_workers}进程, 速率限制{self._rate_limit}/秒")
        start_time = time.time()
        last_request_time = 0
        
        # 使用进程池
        with ProcessPoolExecutor(max_workers=self.max_workers) as executor:
            # 提交所有任务（传递market_sentiment）
            future_to_stock = {
                executor.submit(
                    _score_single_stock_process, 
                    ts_code, 
                    self.db_conn_str,
                    market_sentiment,
                    self.use_realtime
                ): ts_code 
                for ts_code in stocks
            }
            
            # 处理完成的任务
            for future in as_completed(future_to_stock):
                # 速率控制
                current_time = time.time()
                elapsed_since_last = current_time - last_request_time
                if elapsed_since_last < self._min_interval:
                    time.sleep(self._min_interval - elapsed_since_last)
                last_request_time = time.time()
                
                result = future.result()
                results.append(result)
                completed += 1
                
                if progress_callback:
                    progress_callback(completed, total, result)
                
                if completed % 10 == 0 or completed == total:
                    elapsed = time.time() - start_time
                    speed = completed / elapsed if elapsed > 0 else 0
                    print(f"   进度: {completed}/{total} ({completed/total*100:.1f}%) "
                          f"| 速度: {speed:.1f}只/秒")
        
        elapsed = time.time() - start_time
        print(f"✅ 批量评分完成: {len(results)}只, 耗时{elapsed:.1f}秒")
        
        # 排序
        # 横截面归一化（z-score 跨股排名）
        self._apply_cross_sectional_normalization(results)

        valid_results = [r for r in results if r.error is None]
        valid_results.sort(key=lambda x: x.total_score, reverse=True)
        for i, r in enumerate(valid_results):
            r.rank = i + 1
        
        error_results = [r for r in results if r.error is not None]
        return valid_results + error_results
    
    def score_stocks_multi_agent(self, 
                                  stocks: List[str],
                                  progress_callback=None) -> List[ScoreResult]:
        """
        多智能体评分（增强版）
        
        使用多Agent进行更精准的评分：
        - 技术分析Agent
        - 新闻舆情Agent
        - 基本面Agent
        - 风险评估Agent
        
        Args:
            stocks: 股票代码列表
            progress_callback: 进度回调
            
        Returns:
            ScoreResult列表
        """
        try:
            from scoring.multi_agent_scorer import MultiAgentScorer
            
            print(f"🔄 开始多智能体评分: {len(stocks)}只股票")
            scorer = MultiAgentScorer(self.db_conn_str)
            agent_results = scorer.score_batch(stocks, max_workers=2)
            
            # 转换为ScoreResult格式
            results = []
            for r in agent_results:
                score_result = ScoreResult(
                    ts_code=r.ts_code,
                    name=r.name or r.ts_code,
                    tech_score=r.technical_score,
                    news_score=r.news_score,
                    data_score=r.fundamental_score,
                    market_sentiment=r.risk_score,
                    total_score=r.total_score,
                    error=r.error,
                    scored_at=r.scored_at
                )
                results.append(score_result)
                
                if progress_callback:
                    progress_callback(len(results), len(stocks), score_result)
            
            print(f"✅ 多智能体评分完成: {len(results)}只")
            return results
            
        except ImportError as e:
            print(f"⚠️ 多智能体模块未安装，回退到标准评分: {e}")
            return self.score_stocks(stocks, progress_callback)
        except Exception as e:
            print(f"⚠️ 多智能体评分失败: {e}")
            return self.score_stocks(stocks, progress_callback)
    
    def save_scores_to_db(self, results: List[ScoreResult], 
                          batch_size: int = 50) -> int:
        """
        批量保存评分结果到数据库
        
        Args:
            results: 评分结果列表
            batch_size: 批量插入大小
            
        Returns:
            成功保存的数量
        """
        if not results:
            return 0
        
        conn = self._get_connection()
        cur = conn.cursor()
        saved = 0
        trade_date = self.effective_trade_date
        
        try:
            for i, result in enumerate(results):
                if result.error:
                    continue
                
                try:
                    # 构建数据质量标记
                    fallback_flags_payload = {}
                    if result.used_tushare_fallback:
                        fallback_flags_payload['used_tushare_fallback'] = True
                    if result.data_health_risk:
                        fallback_flags_payload['data_health_risk'] = True
                        if result.data_health_detail:
                            fallback_flags_payload['data_health_detail'] = result.data_health_detail
                    if result.news_bonus:
                        fallback_flags_payload['news_bonus'] = result.news_bonus
                    fallback_flags = (
                        psycopg.types.json.Json(fallback_flags_payload)
                        if fallback_flags_payload else None
                    )
                    
                    cur.execute("""
                        INSERT INTO stock_score 
                        (ts_code, trade_date, tech_score, news_score, data_score, 
                         fund_score, total_score, market_sentiment,
                         rank_score, created_at, fallback_flags)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s)
                        ON CONFLICT (ts_code, trade_date) DO UPDATE SET
                            tech_score = EXCLUDED.tech_score,
                            news_score = EXCLUDED.news_score,
                            data_score = EXCLUDED.data_score,
                            fund_score = EXCLUDED.fund_score,
                            total_score = EXCLUDED.total_score,
                            market_sentiment = EXCLUDED.market_sentiment,
                            rank_score = EXCLUDED.rank_score,
                            created_at = EXCLUDED.created_at,
                            fallback_flags = EXCLUDED.fallback_flags
                    """, (
                        result.ts_code, 
                        trade_date,
                        result.tech_score,
                        result.news_score, 
                        result.data_score,
                        result.fund_score,
                        result.total_score,
                        result.market_sentiment,
                        result.rank,
                        fallback_flags
                    ))
                    
                    saved += 1
                    
                    # 批量提交
                    if saved % batch_size == 0:
                        conn.commit()
                        print(f"   已保存: {saved}/{len(results)}")
                        
                except Exception as e:
                    print(f"   保存失败 {result.ts_code}: {e}")
            
            # 回望：为高分股自动创建 hindsight_claim
            try:
                self._create_hindsight_claims(conn, results, threshold=80)
            except Exception:
                pass

            conn.commit()
            print(f"✅ 数据库保存完成: {saved}条")
            return saved

        finally:
            cur.close()
            self._put_connection(conn)

    def refresh_total_scores_to_db(self, results: List['ScoreResult']) -> int:
        """全池统一拉伸后，轻量 UPDATE stock_score.total_score。

        四池逐池 save 时 total 是各池子集基准；本方法在四池评分全部完成后，
        用全池统一基准重拉 total_score 再写回，保证入库基准一致。
        """
        valid = [r for r in results if r.error is None]
        if not valid:
            return 0

        conn = self._get_connection()
        cur = conn.cursor()
        trade_date = self.effective_trade_date
        updated = 0
        try:
            for r in valid:
                cur.execute(
                    """
                    UPDATE stock_score
                       SET total_score = %s
                     WHERE ts_code = %s AND trade_date = %s
                    """,
                    (r.total_score, r.ts_code, trade_date),
                )
                updated += cur.rowcount
            conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"⚠️ refresh_total_scores_to_db 失败: {e}")
            return 0
        finally:
            cur.close()
            self._put_connection(conn)
        return updated

    @staticmethod
    def _create_hindsight_claims(conn, results, threshold=80):
        """为高分股自动创建 hindsight claim"""
        try:
            from skills.SupremeFormless.core.hindsight import HindsightStore
        except ImportError:
            return 0
        store = HindsightStore(conn=conn)
        created = 0
        for r in results:
            ts_code = r.ts_code if hasattr(r, 'ts_code') else None
            total = r.total_score if hasattr(r, 'total_score') else 0
            if not ts_code or (total or 0) < threshold:
                continue
            # 去重：不重复创建 active claim
            try:
                existing = store.query_claims(ts_code=ts_code, status='active')
                if existing:
                    continue
            except Exception:
                pass
            try:
                store.create_claim(
                    claim_type='score_high',
                    ts_code=ts_code,
                    hypothesis=f'三维评分{total:.1f}分调池建议',
                    stage='S7',
                    status='draft',
                    tags=['auto', 'three_dimension'],
                )
                created += 1
            except Exception:
                continue
        if created:
            print(f'  🏷️ 创建 {created} 条 hindsight_claim（评分 >= {threshold}）')
        return created
    
    def get_stocks_from_pool(self, pool_type: str = 'all', 
                             limit: int = None) -> List[str]:
        """
        从股票池获取股票列表
        
        Args:
            pool_type: 池类型 (推荐/备选/持仓/all)
            limit: 限制数量
            
        Returns:
            股票代码列表
        """
        pool_type = normalize_pool_type(pool_type)

        conn = self._get_connection()
        cur = conn.cursor()
        
        try:
            if pool_type == 'all':
                cur.execute("""
                    SELECT DISTINCT ts_code FROM stock_basic 
                    WHERE ts_code IS NOT NULL
                    ORDER BY ts_code
                    LIMIT %s
                """, (limit or 5000,))
            else:
                table = to_table(from_db(to_db(pool_type)))
                if table:
                    cur.execute(f"""
                        SELECT ts_code FROM {table}
                        WHERE active = true
                        ORDER BY created_at DESC
                        LIMIT %s
                    """, (limit or 5000,))
                elif pool_type == POOL_PORTFOLIO:
                    # NOTE: DISTINCT ON 按代码前缀去重，跨市场持仓（如 000001.SZ + 000001.SH）会丢失一条，A股场景可接受
                    # 注意：当前仅 A 股场景，跨市场持仓需改用 ts_code 全量去重
                    cur.execute("""
                        SELECT DISTINCT ON (split_part(ts_code, '.', 1)) ts_code
                        FROM public.portfolio_holding
                        WHERE COALESCE(status, 'active') = 'active'
                          AND COALESCE(shares, 0) > 0
                          AND ts_code IS NOT NULL
                        ORDER BY split_part(ts_code, '.', 1), ts_code, buy_date DESC NULLS LAST, id DESC
                        LIMIT %s
                    """, (limit or 5000,))
                else:
                    cur.execute("""
                        SELECT DISTINCT ts_code FROM stock_basic
                        WHERE ts_code IS NOT NULL
                        ORDER BY ts_code
                        LIMIT %s
                    """, (limit or 5000,))
            
            stocks = [r[0] for r in cur.fetchall()]
            return stocks
            
        finally:
            cur.close()
            self._put_connection(conn)
    
    def export_results(self, results: List[ScoreResult], 
                       output_path: str,
                       format: str = 'json') -> str:
        """
        导出评分结果
        
        Args:
            results: 评分结果列表
            output_path: 输出路径
            format: 输出格式 (json/csv)
            
        Returns:
            输出文件路径
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        if format == 'json':
            data = [r.to_dict() for r in results]
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                
        elif format == 'csv':
            if results:
                df = pd.DataFrame([r.to_dict() for r in results])
                df.to_csv(output_path, index=False, encoding='utf-8-sig')
        
        print(f"✅ 结果已导出: {output_path}")
        return str(output_path)

    def _fetch_score_history(self, ts_codes: List[str], lookback_days: int = DEMOTE_MIN_STREAK_DAYS) -> Dict[str, Dict[str, List[float]]]:
        """读取近期三维/趋势评分历史，用于推荐池调池判定。"""
        unique_codes = [code for code in dict.fromkeys(ts_codes) if code]
        if not unique_codes:
            return {}

        conn = self._get_connection()
        cur = conn.cursor()
        history_map: Dict[str, Dict[str, List[float]]] = {}
        try:
            cur.execute(
                """
                WITH daily_scores AS (
                    SELECT
                        ts_code,
                        trade_date,
                        total_score,
                        trending_score,
                        ROW_NUMBER() OVER (
                            PARTITION BY ts_code, trade_date
                            ORDER BY created_at DESC NULLS LAST
                        ) AS rn
                    FROM stock_score
                    WHERE ts_code = ANY(%s)
                )
                SELECT ts_code, trade_date, total_score, trending_score
                FROM daily_scores
                WHERE rn = 1
                ORDER BY ts_code, trade_date DESC
                """,
                (unique_codes,),
            )
            today = self.effective_trade_date
            for ts_code, _trade_date, total_score, trending_score in cur.fetchall():
                bucket = history_map.setdefault(
                    ts_code,
                    {
                        'previous_total_scores': [],
                        'previous_trending_scores': [],
                        'previous_trending_score': None,
                    },
                )
                if _trade_date == today:
                    continue

                if bucket['previous_trending_score'] is None and trending_score is not None:
                    bucket['previous_trending_score'] = float(trending_score)

                if total_score is not None and len(bucket['previous_total_scores']) < lookback_days:
                    bucket['previous_total_scores'].append(float(total_score))
                if trending_score is not None and len(bucket['previous_trending_scores']) < lookback_days:
                    bucket['previous_trending_scores'].append(float(trending_score))

                if (
                    len(bucket['previous_total_scores']) >= lookback_days
                    and len(bucket['previous_trending_scores']) >= lookback_days
                    and bucket['previous_trending_score'] is not None
                ):
                    continue
            return history_map
        finally:
            cur.close()
            self._put_connection(conn)

    def annotate_recommend_pool_actions(
        self,
        results: List[ScoreResult],
        demote_total_threshold: float = DEMOTE_TOTAL_THRESHOLD,
        demote_trend_threshold: float = DEMOTE_TREND_THRESHOLD,
        watch_pool_delta_threshold: float = WATCH_POOL_TREND_DELTA_THRESHOLD,
    ) -> List[ScoreResult]:
        """为推荐池评分结果补充 keep/watch/watch_pool/demote 状态。"""
        valid_results = [r for r in results if r.error is None]
        if not valid_results:
            return results

        history_map = self._fetch_score_history(
            [r.ts_code for r in valid_results],
            lookback_days=1,
        )

        for result in valid_results:
            history = history_map.get(result.ts_code, {})
            previous_trending_score = history.get('previous_trending_score')
            if previous_trending_score is not None and result.trending_score is not None:
                result.trend_delta = float(result.trending_score) - float(previous_trending_score)
            action, reason = classify_recommend_pool_action(
                total_score=result.total_score,
                trending_score=result.trending_score if result.trending_is_valid else None,
                pnl_score=result.pnl_score,
                demote_total_threshold=demote_total_threshold,
                demote_trend_threshold=demote_trend_threshold,
                previous_trending_score=previous_trending_score,
                watch_pool_delta_threshold=watch_pool_delta_threshold,
            )
            result.pool_action = action
            result.pool_reason = reason
            if isinstance(reason, list):
                result.watch_pool = 'watch_pool' in reason
            else:
                result.watch_pool = reason == 'watch_pool'
            if action == 'demote':
                result.demote_streak_days = 1
            elif action == 'watch':
                result.demote_streak_days = 1
            else:
                result.demote_streak_days = 0

        return results


def _score_single_stock_process(ts_code: str, 
                                db_conn: str,
                                market_sentiment: float,
                                use_realtime: bool = False) -> ScoreResult:
    """
    多进程使用的单股票评分函数
    （必须在模块级别定义，以便pickle序列化）
    """
    try:
        scorer = ParallelStockScoring(db_conn)

        # 【修复问题A】不再使用实例属性存储 fallback 标记，改为从 calculate_total_score 返回值读取

        name = scorer.get_stock_name(ts_code)

        if use_realtime:
            scores = scorer.calculate_total_score(ts_code, market_sentiment, use_realtime=True)
        else:
            scores = scorer.calculate_total_score(ts_code, market_sentiment)

        return ScoreResult(
            ts_code=ts_code,
            name=name,
            tech_score=scores.get('tech_score', 50.0),
            news_score=scores.get('news_score', 50.0),
            news_sentiment_present=bool(scores.get('news_sentiment_present', False)),
            data_score=scores.get('data_score', 50.0),
            fund_score=scores.get('fund_score', 50.0),
            factor_score=scores.get('factor_score', 50.0),
            market_sentiment=market_sentiment,
            news_bonus=scores.get('news_bonus') if isinstance(scores.get('news_bonus'), dict) else None,
            pnl_score=_fetch_latest_pnl_score(db_conn, ts_code),
            total_score=scores.get('total_score', 50.0),
            scored_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            used_tushare_fallback=scores.get('used_tushare_fallback', False),
            used_realtime_quote=bool(scores.get('used_realtime_quote', False)),
            realtime_quote_time=scores.get('realtime_quote_time'),
            realtime_dimensions=scores.get('realtime_dimensions'),
            historical_dimensions=scores.get('historical_dimensions'),
        )
        
    except Exception as e:
        return ScoreResult(
            ts_code=ts_code,
            name=ts_code,
            error=str(e),
            scored_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        )


def _fetch_latest_pnl_score(db_conn: str, ts_code: str) -> float:
    try:
        with psycopg.connect(db_conn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT score
                    FROM stock_pnl_score_daily
                    WHERE ts_code=%s
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (ts_code,)
                )
                row = cur.fetchone()
                if row and row[0] is not None:
                    return float(row[0])
    except Exception:
        pass
    return 50.0


# 向后兼容旧入口名。
StockBatchScorer = BatchStockScoring


class BatchScoringCLI:
    """批量评分命令行接口"""
    
    def __init__(self):
        self.scorer = None
    
    def run(self):
        parser = argparse.ArgumentParser(
            description='大象无形 - 批量评分模块',
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog="""
示例:
  # 评分指定股票
  python batch_scoring.py --stocks 600519.SH,000858.SZ,601318.SH
  
  # 评分推荐池
  python batch_scoring.py --pool 推荐
  
  # 评分所有股票（500只）
  python batch_scoring.py --pool all --limit 500
  
  # 从文件读取股票列表
  python batch_scoring.py --file stocks.txt --output scores.json
  
  # 使用多进程（CPU密集型）
  python batch_scoring.py --pool 备选 --workers 8 --processes
            """
        )
        
        # 股票来源
        source_group = parser.add_mutually_exclusive_group(required=False)
        source_group.add_argument('--stocks', type=str, 
                                  help='股票代码列表，逗号分隔')
        source_group.add_argument('--pool', type=str,
                                  choices=[POOL_RECOMMENDED, POOL_CANDIDATE, POOL_PORTFOLIO, 'all'],
                                  help='从股票池获取')
        source_group.add_argument('--file', type=str,
                                  help='从文件读取股票列表（每行一个代码）')
        
        # 参数
        parser.add_argument('--limit', type=int, default=500,
                           help='限制评分数量（默认500）')
        parser.add_argument('--workers', type=int, default=None,
                           help='并发数（默认CPU核心数*2）')
        parser.add_argument('--processes', action='store_true',
                           help='使用多进程（默认多线程）')
        parser.add_argument('--output', type=str, default=None,
                           help='输出文件路径（json/csv）')
        parser.add_argument('--format', type=str, default='json',
                           choices=['json', 'csv'],
                           help='输出格式')
        parser.add_argument('--save-db', action='store_true',
                           help='保存结果到数据库')
        parser.add_argument('--top', type=int, default=20,
                           help='显示前N名')
        parser.add_argument('--multi-agent', action='store_true',
                           help='使用多智能体评分（增强版）')
        parser.add_argument('--dry-run', action='store_true',
                           help='仅预览评分与推荐池状态，不写数据库')
        parser.add_argument('--pool-status', action='store_true',
                           help='对推荐池结果附加 keep/watch/watch_pool/demote 状态')
        
        args = parser.parse_args()

        if not any([args.stocks, args.pool, args.file]):
            if args.dry_run:
                args.pool = POOL_RECOMMENDED
            else:
                parser.error('必须通过 --stocks / --pool / --file 指定评分来源；仅 --dry-run 时默认预览推荐池。')
        
        # 初始化评分器
        self.scorer = BatchStockScoring(
            max_workers=args.workers,
            use_processes=args.processes
        )
        
        # 获取股票列表
        stocks = self._get_stocks(args)
        if not stocks:
            print("❌ 没有要评分的股票")
            return
        
        print(f"🐘 大象无形 - 批量评分")
        print(f"   股票数量: {len(stocks)}")
        print(f"   评分模式: {'多智能体(增强版)' if args.multi_agent else '标准版'}")
        print(f"   并发模式: {'多进程' if args.processes else '多线程'}")
        print(f"   并发数: {self.scorer.max_workers}")
        print("=" * 50)
        
        # 执行评分
        if args.multi_agent:
            # 多智能体评分（增强版）
            results = self.scorer.score_stocks_multi_agent(stocks)
        elif args.processes:
            results = self.scorer.score_stocks_process(stocks)
        else:
            results = self.scorer.score_stocks(stocks)

        normalized_pool = normalize_pool_type(args.pool) if args.pool else None
        should_annotate_pool = args.pool_status or normalized_pool == POOL_RECOMMENDED
        if should_annotate_pool:
            results = self.scorer.annotate_recommend_pool_actions(results)
        
        # 显示结果
        self._display_results(results, args.top)
        
        # 保存到数据库
        if args.save_db and not args.dry_run:
            self.scorer.save_scores_to_db(results)
        
        # 导出结果
        if args.output:
            self.scorer.export_results(results, args.output, args.format)
        
        print("\n✅ 批量评分任务完成!")
    
    def _get_stocks(self, args) -> List[str]:
        """获取股票列表"""
        if args.stocks:
            return [s.strip() for s in args.stocks.split(',')]
        
        elif args.pool:
            return self.scorer.get_stocks_from_pool(args.pool, args.limit)
        
        elif args.file:
            path = Path(args.file)
            if not path.exists():
                print(f"❌ 文件不存在: {args.file}")
                return []
            with open(path, 'r') as f:
                return [line.strip() for line in f if line.strip()]
        
        return []
    
    def _display_results(self, results: List[ScoreResult], top: int):
        """显示评分结果"""
        valid_results = [r for r in results if r.error is None]
        error_results = [r for r in results if r.error is not None]
        
        print("\n" + "=" * 80)
        print(f"📊 评分结果 (前{min(top, len(valid_results))}名)")
        print("=" * 80)
        has_pool_status = any(r.pool_action for r in valid_results)
        header = f"{'排名':<6}{'名称':<14}{'技术':<8}{'消息':<8}{'资金':<8}{'基本面':<8}{'趋势':<8}{'总分':<8}"
        if has_pool_status:
            header += f"{'状态':<12}{'附注':<12}"
        print(header)
        print("-" * (104 if has_pool_status else 80))
        
        for r in valid_results[:top]:
            name = r.name[:12] if r.name else r.ts_code
            line = (
                f"{r.rank:<6}{name:<14}"
                f"{r.tech_score:<8.1f}{r.news_score:<8.1f}"
                f"{r.fund_score:<8.1f}{r.data_score:<8.1f}"
                f"{(r.trending_score or 50.0):<8.1f}{r.total_score:<8.1f}"
            )
            if has_pool_status:
                note = ''
                if r.watch_pool:
                    note = f"Δtrend={r.trend_delta:.1f}"
                elif r.pool_action == 'watch':
                    note = f"streak={r.demote_streak_days}"
                line += f"{(r.pool_action or 'keep'):<12}{note:<12}"
            print(line)
        
        print("=" * 80)
        print(f"   成功: {len(valid_results)}只 | 失败: {len(error_results)}只")

        if has_pool_status:
            status_counts: Dict[str, int] = {}
            for result in valid_results:
                status = result.pool_action or 'keep'
                status_counts[status] = status_counts.get(status, 0) + 1
            summary = ' | '.join(f"{key}={value}" for key, value in sorted(status_counts.items()))
            print(f"   推荐池状态: {summary}")
        
        if error_results:
            print(f"\n⚠️  失败股票:")
            for r in error_results[:5]:
                print(f"   {r.name or r.ts_code}: {r.error}")


def validate_with_backtest() -> Dict[str, Any]:
    """使用回望模块验证三维总评分与后续 20 日收益的 IC 与分档胜率。"""
    from skills.SupremeFormless.scoring.backtest_feedback import (
        get_score_optimization_suggestions,
        validate_score_ic,
        validate_score_quantile,
    )

    score_table = 'public.stock_score'
    score_col = 'total_score'
    horizon_days = 20
    ic = validate_score_ic(score_table, score_col, days=horizon_days)
    quantile = validate_score_quantile(score_table, score_col, days=horizon_days)
    suggestions = get_score_optimization_suggestions(score_table, score_col, days=horizon_days)
    if ic.get('ic') is not None and abs(float(ic['ic'])) < 0.05:
        suggestions.append('三维总分 IC 偏弱，建议复核 tech/news/fund/data 权重贡献，优先降低噪声因子权重')
    return {
        'score': 'three_dimension',
        'score_table': score_table,
        'score_col': score_col,
        'horizon_days': horizon_days,
        'ic': ic,
        'quantile': quantile,
        'weight_tuning_advice': suggestions,
        'suggestions': suggestions,
    }


def quick_score(stocks: List[str], 
                workers: int = 10,
                save_db: bool = True,
                use_realtime: bool = False) -> List[ScoreResult]:
    """
    快速评分函数（供其他模块调用）
    
    Args:
        stocks: 股票代码列表
        workers: 并发数
        save_db: 是否保存到数据库
        
    Returns:
        ScoreResult列表
    """
    scorer = BatchStockScoring(max_workers=workers, use_realtime=use_realtime)
    results = scorer.score_stocks(stocks)
    
    if save_db:
        scorer.save_scores_to_db(results)
    
    return results


def score_pool(pool_type: str = POOL_CANDIDATE,
               limit: int = None,
               min_score: float = 70.0,
               promote_to: str = POOL_RECOMMENDED) -> Dict:
    """
    评分股票池并自动调仓
    
    Args:
        pool_type: 源股票池
        limit: 评分数量限制
        min_score: 调入推荐池的最低分
        promote_to: 高分股票调入的池
        
    Returns:
        操作结果统计
    """
    scorer = BatchStockScoring()
    
    # 获取股票
    stocks = scorer.get_stocks_from_pool(pool_type, limit)
    print(f"📊 评分 {pool_type} 池: {len(stocks)}只股票")
    
    # 评分
    results = scorer.score_stocks(stocks)
    
    # 保存
    scorer.save_scores_to_db(results)
    
    # 统计高分股票
    high_score_stocks = [r for r in results 
                        if r.error is None and r.total_score >= min_score]
    
    return {
        'total_scored': len(results),
        'high_score_count': len(high_score_stocks),
        'high_score_stocks': [r.ts_code for r in high_score_stocks[:20]],
        'avg_score': sum(r.total_score for r in results if r.error is None) / 
                     len([r for r in results if r.error is None]) if results else 0
    }


if __name__ == '__main__':
    cli = BatchScoringCLI()
    cli.run()
