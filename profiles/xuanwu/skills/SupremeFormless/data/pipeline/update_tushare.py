#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tushare数据更新 - 完整版 v2
使用直接HTTP请求，避免tushare库问题

优化原则:
- 能用日期范围批量获取的，绝不按股票逐个循环
- 必须按股票获取的，用 ThreadPoolExecutor 并发（线程数可配置）
- 所有写入保留幂等性（ON CONFLICT DO UPDATE）

API调用约定:
- 统一使用 params dict 格式（moneyflow等API要求）
- call_tushare(api, k1=v1, k2=v2) -> params={k1:v1, k2:v2}
- fields 参数单独传递

并发档位（基于 10120 积分权限）:
- regular 常规数据: 500次/分钟 -> MAX_WORKERS=8, CALL_INTERVAL=0.125s
- special 特色数据: 300次/分钟 -> MAX_WORKERS=5, CALL_INTERVAL=0.2s
- income / balancesheet / cashflow / forecast / disclosure_date 等财务接口使用 regular
- 待白起确认后接入的新特色数据接口，在调用前切换到 special

目录（按优先级）:
  [行情]  daily daily_basic weekly monthly realtime
  [财务]  fina_indicator income balancesheet cashflow forecast disclosure_date
  [特色]  margin moneyflow top_list block_trade
  [基础]  stock_basic concept concept_detail
  [指数]  index_daily index_weight ths_index
  [股本]  share_float pledge_stat
"""

import os
import sys
from pathlib import Path

ABS_WORKSPACE_ROOT = Path('/Users/loyuruan/.hermes/workspace')
DYNAMIC_WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
WORKSPACE_ROOT = ABS_WORKSPACE_ROOT if ABS_WORKSPACE_ROOT.exists() else DYNAMIC_WORKSPACE_ROOT
for path in (WORKSPACE_ROOT, DYNAMIC_WORKSPACE_ROOT):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import time
import json
import argparse
import logging
import threading
from contextlib import contextmanager
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Optional


def _maybe_print_help_and_exit(argv: list[str]) -> None:
    """Allow --help to work before optional runtime dependencies are imported."""
    if not any(arg in {"-h", "--help"} for arg in argv):
        return
    parser = argparse.ArgumentParser(description='Tushare 数据更新')
    parser.add_argument('--realtime', action='store_true', help='仅运行实时行情更新')
    parser.add_argument('--init', action='store_true', help='仅初始化表结构')
    parser.add_argument('--only', choices=['ths_member'], help='仅运行指定低频任务')
    parser.add_argument('--extensions-only', action='store_true', help='仅运行P0/P1新增数据源扩展更新')
    parser.add_argument('--enable-enhanced', action='store_true', help='启用周级 enhanced 特色数据（cyq_perf/cyq_chips/broker_recommend）')
    parser.add_argument('--full-refresh-basics', action='store_true', help='基础数据执行全量刷新（主要用于周任务）')
    parser.add_argument('--workers', type=int, default=12, help='线程数，默认 regular 档位值 12')
    parser.add_argument(
        '--test-workers',
        type=str,
        help='benchmark 用的线程数组合，逗号分隔，例如 4,8,16,32'
    )
    parser.parse_args(argv)


_maybe_print_help_and_exit(sys.argv[1:])

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(line_buffering=True)

# 禁用代理
os.environ.pop('HTTP_PROXY', None)
os.environ.pop('HTTPS_PROXY', None)
os.environ.pop('http_proxy', None)
os.environ.pop('https_proxy', None)

from psycopg import sql

from skills.SupremeFormless.core.settings import TUSHARE_URL, get_db as core_get_db, get_db_config, get_tushare_token
from skills.SupremeFormless.data.source_registry import ensure_data_source_health_table
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare as call_tushare_mcp_first
from skills.SupremeFormless.data.tushare_mcp_client import call_tushare_mcp

TOKEN: str | None = None
LOGGER = logging.getLogger(__name__)
TUSHARE_HTTP_TIMEOUT_SECONDS = float(os.environ.get('TUSHARE_HTTP_TIMEOUT_SECONDS', '30'))
TUSHARE_HTTP_MAX_RETRIES = max(0, int(os.environ.get('TUSHARE_HTTP_MAX_RETRIES', '3')))
TUSHARE_HTTP_RETRY_BACKOFFS = (1, 2, 4)

DB_CONFIG = get_db_config()

CONCURRENCY_PROFILES = {
    'regular': {'max_workers': 12, 'call_interval': 0.1},
    'special': {'max_workers': 10, 'call_interval': 0.15},
}
DEFAULT_CONCURRENCY_MODE = 'regular'
DEFAULT_MAX_WORKERS = CONCURRENCY_PROFILES[DEFAULT_CONCURRENCY_MODE]['max_workers']
DEFAULT_CALL_INTERVAL = CONCURRENCY_PROFILES[DEFAULT_CONCURRENCY_MODE]['call_interval']
MAX_WORKERS = DEFAULT_MAX_WORKERS
CALL_INTERVAL = DEFAULT_CALL_INTERVAL
API_SEMAPHORE = threading.Semaphore(MAX_WORKERS)
RATE_LIMIT_BACKOFFS = (1, 2, 4, 8)
TUSHARE_HTTP_DIRECT_APIS = {
    'balancesheet',
    'cashflow',
    'daily_basic',
    'express',
    'fina_audit',
    'income',
    'dc_concept_cons',
}


def log(message: str):
    print(message, flush=True)


@contextmanager
def timed_step(label: str):
    started_at = time.time()
    log(f"⏱️  {label} 开始")
    try:
        yield
    except Exception as exc:
        log(f"⏱️  {label} 失败，耗时: {time.time() - started_at:.1f}s，错误: {exc}")
        raise
    else:
        log(f"⏱️  {label} 完成，耗时: {time.time() - started_at:.1f}s")


def summarize_params(params: dict, max_items: int = 4) -> str:
    if not params:
        return '-'

    summary_parts = []
    for index, (key, value) in enumerate(params.items()):
        if index >= max_items:
            summary_parts.append('...')
            break
        text = str(value)
        if len(text) > 48:
            text = text[:45] + '...'
        summary_parts.append(f"{key}={text}")
    return ', '.join(summary_parts)


def is_retryable_error(exc: Exception) -> bool:
    message = str(exc).lower()
    retryable_keywords = [
        '429', 'limit', 'timed out', 'timeout', 'temporarily unavailable',
        'connection reset', 'connection aborted', 'remote end closed',
        'service unavailable', 'bad gateway', 'gateway timeout'
    ]
    return any(keyword in message for keyword in retryable_keywords)


def configure_concurrency(mode: str = 'regular', workers: Optional[int] = None, call_interval: Optional[float] = None):
    """按 regular / special 档位更新全局并发配置。"""
    global MAX_WORKERS, CALL_INTERVAL, API_SEMAPHORE

    profile = CONCURRENCY_PROFILES.get(mode)
    if profile is None:
        raise ValueError(f"不支持的并发档位: {mode}")

    MAX_WORKERS = max(1, int(workers if workers is not None else profile['max_workers']))
    CALL_INTERVAL = max(0.0, float(call_interval if call_interval is not None else profile['call_interval']))
    API_SEMAPHORE = threading.Semaphore(MAX_WORKERS)


def is_rate_limit_error(exc: Exception) -> bool:
    """识别 Tushare 429 / limit 类限流错误。"""
    message = str(exc).lower()
    if '429' in message:
        return True
    return 'limit' in message


# ─────────────────────────────────────────────
#  API 调用
# ─────────────────────────────────────────────

def call_tushare_sdk_fallback(api_name: str, **kwargs) -> list:
    """Tushare SDK/HTTP fallback：保留原直接 HTTP 请求逻辑。"""
    global TOKEN
    if TOKEN is None:
        TOKEN = get_tushare_token()
    request_kwargs = dict(kwargs)
    data = {
        'api_name': api_name,
        'token': TOKEN,
    }
    fields = kwargs.pop('fields', None)
    if kwargs:
        data['params'] = dict(kwargs)
    if fields:
        data['fields'] = fields

    param_summary = summarize_params(request_kwargs)

    req = urllib.request.Request(
        TUSHARE_URL,
        data=json.dumps(data).encode('utf-8'),
        headers={'Content-Type': 'application/json'}
    )

    for attempt in range(TUSHARE_HTTP_MAX_RETRIES + 1):
        try:
            with API_SEMAPHORE:
                try:
                    with urllib.request.urlopen(req, timeout=TUSHARE_HTTP_TIMEOUT_SECONDS) as response:
                        result = json.loads(response.read().decode('utf-8'))
                finally:
                    if CALL_INTERVAL > 0:
                        time.sleep(CALL_INTERVAL)

            if result.get('code') == 0:
                result_fields = result['data']['fields']
                items = result['data']['items']
                if attempt > 0:
                    log(f"   ✅ SDK fallback 重试成功 [{api_name}] 第{attempt + 1}次请求返回 {len(items)} 条")
                return [dict(zip(result_fields, item)) for item in items]

            error_message = str(result.get('msg') or result.get('message') or result.get('code') or '')
            # 检测权限错误（如 -200 等），不静默吞没
            code_val = result.get('code')
            if code_val is not None and str(code_val).startswith('-'):
                LOGGER.warning(f"SDK fallback 权限/参数错误 [{api_name}] code={code_val}: {error_message}")
                return []
            if is_retryable_error(RuntimeError(error_message)):
                raise RuntimeError(error_message)
            return []
        except Exception as e:
            if is_retryable_error(e) and attempt < TUSHARE_HTTP_MAX_RETRIES:
                wait_seconds = TUSHARE_HTTP_RETRY_BACKOFFS[min(attempt, len(TUSHARE_HTTP_RETRY_BACKOFFS) - 1)]
                log(
                    f"   🔁 SDK fallback 重试 [{api_name}] 第{attempt + 1}/{TUSHARE_HTTP_MAX_RETRIES}次, "
                    f"{wait_seconds}s 后继续, params: {param_summary}, error: {e}"
                )
                time.sleep(wait_seconds)
                continue
            log(f"   ❌ SDK fallback 请求失败 [{api_name}] params: {param_summary}, error: {e}")
            return []


def call_tushare(api_name: str, **kwargs) -> list:
    """调用 Tushare：MCP 优先，失败自动降级到原 SDK/HTTP fallback。

    统一使用 params dict 格式，兼容 moneyflow 等要求 params 的 API。
    call_tushare('daily', start_date='20260401', end_date='20260408')
    call_tushare('moneyflow', ts_code='000001.SZ', trade_date='20260403')
    call_tushare('income', ts_code='000001.SZ', period='20250331', fields='ts_code,ann_date')
    """
    if api_name in TUSHARE_HTTP_DIRECT_APIS and (api_name == 'dc_concept_cons' or not kwargs.get('ts_code')):
        log(
            f"   ↪️  跳过 MCP [{api_name}]，使用稳定 HTTP 路径，"
            "直接使用 Tushare HTTP"
        )
        return call_tushare_sdk_fallback(api_name, **kwargs)
    return call_tushare_mcp_first(api_name, fallback=call_tushare_sdk_fallback, **kwargs)


def get_db():
    return core_get_db()


def _sanitize_postgres_text(value):
    """Remove NUL bytes from text values before psycopg sends them to PostgreSQL."""
    if isinstance(value, str):
        return value.replace('\x00', '')
    if isinstance(value, dict):
        return {
            _sanitize_postgres_text(key) if isinstance(key, str) else key: _sanitize_postgres_text(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_postgres_text(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_postgres_text(item) for item in value)
    return value


def column_exists(cur, table: str, column: str) -> bool:
    cur.execute(
        """
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = %s
          AND column_name = %s
        LIMIT 1
        """,
        (table, column),
    )
    return cur.fetchone() is not None


def ensure_column(cur, table: str, column: str, definition: str) -> bool:
    if column_exists(cur, table, column):
        return False

    cur.execute(
        sql.SQL("ALTER TABLE {table} ADD COLUMN {column} {definition}").format(
            table=sql.Identifier(table),
            column=sql.Identifier(column),
            definition=sql.SQL(definition),
        )
    )
    return True


def get_primary_key_columns(cur, table: str) -> list[str]:
    cur.execute(
        """
        SELECT a.attname
        FROM pg_index i
        JOIN pg_class t ON t.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(i.indkey)
        WHERE n.nspname = current_schema()
          AND t.relname = %s
          AND i.indisprimary
        ORDER BY array_position(i.indkey, a.attnum)
        """,
        (table,),
    )
    return [row[0] for row in cur.fetchall()]


def ensure_primary_key(cur, table: str, columns: list[str]) -> bool:
    current = get_primary_key_columns(cur, table)
    if current == columns:
        return False

    constraint_name = f'{table}_pkey'
    cur.execute(
        sql.SQL("ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}").format(
            table=sql.Identifier(table),
            constraint=sql.Identifier(constraint_name),
        )
    )
    cur.execute(
        sql.SQL("ALTER TABLE {table} ADD CONSTRAINT {constraint} PRIMARY KEY ({columns})").format(
            table=sql.Identifier(table),
            constraint=sql.Identifier(constraint_name),
            columns=sql.SQL(', ').join(sql.Identifier(column) for column in columns),
        )
    )
    return True


def ensure_top_list_schema(cur):
    """兼容旧库缺少 reason 列，避免龙虎榜阶段直接失败。"""
    if ensure_column(cur, 'top_list', 'reason', 'VARCHAR(200)'):
        log("   🧱 top_list.reason 缺失，已补齐")


def ensure_stock_limit_list_schema(cur):
    """兼容旧库 stock_limit_list 列缺失与主键不匹配问题。"""
    column_defs = [
        ('industry', 'VARCHAR(100)'),
        ('float_mv', 'NUMERIC'),
        ('total_mv', 'NUMERIC'),
        ('turnover_ratio', 'NUMERIC'),
        ('fd_amount', 'NUMERIC'),
        ('limit_type', 'VARCHAR(10)'),
        ('first_time', 'VARCHAR(10)'),
        ('last_time', 'VARCHAR(10)'),
        ('open_times', 'INTEGER'),
        ('up_stat', 'VARCHAR(20)'),
        ('limit_times', 'INTEGER'),
        ('pct_change', 'NUMERIC'),
        ('amp', 'NUMERIC'),
        ('freq', 'NUMERIC'),
        ('market_type', 'VARCHAR(20)'),
        ('reason', 'TEXT'),
    ]
    for column, definition in column_defs:
        if ensure_column(cur, 'stock_limit_list', column, definition):
            log(f"   🧱 stock_limit_list.{column} 缺失，已补齐")

    if ensure_primary_key(cur, 'stock_limit_list', ['trade_date', 'ts_code', 'limit_type']):
        log("   🧱 stock_limit_list 主键已修正为 (trade_date, ts_code, limit_type)")


def get_last_date(table: str, date_col: str, upper_bound: Optional[str] = None) -> str:
    """获取上次更新日期"""
    conn = get_db()
    cur = conn.cursor()
    try:
        if upper_bound:
            cur.execute(
                sql.SQL("SELECT MAX({date_col}) FROM {table} WHERE REPLACE({date_col}::text, '-', '') <= %s")
                .format(
                    date_col=sql.Identifier(date_col),
                    table=sql.Identifier(table),
                ),
                (upper_bound,),
            )
        else:
            cur.execute(
                sql.SQL("SELECT MAX({date_col}) FROM {table}")
                .format(
                    date_col=sql.Identifier(date_col),
                    table=sql.Identifier(table),
                )
            )
        result = cur.fetchone()[0]
        if result:
            conn.close()
            cur.close()
            return str(result).replace('-', '')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
    cur.close()
    conn.close()
    return '20200101'  # 默认从2020年开始


def get_last_period(table: str, period_col: str) -> str:
    """获取财务表的最新period"""
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(f"SELECT MAX({period_col}) FROM {table}")
        result = cur.fetchone()[0]
        if result:
            conn.close()
            cur.close()
            return str(result)
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
    cur.close()
    conn.close()
    return '20191231'


def normalize_date(value) -> Optional[str]:
    """把数据库/API 返回的日期统一转成 YYYYMMDD。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == 'none':
        return None
    text = text.split(' ')[0].replace('-', '')
    if len(text) == 8 and text.isdigit():
        return text
    return None


def get_table_snapshot(table: str, date_col: str) -> tuple[int, Optional[str]]:
    """获取表当前记录数和最新日期。"""
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(f"SELECT COUNT(*), MAX({date_col}) FROM {table}")
        count, max_date = cur.fetchone()
        return int(count or 0), normalize_date(max_date)
    except Exception:
        return 0, None
    finally:
        cur.close()
        conn.close()


def calc_increment_start(last_date: Optional[str], default: str = '20200101') -> str:
    """基于最新日期计算下一个增量起点。"""
    base = normalize_date(last_date)
    if not base:
        return default
    try:
        return (datetime.strptime(base, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception:
        return base


def get_update_end_date() -> str:
    """获取本次行情增量终点：交易日用今天，非交易日用最近工作日。"""
    today = datetime.now().strftime('%Y%m%d')
    if is_trade_day():
        return today
    return get_recent_trading_days(1)[0]


def calc_table_increment_window(table: str, date_col: str) -> tuple[str, str, Optional[str]]:
    """计算表级增量窗口，忽略本次终点之后的未来脏日期。"""
    end = get_update_end_date()
    latest_any = normalize_date(get_last_date(table, date_col))
    latest_valid = normalize_date(get_last_date(table, date_col, upper_bound=end))
    if latest_any and latest_any > end:
        print(
            f"   ⚠️  {table}.{date_col} 存在未来 max={latest_any}，"
            f"本次按 <= {end} 的 max={latest_valid or 'None'} 计算增量"
        )
    return calc_increment_start(latest_valid), end, latest_valid


def iter_dates(start: str, end: str):
    """按天遍历日期范围。"""
    current = datetime.strptime(start, '%Y%m%d')
    end_dt = datetime.strptime(end, '%Y%m%d')
    while current <= end_dt:
        yield current.strftime('%Y%m%d')
        current += timedelta(days=1)


def iter_tushare_pages(api_name: str, page_size: int = 2000, **kwargs):
    """分页拉取 Tushare 数据，避免单次 6000 条截断。"""
    offset = 0
    page_no = 1
    while True:
        log(f"   📄 分页请求 [{api_name}] page={page_no}, offset={offset}, size={page_size}")
        items = call_tushare(api_name, offset=offset, limit=page_size, **kwargs)
        if not items:
            if page_no == 1:
                log(f"   📄 分页响应 [{api_name}] 无数据")
            break
        log(f"   📄 分页响应 [{api_name}] page={page_no}, rows={len(items)}")
        yield items
        if len(items) < page_size:
            break
        offset += page_size
        page_no += 1


def filter_rows_by_date(items: list, date_key: str, start: str, end: str) -> list:
    """按日期字段过滤 API 结果。"""
    result = []
    for item in items:
        date_value = normalize_date(item.get(date_key))
        if date_value and start <= date_value <= end:
            result.append(item)
    return result


# ─────────────────────────────────────────────
#  工具函数
# ─────────────────────────────────────────────

def get_stock_list() -> list:
    """获取股票列表（去重）"""
    stocks = []
    seen = set()
    for ex in ['SSE', 'SZSE', 'BSE']:
        items = call_tushare('stock_basic', exchange=ex, list_status='L', fields='ts_code')
        for item in items:
            ts = item['ts_code']
            if ts not in seen:
                seen.add(ts)
                stocks.append(ts)
    return stocks


def get_index_list() -> list:
    """获取常用指数代码"""
    # 主要指数
    indices = [
        '000001.SH', '399001.SZ', '399005.SZ', '399006.SZ',  # 上证/深证/中小/创业板
        '000016.SH', '000300.SH', '000905.SH',  # 50/300/500
        '000852.SH',  # 1000
        '000688.SH',  # 科创50
        '000001.SH',  # 上证指数
    ]
    return list(dict.fromkeys(indices))  # 去重保序


def get_recent_trading_days(n: int = 3) -> list:
    """获取近n个交易日（含今天，跳过周末）。"""
    days = []
    d = datetime.now()
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.strftime('%Y%m%d'))
        d -= timedelta(days=1)
    return days


def is_friday(date_str: str) -> bool:
    """判断 YYYYMMDD 是否为周五。"""
    return datetime.strptime(date_str, '%Y%m%d').weekday() == 4


_trade_day_cache: Optional[bool] = None


def is_trade_day() -> bool:
    """判断今天是否为 A 股交易日。

    优先使用 Tushare trade_cal 接口精确判断；
    若接口失败则退化为简单工作日判断（weekday < 5）。
    结果在脚本生命周期内缓存。
    """
    global _trade_day_cache
    if _trade_day_cache is not None:
        return _trade_day_cache

    today_str = datetime.now().strftime('%Y%m%d')

    # ── 方案1: Tushare trade_cal（精确）──────────────────────────────
    try:
        items = call_tushare('trade_cal', exchange='SSE', start_date=today_str, end_date=today_str)
        if items:
            _trade_day_cache = bool(items[0].get('is_open') == 1)
            return _trade_day_cache
    except Exception:
        pass

    # ── 方案2: 简单工作日判断（兜底）──────────────────────────────────
    _trade_day_cache = datetime.now().weekday() < 5
    return _trade_day_cache


def is_non_trade_day() -> bool:
    """今天是否非交易日。"""
    return not is_trade_day()


def quarters_since(start: str, end: str) -> list:
    """生成 start 到 end 之间的所有季度 period 列表"""
    periods = []
    y, m = int(start[:4]), int(start[4:6])
    ey = int(end[:4])
    em = int(end[4:6])
    while y < ey or (y == ey and m <= em):
        period = f"{y}{m:02d}31" if m in [3, 6, 9, 12] else f"{y}{m:02d}30"
        # 季报截止日：0331, 0630, 0930, 1231
        month_map = {3: '0331', 6: '0630', 9: '0930', 12: '1231'}
        period = f"{y}{month_map.get(m, '1231')}"
        periods.append(period)
        m += 3
        if m > 12:
            y += 1
            m = m - 12
    return periods


def batches(lst: list, n: int):
    """把列表分成每批n个"""
    for i in range(0, len(lst), n):
        yield lst[i:i+n]


def run_worker_benchmark(worker_values: list[int], sample_size: int = 60) -> list:
    """测试不同并发级别下的 call_tushare 执行耗时。"""
    stocks = get_stock_list()[:sample_size]
    if not stocks:
        return []

    trade_date = get_recent_trading_days(1)[0]
    results = []
    original_workers = MAX_WORKERS
    original_call_interval = CALL_INTERVAL

    try:
        for workers in worker_values:
            try:
                configure_concurrency(mode='regular', workers=workers)
                started_at = time.time()
                total_rows = 0

                with ThreadPoolExecutor(max_workers=workers) as executor:
                    futures = [
                        executor.submit(
                            call_tushare,
                            'daily',
                            ts_code=ts_code,
                            start_date=trade_date,
                            end_date=trade_date,
                        )
                        for ts_code in stocks
                    ]
                    for future in as_completed(futures):
                        total_rows += len(future.result())

                elapsed = time.time() - started_at
                results.append({
                    'workers': workers,
                    'call_interval': CALL_INTERVAL,
                    'elapsed': elapsed,
                    'rows': total_rows,
                })
            finally:
                configure_concurrency(mode='regular', workers=original_workers, call_interval=original_call_interval)
    finally:
        configure_concurrency(mode='regular', workers=original_workers, call_interval=original_call_interval)
    return results


def print_benchmark_results(results: list):
    """打印 benchmark 结果和推荐配置。"""
    if not results:
        print("并发 benchmark: 无可用结果")
        return

    print("=" * 60)
    print("并发 benchmark 结果")
    print("=" * 60)
    for item in results:
        print(
            f"  workers={item['workers']:>2} "
            f"call_interval={item['call_interval']:.2f}s "
            f"elapsed={item['elapsed']:.2f}s "
            f"rows={item['rows']}"
        )

    best = min(results, key=lambda item: item['elapsed'])
    print(
        f"推荐组合: MAX_WORKERS={best['workers']}, "
        f"CALL_INTERVAL={best['call_interval']:.2f}"
    )
    print("=" * 60)


# ─────────────────────────────────────────────
#  表初始化（新增/补全）
# ─────────────────────────────────────────────

def init_tables():
    """初始化/补全所有表结构"""
    conn = get_db()
    cur = conn.cursor()
    ensure_data_source_health_table(conn)
    
    # 每日指标
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_daily_basic (
            ts_code VARCHAR(20), trade_date VARCHAR(10),
            turnOver_rate NUMERIC, turnOver_rate_f NUMERIC,
            volume_ratio NUMERIC, pe NUMERIC, pe_ttm NUMERIC,
            pb NUMERIC, ps NUMERIC, ps_ttm NUMERIC,
            dv_ratio NUMERIC, dv_ttm NUMERIC, total_share NUMERIC,
            float_share NUMERIC, free_share NUMERIC, total_mv NUMERIC, circ_mv NUMERIC,
            PRIMARY KEY (ts_code, trade_date)
        )
    """)
    
    # 复权因子
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_adj_factor (
            ts_code VARCHAR(20), trade_date VARCHAR(10), adj_factor NUMERIC,
            PRIMARY KEY (ts_code, trade_date)
        )
    """)
    
    # 主营业务
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_fina_mainbz (
            ts_code VARCHAR(20), end_date VARCHAR(10), type VARCHAR(10),
            source VARCHAR(50), sale NUMERIC, profit NUMERIC,
            PRIMARY KEY (ts_code, end_date, type, source)
        )
    """)
    
    # 财务指标
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_fina_indicator (
            ts_code VARCHAR(20), end_date VARCHAR(10), roe NUMERIC,
            netprofit_margin NUMERIC, grossprofit_margin NUMERIC,
            revenue NUMERIC, profit NUMERIC, PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：利润表 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS income (
            ts_code VARCHAR(20), ann_date VARCHAR(10), f_ann_date VARCHAR(10),
            end_date VARCHAR(10), report_type INTEGER, comp_type INTEGER, end_type VARCHAR(4),
            basic_eps NUMERIC, diluted_eps NUMERIC,
            total_revenue NUMERIC, revenue NUMERIC, int_income NUMERIC, prem_earned NUMERIC,
            oper_profit NUMERIC, n_income NUMERIC, n_income_attr_p NUMERIC,
            total_profit NUMERIC, income_tax NUMERIC, ebit NUMERIC, ebitda NUMERIC,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：资产负债表 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS balancesheet (
            ts_code VARCHAR(20), ann_date VARCHAR(10), f_ann_date VARCHAR(10),
            end_date VARCHAR(10), report_type INTEGER, comp_type INTEGER, end_type VARCHAR(4),
            total_assets NUMERIC, total_liab NUMERIC, total_hldr_eqy_excl_min_int NUMERIC,
            total_assets_eq NUMERIC, accounts_receivable NUMERIC, inventories NUMERIC,
            total_cur_assets NUMERIC, total_cur_liab NUMERIC,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：现金流量表 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS cashflow (
            ts_code VARCHAR(20), ann_date VARCHAR(10), f_ann_date VARCHAR(10),
            end_date VARCHAR(10), report_type INTEGER, comp_type INTEGER, end_type VARCHAR(4),
            net_profit NUMERIC, assets_impair_loss NUMERIC, deprec_assets NUMERIC,
            amort_intang_assets NUMERIC, invest_loss NUMERIC,
            net_work_cap_decr NUMERIC, other_noncash_inv NUMERIC,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：业绩预告 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS forecast (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10), type VARCHAR(10),
            p_change_min NUMERIC, p_change_max NUMERIC,
            net_profit_min NUMERIC, net_profit_max NUMERIC, last_parent_net NUMERIC,
            summary TEXT, change_reason VARCHAR(100), PRIMARY KEY (ts_code, ann_date)
        )
    """)
    
    # ── 新增：财报披露日期 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS disclosure_date (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            pre_date VARCHAR(10), actual_date VARCHAR(10),
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：流通股本（股东增减持） ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS share_float (
            ts_code VARCHAR(20), ann_date VARCHAR(10), float_date VARCHAR(10),
            float_share NUMERIC, float_ratio NUMERIC, holder_name VARCHAR(200), share_type VARCHAR(50),
            PRIMARY KEY (ts_code, ann_date, float_date)
        )
    """)
    
    # ── 新增：股权质押统计 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pledge_stat (
            ts_code VARCHAR(20), end_date VARCHAR(10),
            pledge_count INTEGER, unrest_pledge NUMERIC, rest_pledge NUMERIC,
            total_share NUMERIC, pledge_ratio NUMERIC,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：龙虎榜明细 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS top_list (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100),
            close NUMERIC, pct_chg NUMERIC, turnover_rate NUMERIC, amount NUMERIC,
            buy VARCHAR(100), sell VARCHAR(100), net_buy NUMERIC,
            reason VARCHAR(200), PRIMARY KEY (trade_date, ts_code)
        )
    """)
    
    # ── 新增：大宗交易 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS block_trade (
            ts_code VARCHAR(20), trade_date VARCHAR(10), price NUMERIC,
            vol NUMERIC, amount NUMERIC, buyer VARCHAR(200), seller VARCHAR(200),
            PRIMARY KEY (ts_code, trade_date)
        )
    """)
    
    # ── 新增：概念板块成分股 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS concept_detail (
            id VARCHAR(20), concept_name VARCHAR(100), ts_code VARCHAR(20), name VARCHAR(100),
            PRIMARY KEY (id, ts_code)
        )
    """)
    
    # ── 新增：指数日线 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_index_daily (
            ts_code VARCHAR(20), trade_date VARCHAR(10),
            open NUMERIC, high NUMERIC, low NUMERIC, close NUMERIC,
            pre_close NUMERIC, change NUMERIC, pct_chg NUMERIC, vol NUMERIC, amount NUMERIC,
            PRIMARY KEY (ts_code, trade_date)
        )
    """)
    
    # ── 新增：指数成分股权重 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS index_weight (
            index_code VARCHAR(20), con_code VARCHAR(20), trade_date VARCHAR(10), weight NUMERIC,
            PRIMARY KEY (index_code, con_code, trade_date)
        )
    """)
    
    # ── 新增：同花顺指数 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ths_index (
            ts_code VARCHAR(20), name VARCHAR(100), count INTEGER,
            exchange VARCHAR(10), list_date VARCHAR(10), type VARCHAR(10),
            PRIMARY KEY (ts_code)
        )
    """)

    # ── 新增：东财热股 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_dc_hot (
            id SERIAL PRIMARY KEY,
            trade_date VARCHAR(10), data_type VARCHAR(50), ts_code VARCHAR(20), ts_name VARCHAR(100),
            rank INTEGER, pct_change NUMERIC, current_price NUMERIC,
            hot NUMERIC, concept VARCHAR(200), rank_time VARCHAR(50)
        )
    """)

    # ── 新增：同花顺热股 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_ths_hot (
            id SERIAL PRIMARY KEY,
            trade_date VARCHAR(10), data_type VARCHAR(50), ts_code VARCHAR(20), ts_name VARCHAR(100),
            rank INTEGER, pct_change NUMERIC, current_price NUMERIC,
            hot NUMERIC, concept VARCHAR(200), rank_time VARCHAR(50), rank_reason TEXT
        )
    """)

    # ── 新增：回购数据 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_repurchase (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            proc VARCHAR(50), exp_date VARCHAR(10), vol NUMERIC,
            amount NUMERIC, high_limit NUMERIC, low_limit NUMERIC,
            PRIMARY KEY (ts_code, ann_date)
        )
    """)

    # ── 新增：涨跌停 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_limit_list (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100),
            industry VARCHAR(100), close NUMERIC, pct_chg NUMERIC, amount NUMERIC,
            float_mv NUMERIC, total_mv NUMERIC, turnover_ratio NUMERIC,
            fd_amount NUMERIC, limit_type VARCHAR(10), first_time VARCHAR(10),
            last_time VARCHAR(10), open_times INTEGER, up_stat VARCHAR(20),
            limit_times INTEGER, pct_change NUMERIC, amp NUMERIC, freq NUMERIC,
            market_type VARCHAR(20), reason TEXT,
            PRIMARY KEY (trade_date, ts_code, limit_type)
        )
    """)

    # 兼容旧表结构，避免每次启动都执行昂贵的 ALTER TABLE
    if ensure_column(cur, 'stock_basic', 'delist_date', 'VARCHAR(10)'):
        log("   🧱 stock_basic.delist_date 缺失，已补齐")
    ensure_top_list_schema(cur)
    ensure_stock_limit_list_schema(cur)

    # ── 新增：业绩快报 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS express (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            revenue NUMERIC, operate_profit NUMERIC, total_profit NUMERIC, n_income NUMERIC,
            total_assets NUMERIC, total_hldr_eqy_exc_min_int NUMERIC,
            diluted_eps NUMERIC, diluted_roe NUMERIC, yoy_net_profit NUMERIC,
            bps NUMERIC, yoy_sales NUMERIC, yoy_op NUMERIC, yoy_tp NUMERIC,
            yoy_dedu_np NUMERIC, yoy_eps NUMERIC, yoy_roe NUMERIC,
            growth_assets NUMERIC, yoy_equity NUMERIC, growth_bps NUMERIC,
            or_last_year NUMERIC, op_last_year NUMERIC, tp_last_year NUMERIC,
            np_last_year NUMERIC, eps_last_year NUMERIC, open_net_assets NUMERIC,
            open_bps NUMERIC, perf_summary TEXT, is_audit VARCHAR(10), remark TEXT,
            PRIMARY KEY (ts_code, ann_date, end_date)
        )
    """)
    
    # ── 新增：财务审计意见 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS fina_audit (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            audit_result VARCHAR(100), audit_fees NUMERIC, audit_agency VARCHAR(200), audit_sign TEXT,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    
    # ── 新增：上市公司基本信息 ──
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS stock_company (
            ts_code VARCHAR(20), exchange VARCHAR(10), chairman VARCHAR(100), manager VARCHAR(100),
            secretary VARCHAR(100), reg_capital NUMERIC, setup_date VARCHAR(10), province VARCHAR(50),
            city VARCHAR(50), introduction TEXT, website VARCHAR(200), email VARCHAR(100),
            office VARCHAR(200), employees NUMERIC, main_business TEXT, business_scope TEXT,
            PRIMARY KEY (ts_code)
        )
    """)
    
    # ── 新增：新股列表 ──
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS new_share (
            ts_code VARCHAR(20), sub_code VARCHAR(20), name VARCHAR(100), ipo_date VARCHAR(10),
            issue_date VARCHAR(10), amount NUMERIC, market_amount NUMERIC, price NUMERIC,
            pe NUMERIC, limit_amount NUMERIC, funds NUMERIC, ballot NUMERIC,
            PRIMARY KEY (ts_code, ipo_date)
        )
    """)
    
    # ── 新增：券商盈利预测 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS report_rc (
            ts_code VARCHAR(20), name VARCHAR(100), report_date VARCHAR(10), report_title TEXT,
            report_type VARCHAR(50), classify VARCHAR(50), org_name VARCHAR(200), author_name VARCHAR(100),
            quarter VARCHAR(20), op_rt NUMERIC, op_pr NUMERIC, tp NUMERIC, np NUMERIC,
            eps NUMERIC, pe NUMERIC, rd NUMERIC, roe NUMERIC, ev_ebitda NUMERIC,
            rating VARCHAR(50), max_price NUMERIC, min_price NUMERIC,
            PRIMARY KEY (ts_code, report_date, org_name, report_title)
        )
    """)
    
    # ── 新增：券商研究报告 ──
    cur.execute("""
        CREATE TABLE IF NOT EXISTS research_report (
            trade_date VARCHAR(10), title TEXT, report_type VARCHAR(50), author VARCHAR(100),
            name VARCHAR(100), ts_code VARCHAR(20), inst_csname VARCHAR(200), ind_name VARCHAR(100),
            url TEXT, abstr TEXT,
            PRIMARY KEY (trade_date, title, inst_csname)
        )
    """)
    
    conn.commit()
    cur.close()
    conn.close()
    print("✅ 表初始化完成")


# ─────────────────────────────────────────────
#  更新函数
# ─────────────────────────────────────────────

def update_daily():
    """更新日线 - 批量获取所有股票指定日期范围数据"""
    print("📈 日线...")
    conn = get_db()
    cur = conn.cursor()

    start, end, last_date = calc_table_increment_window('stock_daily', 'trade_date')
    if start > end:
        print(f"   已同步至 {last_date or 'None'}，end={end}，无新数据")
        cur.close()
        conn.close()
        return
    print(f"   增量: {start} ~ {end}")

    items = call_tushare('daily', start_date=start, end_date=end)
    if items:
        rows = [(r.get('ts_code'), r.get('trade_date'), r.get('open'),
                 r.get('high'), r.get('low'), r.get('close'),
                 r.get('vol'), r.get('amount')) for r in items]
        cur.executemany("""
            INSERT INTO stock_daily (ts_code,trade_date,open,high,low,close,vol,amount)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,trade_date) DO UPDATE SET close=EXCLUDED.close
        """, rows)
        print(f"   写入: {len(items)}条")
    else:
        print(f"   无新数据")
    
    conn.commit()
    cur.close()
    conn.close()


def update_adj_factor():
    """更新复权因子 - 增量获取所有股票"""
    print("🔄 复权因子...")
    conn = get_db()
    cur = conn.cursor()

    start, end, last_date = calc_table_increment_window('stock_adj_factor', 'trade_date')
    if start > end:
        print(f"   已同步至 {last_date or 'None'}，end={end}，无新数据")
        cur.close()
        conn.close()
        return
    print(f"   增量: {start} ~ {end}")

    items = call_tushare('adj_factor', start_date=start, end_date=end)
    if items:
        rows = [(r.get('ts_code'), r.get('trade_date'), r.get('adj_factor')) for r in items]
        cur.executemany("""
            INSERT INTO stock_adj_factor (ts_code, trade_date, adj_factor)
            VALUES (%s, %s, %s)
            ON CONFLICT (ts_code, trade_date) DO UPDATE SET adj_factor = EXCLUDED.adj_factor
        """, rows)
        print(f"   写入: {len(items)}条")
    else:
        print(f"   无新数据")

    conn.commit()
    cur.close()
    conn.close()


def update_daily_basic():
    """更新每日指标 - 批量按日期范围获取（已优化）"""
    print("📊 每日指标...")
    conn = get_db()
    cur = conn.cursor()

    start, end, last_date = calc_table_increment_window('stock_daily_basic', 'trade_date')
    if start > end:
        print(f"   已同步至 {last_date or 'None'}，end={end}，无新数据")
        cur.close()
        conn.close()
        return
    print(f"   增量: {start} ~ {end}")

    items = call_tushare('daily_basic', start_date=start, end_date=end)
    if items:
        rows = [(r.get('ts_code'), r.get('trade_date'),
                 r.get('turnOver_rate'), r.get('turnOver_rate_f'),
                 r.get('volume_ratio'), r.get('pe'), r.get('pe_ttm'),
                 r.get('pb'), r.get('ps'), r.get('ps_ttm'),
                 r.get('dv_ratio'), r.get('dv_ttm'),
                 r.get('total_share'), r.get('float_share'),
                 r.get('free_share'), r.get('total_mv'), r.get('circ_mv'))
                for r in items]
        cur.executemany("""
            INSERT INTO stock_daily_basic (ts_code,trade_date,turnOver_rate,turnOver_rate_f,
                volume_ratio,pe,pe_ttm,pb,ps,ps_ttm,dv_ratio,dv_ttm,
                total_share,float_share,free_share,total_mv,circ_mv)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,trade_date) DO UPDATE SET pe=EXCLUDED.pe
        """, rows)
        print(f"   写入: {len(items)}条")
    else:
        print(f"   无新数据")
    
    conn.commit()
    cur.close()
    conn.close()


def update_weekly():
    """更新周线 - 按最近周五批量获取全市场数据"""
    print("📊 周线...")
    conn = get_db()
    cur = conn.cursor()
    n = 0

    last_date = get_last_date('stock_weekly', 'trade_date')
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    if start > today:
        print(f"   增量: {start} ~ {today}，共 0 个周线交易日")
        cur.close()
        conn.close()
        return

    friday_dates = [
        day for day in iter_dates(start, today)
        if datetime.strptime(day, '%Y%m%d').weekday() < 5 and is_friday(day)
    ]
    print(f"   增量: {start} ~ {today}，周五数: {len(friday_dates)}")
    for trade_date in sorted(friday_dates):
        print(f"   获取周五: {trade_date}")
        for items in iter_tushare_pages('weekly', trade_date=trade_date):
            rows = [(r.get('ts_code'), r.get('trade_date'), r.get('open'),
                     r.get('high'), r.get('low'), r.get('close'), r.get('vol'))
                    for r in items]
            cur.executemany("""
                INSERT INTO stock_weekly (ts_code,trade_date,open,high,low,close,vol)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,trade_date) DO UPDATE SET close=EXCLUDED.close
            """, rows)
            n += len(rows)
    print(f"   完成: {n}条")
    conn.commit()
    cur.close()
    conn.close()


def update_fina_indicator():
    """更新财务指标"""
    print("📋 财务指标...")
    stocks = get_stock_list()
    conn = get_db()
    cur = conn.cursor()
    
    for i, ts in enumerate(stocks):
        if i % 200 == 0:
            print(f"   进度: {i}/{len(stocks)}")
        items = call_tushare('fina_indicator', ts_code=ts, start_date='20200101')
        for r in items:
            cur.execute("""
                INSERT INTO stock_fina_indicator (ts_code,end_date,roe,netprofit_margin,grossprofit_margin)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,end_date) DO UPDATE SET roe=EXCLUDED.roe
            """, (r.get('ts_code'), r.get('end_date'), r.get('roe'),
                  r.get('netprofit_margin'), r.get('grossprofit_margin')))
    print(f"   完成: {len(stocks)}只")
    conn.commit()
    cur.close()
    conn.close()


def update_stock_basic():
    """更新股票基本信息 - 增量同步新增/恢复上市标的"""
    print("🏢 股票基本信息...")
    conn = get_db()
    cur = conn.cursor()
    existing_count, last_date = get_table_snapshot('stock_basic', 'list_date')
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    n = 0

    print(f"   现有: {existing_count}条, max list_date={last_date or 'None'}")
    if start > today:
        print(f"   增量: {start} ~ {today}，共 0 条")
        cur.close()
        conn.close()
        return

    for ex in ['SSE', 'SZSE', 'BSE']:
        ex_total = 0
        for status in ['L', 'P', 'D']:
            items = call_tushare(
                'stock_basic',
                exchange=ex,
                list_status=status,
                fields='ts_code,symbol,name,area,industry,list_date,delist_date'
            )
            inc_items = []
            for r in items:
                list_date = normalize_date(r.get('list_date'))
                delist_date = normalize_date(r.get('delist_date'))
                if (list_date and start <= list_date <= today) or (delist_date and start <= delist_date <= today):
                    inc_items.append(r)

            for r in inc_items:
                cur.execute("""
                    INSERT INTO stock_basic (ts_code,symbol,name,area,industry,list_date,delist_date)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (ts_code) DO UPDATE SET
                        symbol=EXCLUDED.symbol,
                        name=EXCLUDED.name,
                        area=EXCLUDED.area,
                        industry=EXCLUDED.industry,
                        list_date=EXCLUDED.list_date,
                        delist_date=COALESCE(EXCLUDED.delist_date, stock_basic.delist_date)
                """, (r.get('ts_code'), r.get('symbol'), r.get('name'),
                      r.get('area'), r.get('industry'), r.get('list_date'), r.get('delist_date')))
                n += 1
            ex_total += len(inc_items)
        print(f"   {ex}: {ex_total}条")

    print(f"   增量: {start} ~ {today}，共 {n} 条")
    conn.commit()
    cur.close()
    conn.close()


def update_concept():
    """更新概念板块列表 - 优先按 create_date 增量，缺失时退化为差异比对"""
    print("💡 概念板块...")
    conn = get_db()
    cur = conn.cursor()
    existing_count, last_date = get_table_snapshot('concept', 'create_date')
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   现有: {existing_count}条, max create_date={last_date or 'None'}")

    cur.execute("SELECT code, name, src, create_date FROM concept")
    existing_rows = {
        row[0]: (row[1], row[2], normalize_date(row[3]))
        for row in cur.fetchall()
    }

    items = call_tushare('concept', fields='code,name,src,create_date')
    has_create_date = any(normalize_date(r.get('create_date')) for r in items)
    if has_create_date:
        inc_items = filter_rows_by_date(items, 'create_date', start, today)
    else:
        inc_items = []
        for r in items:
            code = r.get('code')
            current = (r.get('name'), r.get('src'), normalize_date(r.get('create_date')))
            if existing_rows.get(code) != current:
                inc_items.append(r)
        if not last_date:
            print("   ⚠️ concept 接口未返回 create_date，首次同步退化为全量差异写入")
        else:
            print("   ⚠️ concept 接口未返回 create_date，退化为 code/name/src 差异增量")

    changed_codes = []
    for r in inc_items:
        cur.execute("""
            INSERT INTO concept (code,name,src,create_date)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (code) DO UPDATE SET
                name=EXCLUDED.name,
                src=EXCLUDED.src,
                create_date=COALESCE(EXCLUDED.create_date, concept.create_date)
        """, (r.get('code'), r.get('name'), r.get('src'), r.get('create_date')))
        changed_codes.append(r.get('code'))
    print(f"   增量: {start} ~ {today}，共 {len(inc_items)} 条")
    conn.commit()
    cur.close()
    conn.close()
    return changed_codes


def update_concept_detail(concept_ids: Optional[list[str]] = None, full_refresh: bool = False):
    """更新概念板块成分股。

    - full_refresh=True: 全量扫描全部概念并同步新增/移除成员
    - concept_ids 传入时: 仅刷新指定概念，适合 daily 增量运行
    """
    print("🔗 概念成分股...")
    
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT id) FROM concept_detail")
    existing_count, existing_concepts = cur.fetchone()
    total = 0
    deleted_total = 0
    today = datetime.now().strftime('%Y%m%d')

    print(f"   现有: {existing_count}条, {existing_concepts}个概念")

    requested_ids = [cid for cid in (concept_ids or []) if cid]
    if full_refresh or concept_ids is None:
        cur.execute("SELECT code FROM concept ORDER BY code")
        requested_ids = [row[0] for row in cur.fetchall() if row[0]]
        if not requested_ids:
            concept_items = call_tushare('concept', fields='code')
            requested_ids = [c.get('code') for c in concept_items if c.get('code')]
            print("   concept 表为空，回退到 Tushare 概念列表")

    requested_ids = list(dict.fromkeys(requested_ids))

    refresh_mode = '全量' if full_refresh else '增量'
    print(f"   刷新模式: {refresh_mode}")
    print(f"   本次刷新概念数: {len(requested_ids)}")
    if not requested_ids:
        print(f"   增量: {today} ~ {today}，共 0 条")
        cur.close()
        conn.close()
        return
    
    def fetch_concept_detail(cid: str):
        items = call_tushare('concept_detail', id=cid, fields='id,concept_name,ts_code,name')
        concept_rows = {}
        for row in items:
            ts_code = row.get('ts_code')
            if ts_code:
                concept_rows[ts_code] = row
        return cid, concept_rows

    print(f"   并发抓取: MAX_WORKERS={MAX_WORKERS}")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_concept_detail, cid): cid for cid in requested_ids}
        for done, future in enumerate(as_completed(futures), 1):
            cid, concept_rows = future.result()
            if done == 1 or done % 50 == 0 or done == len(requested_ids):
                print(f"   进度: {done}/{len(requested_ids)}")

            current_codes = list(concept_rows.keys())
            if current_codes:
                cur.execute(
                    "DELETE FROM concept_detail WHERE id=%s AND NOT (ts_code = ANY(%s))",
                    (cid, current_codes),
                )
            else:
                cur.execute("DELETE FROM concept_detail WHERE id=%s", (cid,))
            deleted_total += cur.rowcount or 0

            for r in concept_rows.values():
                cur.execute("""
                    INSERT INTO concept_detail (id,concept_name,ts_code,name)
                    VALUES (%s,%s,%s,%s)
                    ON CONFLICT (id,ts_code) DO UPDATE SET
                        concept_name=EXCLUDED.concept_name,
                        name=EXCLUDED.name
                """, (r.get('id') or cid, r.get('concept_name'), r.get('ts_code'), r.get('name')))
                total += 1
    
    print(f"   增量: {today} ~ {today}，写入 {total} 条, 删除 {deleted_total} 条")
    conn.commit()
    cur.close()
    conn.close()


def update_index_daily():
    """更新指数日线 - 批量按日期范围"""
    print("📉 指数日线...")
    conn = get_db()
    cur = conn.cursor()
    
    last_date = get_last_date('stock_index_daily', 'trade_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = last_date
    today = datetime.now().strftime('%Y%m%d')
    
    indices = get_index_list()
    total = 0
    
    for idx in indices:
        if idx == '000001.SH':
            idx_clean = '000001.SH'
        else:
            idx_clean = idx
        items = call_tushare('index_daily', ts_code=idx_clean, start_date=start, end_date=today)
        for r in items:
            cur.execute("""
                INSERT INTO stock_index_daily (ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,trade_date) DO UPDATE SET close=EXCLUDED.close
            """, (r.get('ts_code'), r.get('trade_date'), r.get('open'),
                  r.get('high'), r.get('low'), r.get('close'), r.get('pre_close'),
                  r.get('change'), r.get('pct_chg'), r.get('vol'), r.get('amount')))
            total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_index_weight():
    """更新指数成分股权重 - 批量获取"""
    print("⚖️ 指数权重...")
    conn = get_db()
    cur = conn.cursor()
    last_date = get_last_date('index_weight', 'trade_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = last_date
    today = datetime.now().strftime('%Y%m%d')

    indices = get_index_list()
    total = 0

    if start > today:
        print(f"   增量: {start} ~ {today}，共 0 条")
        cur.close()
        conn.close()
        return

    print(f"   增量: {start} ~ {today}")

    for idx in indices:
        if last_date and last_date != '20200101':
            items = call_tushare('index_weight', index_code=idx, start_date=start, end_date=today)
        else:
            items = []

        if not items and (not last_date or last_date == '20200101'):
            print(f"   {idx}: 首次初始化，拉取最新快照")
            items = call_tushare('index_weight', index_code=idx)

        for r in items:
            cur.execute("""
                INSERT INTO index_weight (index_code,con_code,trade_date,weight)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (index_code,con_code,trade_date) DO UPDATE SET weight=EXCLUDED.weight
            """, (r.get('index_code'), r.get('con_code'),
                  r.get('trade_date'), r.get('weight')))
            total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_income():
    """更新利润表 - 按报告期批量分页获取"""
    print("💼 利润表...")
    conn = get_db()
    cur = conn.cursor()

    last_period = get_last_period('income', 'end_date')
    today = datetime.now().strftime('%Y%m%d')
    periods = quarters_since(last_period if last_period > '20191231' else '20191231', today)

    print(f"   近 {len(periods)} 个报告期")
    total = 0

    for period in periods:
        print(f"   获取报告期: {period}")
        for items in iter_tushare_pages('income', period=period):
            rows = [(r.get('ts_code'), r.get('ann_date'), r.get('f_ann_date'), r.get('end_date'),
                     r.get('report_type'), r.get('comp_type'), r.get('end_type'),
                     r.get('basic_eps'), r.get('diluted_eps'), r.get('total_revenue'),
                     r.get('revenue'), r.get('oper_profit'), r.get('n_income'),
                     r.get('n_income_attr_p'))
                    for r in items]
            cur.executemany("""
                INSERT INTO income (ts_code,ann_date,f_ann_date,end_date,report_type,comp_type,end_type,
                    basic_eps,diluted_eps,total_revenue,revenue,oper_profit,n_income,n_income_attr_p)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,end_date) DO UPDATE SET n_income=EXCLUDED.n_income
            """, rows)
            total += len(rows)

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_balancesheet():
    """更新资产负债表 - 按报告期批量分页获取"""
    print("🏦 资产负债表...")
    conn = get_db()
    cur = conn.cursor()
    last_period = get_last_period('balancesheet', 'end_date')
    today = datetime.now().strftime('%Y%m%d')
    periods = quarters_since(last_period if last_period > '20191231' else '20191231', today)

    total = 0

    for period in periods:
        print(f"   获取报告期: {period}")
        for items in iter_tushare_pages('balancesheet', period=period):
            rows = [(r.get('ts_code'), r.get('ann_date'), r.get('f_ann_date'), r.get('end_date'),
                     r.get('report_type'), r.get('comp_type'), r.get('end_type'),
                     r.get('total_assets'), r.get('total_liab'),
                     r.get('total_hldr_eqy_excl_min_int'), r.get('total_assets_eq'))
                    for r in items]
            cur.executemany("""
                INSERT INTO balancesheet (ts_code,ann_date,f_ann_date,end_date,report_type,comp_type,end_type,
                    total_assets,total_liab,total_hldr_eqy_excl_min_int,total_assets_eq)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,end_date) DO UPDATE SET total_assets=EXCLUDED.total_assets
            """, rows)
            total += len(rows)

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_cashflow():
    """更新现金流量表 - 按报告期批量分页获取"""
    print("💰 现金流量表...")
    conn = get_db()
    cur = conn.cursor()
    last_period = get_last_period('cashflow', 'end_date')
    today = datetime.now().strftime('%Y%m%d')
    periods = quarters_since(last_period if last_period > '20191231' else '20191231', today)

    total = 0

    for period in periods:
        print(f"   获取报告期: {period}")
        for items in iter_tushare_pages('cashflow', period=period):
            rows = [(r.get('ts_code'), r.get('ann_date'), r.get('f_ann_date'), r.get('end_date'),
                     r.get('report_type'), r.get('comp_type'), r.get('end_type'),
                     r.get('net_profit'), r.get('assets_impair_loss'),
                     r.get('deprec_assets'), r.get('amort_intang_assets'), r.get('invest_loss'))
                    for r in items]
            cur.executemany("""
                INSERT INTO cashflow (ts_code,ann_date,f_ann_date,end_date,report_type,comp_type,end_type,
                    net_profit,assets_impair_loss,deprec_assets,amort_intang_assets,invest_loss)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,end_date) DO UPDATE SET net_profit=EXCLUDED.net_profit
            """, rows)
            total += len(rows)

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_forecast():
    """更新业绩预告 - 批量按公告日期范围"""
    print("📋 业绩预告...")
    conn = get_db()
    cur = conn.cursor()
    last_date = get_last_date('forecast', 'ann_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') - timedelta(days=90)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = '20250101'
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    
    items = call_tushare('forecast', ann_date=start, end_date=today)
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO forecast (ts_code,ann_date,end_date,type,p_change_min,p_change_max,
                net_profit_min,net_profit_max,last_parent_net,summary,change_reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,ann_date) DO UPDATE SET net_profit_min=EXCLUDED.net_profit_min
        """, (r.get('ts_code'), r.get('ann_date'), r.get('end_date'), r.get('type'),
              r.get('p_change_min'), r.get('p_change_max'),
              r.get('net_profit_min'), r.get('net_profit_max'),
              r.get('last_parent_net'), r.get('summary'), r.get('change_reason')))
        total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_disclosure_date():
    """更新财报披露日期 - 全量"""
    print("📅 财报披露日期...")
    conn = get_db()
    cur = conn.cursor()
    last_date = get_last_date('disclosure_date', 'ann_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') - timedelta(days=365)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = '20200101'
    today = datetime.now().strftime('%Y%m%d')
    
    items = call_tushare('disclosure_date', start_date=start, end_date=today)
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO disclosure_date (ts_code,ann_date,end_date,pre_date,actual_date)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,end_date) DO UPDATE SET actual_date=EXCLUDED.actual_date
        """, (r.get('ts_code'), r.get('ann_date'), r.get('end_date'),
              r.get('pre_date'), r.get('actual_date')))
        total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_share_float():
    """更新流通股本 - 按 ann_date 分页增量"""
    print("🔄 流通股本...")
    conn = get_db()
    cur = conn.cursor()
    existing_count, last_date = get_table_snapshot('share_float', 'ann_date')
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    total = 0

    print(f"   现有: {existing_count}条, max ann_date={last_date or 'None'}")
    if start > today:
        print(f"   增量: {start} ~ {today}，共 0 条")
        cur.close()
        conn.close()
        return

    total_days = (datetime.strptime(today, '%Y%m%d') - datetime.strptime(start, '%Y%m%d')).days + 1
    for day_index, ann_date in enumerate(iter_dates(start, today), 1):
        if day_index == 1 or day_index % 30 == 0 or day_index == total_days:
            print(f"   进度(日): {day_index}/{total_days}, ann_date={ann_date}")
        for items in iter_tushare_pages('share_float', ann_date=ann_date):
            for r in filter_rows_by_date(items, 'ann_date', ann_date, ann_date):
                cur.execute("""
                    INSERT INTO share_float (ts_code,ann_date,float_date,float_share,float_ratio,holder_name,share_type)
                    VALUES (%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (ts_code,ann_date,float_date) DO UPDATE SET
                        float_share=EXCLUDED.float_share,
                        float_ratio=EXCLUDED.float_ratio,
                        holder_name=EXCLUDED.holder_name,
                        share_type=EXCLUDED.share_type
                """, (r.get('ts_code'), r.get('ann_date'), r.get('float_date'),
                      r.get('float_share'), r.get('float_ratio'),
                      r.get('holder_name'), r.get('share_type')))
                total += 1

    print(f"   增量: {start} ~ {today}，共 {total} 条")
    conn.commit()
    cur.close()
    conn.close()


def update_pledge_stat():
    """更新股权质押统计 - 按 end_date 翻页增量"""
    print("🏭 股权质押...")
    conn = get_db()
    cur = conn.cursor()
    existing_count, last_date = get_table_snapshot('pledge_stat', 'end_date')
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    total = 0

    print(f"   现有: {existing_count}条, max end_date={last_date or 'None'}")
    if start > today:
        print(f"   增量: {start} ~ {today}，共 0 条")
        cur.close()
        conn.close()
        return

    page_index = 0
    for items in iter_tushare_pages('pledge_stat'):
        page_index += 1
        if page_index == 1 or page_index % 5 == 0:
            print(f"   进度(页): {page_index}, 当前累计 {total} 条")
        page_dates = [normalize_date(r.get('end_date')) for r in items if normalize_date(r.get('end_date'))]
        for r in filter_rows_by_date(items, 'end_date', start, today):
            cur.execute("""
                INSERT INTO pledge_stat (ts_code,end_date,pledge_count,unrest_pledge,rest_pledge,total_share,pledge_ratio)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (ts_code,end_date) DO UPDATE SET
                    pledge_count=EXCLUDED.pledge_count,
                    unrest_pledge=EXCLUDED.unrest_pledge,
                    rest_pledge=EXCLUDED.rest_pledge,
                    total_share=EXCLUDED.total_share,
                    pledge_ratio=EXCLUDED.pledge_ratio
            """, (r.get('ts_code'), r.get('end_date'), r.get('pledge_count'),
                  r.get('unrest_pledge'), r.get('rest_pledge'),
                  r.get('total_share'), r.get('pledge_ratio')))
            total += 1
        if page_dates and max(page_dates) < start:
            break

    print(f"   增量: {start} ~ {today}，共 {total} 条")
    conn.commit()
    cur.close()
    conn.close()


def update_top_list():
    """更新龙虎榜明细 - 批量按日期范围"""
    print("🐉 龙虎榜...")
    conn = get_db()
    cur = conn.cursor()
    ensure_top_list_schema(cur)
    conn.commit()
    cur.execute("SELECT MAX(trade_date) FROM top_list")
    last_date = normalize_date(cur.fetchone()[0]) or '20200101'
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = last_date
    today = datetime.now().strftime('%Y%m%d')
    
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('top_list', trade_date=today)
    if not items:
        recent = get_recent_trading_days(5)
        for d in recent:
            items = call_tushare('top_list', trade_date=d)
            if items:
                break
    
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO top_list (trade_date,ts_code,name,close,pct_chg,turnover_rate,amount,buy,sell,net_buy,reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (trade_date,ts_code) DO UPDATE SET amount=EXCLUDED.amount
        """, (r.get('trade_date'), r.get('ts_code'), r.get('name'),
              r.get('close'), r.get('pct_change'), r.get('turnover_rate'),
              r.get('amount'), r.get('l_buy'), r.get('l_sell'),
              r.get('net_amount'), r.get('reason')))
        total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_stock_dc_hot():
    """更新东财热股 - 全量替换"""
    print("🔥 东财热股...")
    items = call_tushare('dc_hot')
    if not items:
        print("   无数据")
        return 0
    conn = get_db()
    cur = conn.cursor()
    cur.execute('TRUNCATE stock_dc_hot')
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO stock_dc_hot (trade_date,data_type,ts_code,ts_name,rank,pct_change,current_price,hot,concept,rank_time)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (r.get('trade_date'), r.get('data_type'), r.get('ts_code'),
              r.get('ts_name'), r.get('rank'), r.get('pct_change'),
              r.get('current_price'), r.get('hot'), r.get('concept'),
              r.get('rank_time')))
        total += 1
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()
    return total


def update_stock_ths_hot():
    """更新同花顺热股 - 全量替换"""
    print("🔥 同花顺热股...")
    items = call_tushare('ths_hot')
    if not items:
        print("   无数据")
        return 0
    conn = get_db()
    cur = conn.cursor()
    cur.execute('TRUNCATE stock_ths_hot')
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO stock_ths_hot (trade_date,data_type,ts_code,ts_name,rank,pct_change,current_price,hot,concept,rank_time,rank_reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (r.get('trade_date'), r.get('data_type'), r.get('ts_code'),
              r.get('ts_name') or '', r.get('rank'), r.get('pct_change'),
              r.get('current_price'), r.get('hot'), r.get('concept'),
              r.get('rank_time'), r.get('rank_reason')))
        total += 1
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()
    return total


def update_stock_repurchase():
    """更新回购数据 - 按日期范围"""
    print("🔄 回购数据...")
    conn = get_db()
    cur = conn.cursor()
    start, end, last_date = calc_table_increment_window('stock_repurchase', 'ann_date')
    if start > end:
        print(f"   已同步至 {last_date or 'None'}，end={end}，无新数据")
        conn.commit()
        cur.close()
        conn.close()
        return 0
    print(f"   增量: {start} ~ {end}")
    items = call_tushare('repurchase', start_date=start, end_date=end)
    if not items:
        print("   无新数据")
        conn.commit()
        cur.close()
        conn.close()
        return 0
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO stock_repurchase (ts_code,ann_date,end_date,proc,exp_date,vol,amount,high_limit,low_limit)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,ann_date) DO UPDATE SET amount=EXCLUDED.amount
        """, (r.get('ts_code'), r.get('ann_date'), r.get('end_date'),
              r.get('proc'), r.get('exp_date'), r.get('vol'),
              r.get('amount'), r.get('high_limit'), r.get('low_limit')))
        total += 1
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()
    return total


def update_stock_limit_list():
    """更新涨跌停 - 按日期"""
    print("🚦 涨跌停...")
    conn = get_db()
    cur = conn.cursor()
    start, end, last_date = calc_table_increment_window('stock_limit_list', 'trade_date')
    if start > end:
        print(f"   已同步至 {last_date or 'None'}，end={end}，无新数据")
        conn.commit()
        cur.close()
        conn.close()
        return 0
    print(f"   增量: {start} ~ {end}")
    # Tushare 旧 limit_list 已不再返回近期数据；新接口 limit_list_d 覆盖涨停/跌停/炸板。
    # limit_list_d 需要逐日查询
    total = 0
    start_dt = datetime.strptime(start, '%Y%m%d')
    end_dt = datetime.strptime(end, '%Y%m%d')
    d = start_dt
    while d <= end_dt:
        ds = d.strftime('%Y%m%d')
        items = call_tushare('limit_list_d', trade_date=ds)
        if not items:
            d += timedelta(days=1)
            continue
        for r in items:
            limit_type = r.get('limit_type') or r.get('limit')
            cur.execute("""
                INSERT INTO stock_limit_list (trade_date,ts_code,name,industry,close,pct_chg,amount,float_mv,total_mv,turnover_ratio,fd_amount,limit_type,first_time,last_time,open_times,up_stat,limit_times,pct_change,amp,freq,market_type,reason)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (trade_date,ts_code,limit_type) DO UPDATE SET amount=EXCLUDED.amount
            """, (r.get('trade_date'), r.get('ts_code'), r.get('name'),
                  r.get('industry'), r.get('close'), r.get('pct_chg'),
                  r.get('amount'), r.get('float_mv'), r.get('total_mv'),
                  r.get('turnover_ratio'), r.get('fd_amount'), limit_type,
                  r.get('first_time'), r.get('last_time'), r.get('open_times'),
                  r.get('up_stat'), r.get('limit_times'), r.get('pct_change'),
                  r.get('amp'), r.get('freq'), r.get('market_type'), r.get('reason')))
            total += 1
        d += timedelta(days=1)
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()
    return total


def update_margin():
    """更新融资融券数据 - 按日期逐日拉取

    注意：Tushare margin API 已改为仅返回交易所汇总数据（exchange_id），
    不再返回个股数据（ts_code）。因此改用 margin_detail API 获取个股融资融券数据。
    margin_detail 单日返回约 4000+ 条，需分页拉取。
    """
    print("📊 融资融券 (margin_detail)...")
    conn = get_db()
    cur = conn.cursor()

    last_date = get_last_date('margin', 'trade_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = last_date
    today = datetime.now().strftime('%Y%m%d')

    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        for items in iter_tushare_pages('margin_detail', trade_date=day):
            for r in items:
                if not r.get('ts_code'):
                    continue
                cur.execute("""
                    INSERT INTO margin (trade_date,ts_code,rzye,rzmre,rzche,
                        rqye,rqmre,rqchl)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (trade_date,ts_code) DO UPDATE SET
                        rzye=EXCLUDED.rzye,
                        rzmre=EXCLUDED.rzmre,
                        rzche=EXCLUDED.rzche,
                        rqye=EXCLUDED.rqye,
                        rqmre=EXCLUDED.rqmre,
                        rqchl=EXCLUDED.rqchl
                """, (r.get('trade_date'), r.get('ts_code'),
                      r.get('rzye'), r.get('rzmre'), r.get('rzche'),
                      r.get('rqye'), r.get('rqmre'), r.get('rqchl')))
                total += 1

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_cyq_perf():
    """每日筹码胜率数据（cyq_perf）- 10120积分特色数据"""
    configure_concurrency('special')
    print("🎯 每日筹码胜率 (cyq_perf)...")
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS cyq_perf (
            trade_date VARCHAR(10), ts_code VARCHAR(20),
            his_low NUMERIC, his_high NUMERIC,
            cost_5pct NUMERIC, cost_15pct NUMERIC, cost_50pct NUMERIC,
            cost_85pct NUMERIC, cost_95pct NUMERIC,
            weight_avg NUMERIC, winner_rate NUMERIC,
            PRIMARY KEY (trade_date, ts_code)
        )
    """)

    recent_days = sorted(get_recent_trading_days(5))
    print(f"   近5交易日: {recent_days}")

    total = 0
    for day in recent_days:
        items = call_tushare(
            'cyq_perf',
            trade_date=day,
            fields='ts_code,trade_date,his_low,his_high,cost_5pct,cost_15pct,cost_50pct,cost_85pct,cost_95pct,weight_avg,winner_rate'
        )
        if not items:
            continue

        rows = [
            (
                r.get('trade_date'), r.get('ts_code'),
                r.get('his_low'), r.get('his_high'),
                r.get('cost_5pct'), r.get('cost_15pct'), r.get('cost_50pct'),
                r.get('cost_85pct'), r.get('cost_95pct'),
                r.get('weight_avg'), r.get('winner_rate')
            )
            for r in items
        ]
        cur.executemany("""
            INSERT INTO cyq_perf (
                trade_date, ts_code, his_low, his_high,
                cost_5pct, cost_15pct, cost_50pct, cost_85pct, cost_95pct,
                weight_avg, winner_rate
            )
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (trade_date,ts_code) DO UPDATE SET
                his_low=EXCLUDED.his_low,
                his_high=EXCLUDED.his_high,
                cost_5pct=EXCLUDED.cost_5pct,
                cost_15pct=EXCLUDED.cost_15pct,
                cost_50pct=EXCLUDED.cost_50pct,
                cost_85pct=EXCLUDED.cost_85pct,
                cost_95pct=EXCLUDED.cost_95pct,
                weight_avg=EXCLUDED.weight_avg,
                winner_rate=EXCLUDED.winner_rate
        """, rows)
        total += len(rows)
        print(f"   {day}: {len(rows)}条")

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_cyq_chips():
    """每日筹码分布数据（cyq_chips）- 10120积分特色数据"""
    configure_concurrency('special')
    print("🧩 每日筹码分布 (cyq_chips)...")
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS cyq_chips (
            trade_date VARCHAR(10), ts_code VARCHAR(20),
            price NUMERIC, percent NUMERIC,
            PRIMARY KEY (trade_date, ts_code, price)
        )
    """)

    stocks = get_stock_list()
    recent_days = sorted(get_recent_trading_days(5))
    print(f"   近5交易日: {recent_days}, 股票: {len(stocks)}")

    total = 0

    def fetch(args):
        ts_code, trade_date = args
        return call_tushare(
            'cyq_chips',
            ts_code=ts_code,
            trade_date=trade_date,
            fields='ts_code,trade_date,price,percent'
        )

    for day in recent_days:
        print(f"   trade_date={day}")
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(fetch, (ts, day)): ts for ts in stocks}
            done = 0
            for future in as_completed(futures):
                items = future.result()
                done += 1
                if done % 500 == 0:
                    print(f"      进度: {done}/{len(stocks)}")
                if not items:
                    continue

                rows = [
                    (r.get('trade_date'), r.get('ts_code'), r.get('price'), r.get('percent'))
                    for r in items
                ]
                cur.executemany("""
                    INSERT INTO cyq_chips (trade_date,ts_code,price,percent)
                    VALUES (%s,%s,%s,%s)
                    ON CONFLICT (trade_date,ts_code,price) DO UPDATE SET
                        percent=EXCLUDED.percent
                """, rows)
                total += len(rows)

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_broker_recommend():
    """券商金股数据（broker_recommend）- 10120积分"""
    configure_concurrency('special')
    print("🏅 券商金股 (broker_recommend)...")
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS broker_recommend (
            month VARCHAR(6), broker VARCHAR(100),
            ts_code VARCHAR(20), name VARCHAR(100),
            PRIMARY KEY (month, broker, ts_code)
        )
    """)

    months_to_try = []
    current = datetime.now().replace(day=1)
    for _ in range(3):
        months_to_try.append(current.strftime('%Y%m'))
        if current.month == 1:
            current = current.replace(year=current.year - 1, month=12)
        else:
            current = current.replace(month=current.month - 1)

    items = []
    selected_month = months_to_try[0]
    for month in months_to_try:
        selected_month = month
        items = call_tushare(
            'broker_recommend',
            month=month,
            fields='month,broker,ts_code,name'
        )
        if items:
            break

    print(f"   月份: {selected_month}")

    total = 0
    if items:
        rows = [
            (r.get('month'), r.get('broker'), r.get('ts_code'), r.get('name'))
            for r in items
        ]
        cur.executemany("""
            INSERT INTO broker_recommend (month,broker,ts_code,name)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (month,broker,ts_code) DO UPDATE SET
                name=EXCLUDED.name
        """, rows)
        total = len(rows)

    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_block_trade():
    """更新大宗交易 - 批量按日期范围"""
    print("📦 大宗交易...")
    conn = get_db()
    cur = conn.cursor()
    last_date = get_last_date('block_trade', 'trade_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception as e:
        print(f"[update_tushare] warning: {e}")
        start = last_date
    today = datetime.now().strftime('%Y%m%d')
    
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('block_trade', start_date=start, end_date=today)
    
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO block_trade (ts_code,trade_date,price,vol,amount,buyer,seller)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code,trade_date) DO UPDATE SET amount=EXCLUDED.amount
        """, (r.get('ts_code'), r.get('trade_date'), r.get('price'),
              r.get('vol'), r.get('amount'), r.get('buyer'), r.get('seller')))
        total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_ths_index():
    """更新同花顺指数 - 全量"""
    print("📊 同花顺指数...")
    conn = get_db()
    cur = conn.cursor()
    
    items = call_tushare('ths_index')
    total = 0
    for r in items:
        cur.execute("""
            INSERT INTO ths_index (ts_code,name,count,exchange,list_date,type)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code) DO UPDATE SET name=EXCLUDED.name
        """, (r.get('ts_code'), r.get('name'), r.get('count'),
              r.get('exchange'), r.get('list_date'), r.get('type')))
        total += 1
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_ths_daily():
    """更新同花顺概念/行业指数日线"""
    print("📊 同花顺指数日线 (ths_daily)...")
    conn = get_db()
    cur = conn.cursor()

    # 1. 获取所有活跃概念/行业指数 ts_code
    items_n = call_tushare('ths_index', type='N')
    items_i = call_tushare('ths_index', type='I')
    seen = set()
    ts_codes = []
    for r in items_n + items_i:
        code = r.get('ts_code')
        if code and code not in seen:
            seen.add(code)
            ts_codes.append(code)
    print(f"   共 {len(ts_codes)} 个概念/行业指数")

    # 2. 增量：查表中最新日期
    last_date = get_last_date('ths_daily', 'trade_date')
    try:
        start = (datetime.strptime(last_date, '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    except Exception:
        start = last_date
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")

    if start > today:
        print(f"   无需更新")
        cur.close()
        conn.close()
        return 0

    # 3. 分批获取（ths_daily 支持逗号分隔 ts_code）
    total = 0
    batch_size = 100
    for i in range(0, len(ts_codes), batch_size):
        batch = ts_codes[i:i + batch_size]
        try:
            items = call_tushare('ths_daily', ts_code=','.join(batch), start_date=start, end_date=today)
            if items:
                rows = [(r.get('ts_code'), r.get('trade_date'), r.get('open'),
                         r.get('high'), r.get('low'), r.get('close'),
                         r.get('pre_close'), r.get('avg_price'),
                         r.get('change'), r.get('pct_change'),
                         r.get('vol'), r.get('turnover_rate'))
                        for r in items]
                cur.executemany("""
                    INSERT INTO ths_daily (ts_code,trade_date,open,high,low,close,
                        pre_close,avg_price,change,pct_change,vol,turnover_rate)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (ts_code,trade_date) DO UPDATE SET
                        close=EXCLUDED.close, pct_change=EXCLUDED.pct_change
                """, rows)
                total += len(rows)
                print(f"   批次 {i // batch_size + 1}/{(len(ts_codes) - 1) // batch_size + 1}: 写入 {len(rows)} 条")
        except Exception as e:
            print(f"   ❌ 批次 {i // batch_size + 1} 失败: {e}")

    print(f"   完成: {total}条")
    conn.commit()
    cur.close()
    conn.close()
    return total


def update_moneyflow():
    """更新个股资金流向 (moneyflow表) - 批量并发优化
    
    moneyflow API 支持逗号分隔多股票: ts_code='000001.SZ,000002.SZ,...'
    每200只股票为一批，每批约1.4秒，28批×3天=84批
    实际吞吐由 MAX_WORKERS + CALL_INTERVAL 决定
    """
    print("💶 个股资金流向 (moneyflow)...")
    stocks = get_stock_list()
    recent_days = get_recent_trading_days(3)
    print(f"   近3交易日: {recent_days}, 股票: {len(stocks)}")
    
    conn = get_db()
    cur = conn.cursor()
    total = 0
    
    # 按200只股票分批
    def fetch_batch(args):
        ts_batch, day = args
        items = call_tushare('moneyflow', ts_code=','.join(ts_batch), trade_date=day)
        return items
    
    # 生成任务: 每批200只股票 × 3天
    batch_size = 200
    all_batches = []
    for day in recent_days:
        for i in range(0, len(stocks), batch_size):
            batch = stocks[i:i+batch_size]
            all_batches.append((batch, day))
    
    print(f"   提交 {len(all_batches)} 个批量任务 ({MAX_WORKERS} 线程)...")
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch_batch, b): b for b in all_batches}
        done = 0
        for future in as_completed(futures):
            items = future.result()
            done += 1
            if done % 10 == 0:
                print(f"   进度: {done}/{len(all_batches)}")
            if items:
                rows = [(r.get('trade_date'), r.get('ts_code'),
                         r.get('net_mf_amount', 0), 0, 0) for r in items]
                cur.executemany("""
                    INSERT INTO moneyflow (trade_date,ts_code,net_inflow,main_net_inflow,super_net_inflow)
                    VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT (trade_date,ts_code) DO UPDATE SET net_inflow=EXCLUDED.net_inflow
                """, rows)
                total += len(rows)
    
    print(f"   写入: {total}条")
    conn.commit()
    cur.close()
    conn.close()


def update_realtime():
    """更新实时行情 - 委托给 sf.tushare.realtime 模块"""
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from skills.SupremeFormless.data.pipeline.realtime_price import get_realtime_price, save_to_db, is_trading_time, trading_time_msg
    stocks = get_stock_list()
    print(f"⚡ 实时行情（{len(stocks)}只）...")

    if not is_trading_time():
        msg = trading_time_msg()
        print(f"   {msg}，跳过。")
        return

    result = get_realtime_price(stocks)
    if result['status'] == 'error':
        print(f"   ❌ 获取失败: {result['error']}")
        return

    rows = list(result['data'].values())
    written = save_to_db(rows)
    print(f"   完成: 查询{result['count']}只，写入{written}条")


# ─────────────────────────────────────────────
#  主函数
# ─────────────────────────────────────────────

def _write_crawler_status(status: str, items: int = 0, note: str = '', error: str = None):
    """写入 crawler-status.json（tushare_daily）。"""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'crawler_status_checker',
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), 'scripts', 'ops', 'crawler_status_checker.py')
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.update_crawler_status('tushare_daily', status, items_crawled=items, note=note, error=error)
    except Exception as e:
        print(f"   ⚠️ 写入 crawler-status 失败: {e}")


def print_openclaw_completion_summary(status: str, note: str = ''):
    """Print completion summary for OpenClaw cron delivery."""
    log_file = '/Users/loyuruan/.hermes/workspace/logs/supremeformless/run_tushare_live.log'
    summary = ''
    try:
        with open(log_file, encoding='utf-8') as f:
            lines = f.readlines()
        summary_lines = [
            line.strip()
            for line in lines[-20:]
            if any(keyword in line for keyword in ['完成', '失败', '错误', '写入', '跳过', '⚠️'])
        ]
        summary = '\n'.join(summary_lines[-5:])
    except Exception as exc:
        summary = f'日志摘要读取失败: {exc}'

    print('\n==== OpenClaw Cron Summary ====')
    print('任务: Tushare 日更')
    print(f'状态: {status}')
    if note:
        print(f'说明: {note}')
    if summary:
        print('关键数据:')
        print(summary)


def update_top_inst():
    """机构追踪"""
    print("📊 机构追踪 (top_inst)...")
    try:
        conn = get_db()
        cur = conn.cursor()
        
        # Ensure table exists
        cur.execute("""
            CREATE TABLE IF NOT EXISTS stock_top_inst (
                trade_date VARCHAR(10), ts_code VARCHAR(20), exalter VARCHAR(200),
                buy NUMERIC, buy_rate NUMERIC, sell NUMERIC, sell_rate NUMERIC,
                net_buy NUMERIC, side VARCHAR(10), reason VARCHAR(500),
                PRIMARY KEY (trade_date, ts_code, exalter)
            )
        """)
        
        # Get recent trading day for data
        recent_days = get_recent_trading_days(1)
        if not recent_days:
            print("   无最近交易日")
            conn.close()
            return 0
        
        target_date = recent_days[0]
        items = call_tushare('top_inst', trade_date=target_date)
        if not items:
            print(f"   {target_date} 无数据")
            conn.close()
            return 0
        
        total = 0
        for r in items:
            cur.execute("""
                INSERT INTO stock_top_inst 
                    (trade_date, ts_code, exalter, buy, buy_rate, sell, sell_rate, net_buy, side, reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (trade_date, ts_code, exalter) DO UPDATE SET
                    buy=EXCLUDED.buy, buy_rate=EXCLUDED.buy_rate,
                    sell=EXCLUDED.sell, sell_rate=EXCLUDED.sell_rate,
                    net_buy=EXCLUDED.net_buy, side=EXCLUDED.side, reason=EXCLUDED.reason
            """, (r.get('trade_date'), r.get('ts_code'), r.get('exalter'),
                  r.get('buy'), r.get('buy_rate'), r.get('sell'), r.get('sell_rate'),
                  r.get('net_buy'), r.get('side'), r.get('reason')))
            total += 1
        
        conn.commit()
        cur.close()
        conn.close()
        print(f"   写入: {total}条")
        return total
    except Exception as e:
        print(f"top_inst error: {e}")
        return 0


def update_margin_summary():
    """融资融券汇总 - 用 margin_detail API"""
    print("📊 融资融券汇总 (margin_detail)...")
    try:
        conn = get_db()
        cur = conn.cursor()

        # 建表（与 API 实际返回字段一致）
        cur.execute("""
            CREATE TABLE IF NOT EXISTS margin_detail (
                trade_date VARCHAR(10), ts_code VARCHAR(20),
                exchange_id VARCHAR(20), name VARCHAR(100),
                rzye NUMERIC, rqye NUMERIC,
                rzmre NUMERIC, rqyl NUMERIC,
                rzche NUMERIC, rqchl NUMERIC,
                rqmcl NUMERIC, rzrqye NUMERIC,
                PRIMARY KEY (trade_date, ts_code)
            )
        """)

        recent_days = get_recent_trading_days(1)
        if not recent_days:
            print("   无最近交易日")
            conn.close()
            return 0

        target_date = recent_days[0]

        # 清空错误数据（API/表结构全错的那批）
        cur.execute("TRUNCATE margin_detail")

        total = 0
        for items in iter_tushare_pages('margin_detail', trade_date=target_date):
            for r in items:
                cur.execute("""
                    INSERT INTO margin_detail
                        (trade_date, ts_code, exchange_id, name,
                         rzye, rqye, rzmre, rqyl, rzche, rqchl, rqmcl, rzrqye)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (trade_date, ts_code) DO UPDATE SET
                        exchange_id=EXCLUDED.exchange_id, name=EXCLUDED.name,
                        rzye=EXCLUDED.rzye, rqye=EXCLUDED.rqye,
                        rzmre=EXCLUDED.rzmre, rqyl=EXCLUDED.rqyl,
                        rzche=EXCLUDED.rzche, rqchl=EXCLUDED.rqchl,
                        rqmcl=EXCLUDED.rqmcl, rzrqye=EXCLUDED.rzrqye
                """, (r.get('trade_date'), r.get('ts_code'),
                      r.get('exchange_id'), r.get('name'),
                      r.get('rzye'), r.get('rqye'),
                      r.get('rzmre'), r.get('rqyl'),
                      r.get('rzche'), r.get('rqchl'),
                      r.get('rqmcl'), r.get('rzrqye')))
                total += 1

        conn.commit()
        cur.close()
        conn.close()
        print(f"   写入: {total}条")
        return total
    except Exception as e:
        print(f"margin_detail error: {e}")
        return 0


def update_stock_moneyflow_hsgt():
    """沪深港通资金流 - 用 moneyflow_hsgt API"""
    print("📊 沪深港通资金流 (moneyflow_hsgt)...")
    try:
        conn = get_db()
        cur = conn.cursor()

        # 建表（每天一条汇总，PK 为 trade_date）
        cur.execute("""
            CREATE TABLE IF NOT EXISTS stock_moneyflow_hsgt (
                trade_date VARCHAR(10) PRIMARY KEY,
                ggt_ss NUMERIC, ggt_sz NUMERIC,
                hgt NUMERIC, sgt NUMERIC,
                north_money NUMERIC, south_money NUMERIC
            )
        """)

        recent_days = get_recent_trading_days(1)
        if not recent_days:
            print("   无最近交易日")
            conn.close()
            return 0

        target_date = recent_days[0]

        items = call_tushare('moneyflow_hsgt', trade_date=target_date)
        if not items:
            print(f"   {target_date} 无数据")
            conn.close()
            return 0

        total = 0
        for r in items:
            cur.execute("""
                INSERT INTO stock_moneyflow_hsgt
                    (trade_date, ggt_ss, ggt_sz, hgt, sgt, north_money, south_money)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (trade_date) DO UPDATE SET
                    ggt_ss=EXCLUDED.ggt_ss, ggt_sz=EXCLUDED.ggt_sz,
                    hgt=EXCLUDED.hgt, sgt=EXCLUDED.sgt,
                    north_money=EXCLUDED.north_money, south_money=EXCLUDED.south_money
            """, (r.get('trade_date'), r.get('ggt_ss'), r.get('ggt_sz'),
                  r.get('hgt'), r.get('sgt'),
                  r.get('north_money'), r.get('south_money')))
            total += 1

        conn.commit()
        cur.close()
        conn.close()
        print(f"   写入: {total}条")
        return total
    except Exception as e:
        print(f"moneyflow_hsgt error: {e}")
        return 0



# ─────────────────────────────────────────────
#  新增 P0/P1 缺口数据源（MCP 优先 + SDK/HTTP fallback）
# ─────────────────────────────────────────────


def _default_extension_start(days: int = 10) -> str:
    """新增高频接口首次接入时仅回补近 N 天，避免日更首次运行打满额度。"""
    return (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')


def _safe_get_last_date(table: str, date_col: str, default: str = '20200101') -> str:
    """读取表最大日期；表不存在/字段缺失/空表时返回指定默认值。"""
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            sql.SQL("SELECT MAX({date_col}) FROM {table}").format(
                date_col=sql.Identifier(date_col),
                table=sql.Identifier(table),
            )
        )
        result = cur.fetchone()[0]
        return normalize_date(result) or str(result or default).replace('-', '')
    except Exception as exc:
        conn.rollback()
        print(f"[update_tushare] warning: {table}.{date_col} last date failed: {exc}")
        return default
    finally:
        cur.close()
        conn.close()


def update_suspend():
    """P0 停复牌信息：用于风险过滤和报告风险提示。"""
    print("⏸️ 停复牌信息 (suspend)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_suspend (
            ts_code VARCHAR(20), suspend_date VARCHAR(10), resume_date VARCHAR(10),
            ann_date VARCHAR(10), suspend_reason TEXT, reason_type VARCHAR(100),
            PRIMARY KEY (ts_code, suspend_date)
        )
    """)
    last_date = _safe_get_last_date('stock_suspend', 'suspend_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")

    total = 0
    for day in iter_dates(start, today):
        items = call_tushare('suspend', suspend_date=day)
        if not items:
            continue
        rows = [
            (
                r.get('ts_code'), r.get('suspend_date'), r.get('resume_date'),
                r.get('ann_date'), r.get('suspend_reason'), r.get('reason_type'),
            )
            for r in items
            if r.get('ts_code') and r.get('suspend_date')
        ]
        cur.executemany("""
            INSERT INTO stock_suspend (
                ts_code, suspend_date, resume_date, ann_date, suspend_reason, reason_type
            ) VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (ts_code, suspend_date) DO UPDATE SET
                resume_date=EXCLUDED.resume_date,
                ann_date=EXCLUDED.ann_date,
                suspend_reason=EXCLUDED.suspend_reason,
                reason_type=EXCLUDED.reason_type
        """, rows)
        total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_hsgt_top10():
    """P0 沪深股通十大成交：北向资金个股偏好信号。"""
    print("🌉 沪深股通十大成交 (hsgt_top10)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hsgt_top10 (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100),
            close NUMERIC, change NUMERIC, rank INTEGER, market_type VARCHAR(20),
            amount NUMERIC, net_amount NUMERIC, buy NUMERIC, sell NUMERIC,
            PRIMARY KEY (trade_date, ts_code, market_type)
        )
    """)
    last_date = _safe_get_last_date('hsgt_top10', 'trade_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('hsgt_top10', start_date=start, end_date=today)
    rows = [
        (
            r.get('trade_date'), r.get('ts_code'), r.get('name'), r.get('close'),
            r.get('change'), r.get('rank'), r.get('market_type'), r.get('amount'),
            r.get('net_amount'), r.get('buy'), r.get('sell'),
        )
        for r in items
        if r.get('trade_date') and r.get('ts_code')
    ]
    cur.executemany("""
        INSERT INTO hsgt_top10 (
            trade_date, ts_code, name, close, change, rank, market_type, amount, net_amount, buy, sell
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date, ts_code, market_type) DO UPDATE SET
            name=EXCLUDED.name, close=EXCLUDED.close, change=EXCLUDED.change,
            rank=EXCLUDED.rank, amount=EXCLUDED.amount, net_amount=EXCLUDED.net_amount,
            buy=EXCLUDED.buy, sell=EXCLUDED.sell
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_ggt_top10():
    """P1 港股通十大成交：南向资金偏好补充。"""
    print("🌁 港股通十大成交 (ggt_top10)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ggt_top10 (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100),
            close NUMERIC, p_change NUMERIC, rank INTEGER, market_type VARCHAR(20),
            amount NUMERIC, net_amount NUMERIC,
            sh_amount NUMERIC, sh_net_amount NUMERIC, sh_buy NUMERIC, sh_sell NUMERIC,
            sz_amount NUMERIC, sz_net_amount NUMERIC, sz_buy NUMERIC, sz_sell NUMERIC,
            PRIMARY KEY (trade_date, ts_code, market_type)
        )
    """)
    last_date = _safe_get_last_date('ggt_top10', 'trade_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = []
    for day in iter_dates(start, today):
        items.extend(call_tushare('ggt_top10', trade_date=day))
    rows = [
        (
            r.get('trade_date'), r.get('ts_code'), r.get('name'), r.get('close'),
            r.get('p_change'), r.get('rank'), r.get('market_type'), r.get('amount'),
            r.get('net_amount'), r.get('sh_amount'), r.get('sh_net_amount'),
            r.get('sh_buy'), r.get('sh_sell'), r.get('sz_amount'),
            r.get('sz_net_amount'), r.get('sz_buy'), r.get('sz_sell'),
        )
        for r in items
        if r.get('trade_date') and r.get('ts_code')
    ]
    cur.executemany("""
        INSERT INTO ggt_top10 (
            trade_date, ts_code, name, close, p_change, rank, market_type, amount, net_amount,
            sh_amount, sh_net_amount, sh_buy, sh_sell, sz_amount, sz_net_amount, sz_buy, sz_sell
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date, ts_code, market_type) DO UPDATE SET
            name=EXCLUDED.name, close=EXCLUDED.close, p_change=EXCLUDED.p_change,
            rank=EXCLUDED.rank, amount=EXCLUDED.amount, net_amount=EXCLUDED.net_amount,
            sh_amount=EXCLUDED.sh_amount, sh_net_amount=EXCLUDED.sh_net_amount,
            sh_buy=EXCLUDED.sh_buy, sh_sell=EXCLUDED.sh_sell,
            sz_amount=EXCLUDED.sz_amount, sz_net_amount=EXCLUDED.sz_net_amount,
            sz_buy=EXCLUDED.sz_buy, sz_sell=EXCLUDED.sz_sell
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_hs_const():
    """P0 沪深股通成分：概念/资金北向过滤基础表。"""
    print("🧭 沪深股通成分 (hs_const)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS hs_const (
            ts_code VARCHAR(20), hs_type VARCHAR(10), in_date VARCHAR(10),
            out_date VARCHAR(10), is_new VARCHAR(5),
            PRIMARY KEY (ts_code, hs_type, in_date)
        )
    """)
    rows = []
    for hs_type in ['SH', 'SZ']:
        # Tushare MCP 的 hs_const 工具名/参数映射不稳定，官方 HTTP api_name
        # 仍是 hs_const；这里直接走 HTTP，避免 MCP 空响应导致整表无更新。
        items = call_tushare_sdk_fallback('hs_const', hs_type=hs_type)
        rows.extend([
            (r.get('ts_code'), r.get('hs_type') or hs_type, r.get('in_date'), r.get('out_date'), r.get('is_new'))
            for r in items
            if r.get('ts_code') and (r.get('in_date') or r.get('is_new'))
        ])
    cur.executemany("""
        INSERT INTO hs_const (ts_code, hs_type, in_date, out_date, is_new)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (ts_code, hs_type, in_date) DO UPDATE SET
            out_date=EXCLUDED.out_date, is_new=EXCLUDED.is_new
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_margin_secs():
    """P1 融资融券标的（盘前）：两融可交易池。"""
    print("🏦 融资融券标的 (margin_secs)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS margin_secs (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100), exchange VARCHAR(20),
            PRIMARY KEY (trade_date, ts_code)
        )
    """)
    last_date = _safe_get_last_date('margin_secs', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        items = call_tushare('margin_secs', trade_date=day)
        rows = [
            (r.get('trade_date'), r.get('ts_code'), r.get('name'), r.get('exchange'))
            for r in items
            if r.get('trade_date') and r.get('ts_code')
        ]
        cur.executemany("""
            INSERT INTO margin_secs (trade_date, ts_code, name, exchange)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (trade_date, ts_code) DO UPDATE SET
                name=EXCLUDED.name, exchange=EXCLUDED.exchange
        """, rows)
        total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_limit_list_ths():
    """P0 同花顺涨跌停榜：打板情绪和题材强度。"""
    print("🔥 同花顺涨跌停榜 (limit_list_ths)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS limit_list_ths (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100),
            price NUMERIC, pct_chg NUMERIC, open_num INTEGER, lu_desc TEXT,
            limit_type VARCHAR(20), tag VARCHAR(100), status VARCHAR(50),
            limit_order NUMERIC, limit_amount NUMERIC, turnover_rate NUMERIC,
            free_float NUMERIC, lu_limit_order NUMERIC, limit_up_suc_rate NUMERIC,
            turnover NUMERIC, market_type VARCHAR(20),
            PRIMARY KEY (trade_date, ts_code, limit_type)
        )
    """)
    last_date = _safe_get_last_date('limit_list_ths', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        for items in iter_tushare_pages('limit_list_ths', trade_date=day):
            rows = [
                (
                    r.get('trade_date'), r.get('ts_code'), r.get('name'), r.get('price'),
                    r.get('pct_chg'), r.get('open_num'), r.get('lu_desc'), r.get('limit_type'),
                    r.get('tag'), r.get('status'), r.get('limit_order'), r.get('limit_amount'),
                    r.get('turnover_rate'), r.get('free_float'), r.get('lu_limit_order'),
                    r.get('limit_up_suc_rate'), r.get('turnover'), r.get('market_type'),
                )
                for r in items
                if r.get('trade_date') and r.get('ts_code')
            ]
            cur.executemany("""
                INSERT INTO limit_list_ths (
                    trade_date, ts_code, name, price, pct_chg, open_num, lu_desc,
                    limit_type, tag, status, limit_order, limit_amount, turnover_rate,
                    free_float, lu_limit_order, limit_up_suc_rate, turnover, market_type
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (trade_date, ts_code, limit_type) DO UPDATE SET
                    name=EXCLUDED.name, price=EXCLUDED.price, pct_chg=EXCLUDED.pct_chg,
                    open_num=EXCLUDED.open_num, lu_desc=EXCLUDED.lu_desc, tag=EXCLUDED.tag,
                    status=EXCLUDED.status, limit_order=EXCLUDED.limit_order,
                    limit_amount=EXCLUDED.limit_amount, turnover_rate=EXCLUDED.turnover_rate,
                    free_float=EXCLUDED.free_float, lu_limit_order=EXCLUDED.lu_limit_order,
                    limit_up_suc_rate=EXCLUDED.limit_up_suc_rate, turnover=EXCLUDED.turnover,
                    market_type=EXCLUDED.market_type
            """, rows)
            total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_limit_step():
    """P0 连板天梯：强势股/题材热度信号。"""
    print("🪜 涨停连板天梯 (limit_step)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS limit_step (
            trade_date VARCHAR(10), ts_code VARCHAR(20), name VARCHAR(100), nums INTEGER,
            PRIMARY KEY (trade_date, ts_code)
        )
    """)
    last_date = _safe_get_last_date('limit_step', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        items = call_tushare('limit_step', trade_date=day)
        rows = [(r.get('trade_date'), r.get('ts_code'), r.get('name'), r.get('nums')) for r in items if r.get('trade_date') and r.get('ts_code')]
        cur.executemany("""
            INSERT INTO limit_step (trade_date, ts_code, name, nums)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (trade_date, ts_code) DO UPDATE SET name=EXCLUDED.name, nums=EXCLUDED.nums
        """, rows)
        total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_index_classify():
    """P0 申万行业分类：行业/概念匹配基础维表。"""
    print("🏭 申万行业分类 (index_classify)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS index_classify (
            index_code VARCHAR(20), industry_name VARCHAR(100), parent_code VARCHAR(20),
            level VARCHAR(10), industry_code VARCHAR(20), is_pub VARCHAR(5),
            PRIMARY KEY (index_code)
        )
    """)
    rows = []
    for level in ['L1', 'L2', 'L3']:
        items = call_tushare('index_classify', src='SW2021', level=level)
        rows.extend([
            (
                r.get('index_code'), r.get('industry_name'), r.get('parent_code'),
                r.get('level'), r.get('industry_code'), r.get('is_pub'),
            )
            for r in items
            if r.get('index_code')
        ])
    cur.executemany("""
        INSERT INTO index_classify (index_code, industry_name, parent_code, level, industry_code, is_pub)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (index_code) DO UPDATE SET
            industry_name=EXCLUDED.industry_name, parent_code=EXCLUDED.parent_code,
            level=EXCLUDED.level, industry_code=EXCLUDED.industry_code, is_pub=EXCLUDED.is_pub
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_index_member_all():
    """P0 申万行业成分：股票行业映射。"""
    print("🏗️ 申万行业成分 (index_member_all)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS index_member_all (
            l1_code VARCHAR(20), l1_name VARCHAR(100), l2_code VARCHAR(20), l2_name VARCHAR(100),
            l3_code VARCHAR(20), l3_name VARCHAR(100), ts_code VARCHAR(20), name VARCHAR(100),
            in_date VARCHAR(10), out_date VARCHAR(10), is_new VARCHAR(5),
            PRIMARY KEY (ts_code, l3_code, in_date)
        )
    """)
    items = call_tushare('index_member_all', is_new='Y')
    rows = [
        (
            r.get('l1_code'), r.get('l1_name'), r.get('l2_code'), r.get('l2_name'),
            r.get('l3_code'), r.get('l3_name'), r.get('ts_code'), r.get('name'),
            r.get('in_date'), r.get('out_date'), r.get('is_new'),
        )
        for r in items
        if r.get('ts_code') and r.get('l3_code') and r.get('in_date')
    ]
    cur.executemany("""
        INSERT INTO index_member_all (
            l1_code, l1_name, l2_code, l2_name, l3_code, l3_name,
            ts_code, name, in_date, out_date, is_new
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (ts_code, l3_code, in_date) DO UPDATE SET
            l1_code=EXCLUDED.l1_code, l1_name=EXCLUDED.l1_name,
            l2_code=EXCLUDED.l2_code, l2_name=EXCLUDED.l2_name,
            l3_name=EXCLUDED.l3_name, name=EXCLUDED.name,
            out_date=EXCLUDED.out_date, is_new=EXCLUDED.is_new
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


THS_MEMBER_CIRCUIT_BREAKER_THRESHOLD = 5


def ensure_ths_member_sync_tables(cur):
    """Prepare ths_member incremental metadata and failure journal."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ths_member (
            ts_code VARCHAR(20), con_code VARCHAR(20), con_name VARCHAR(100),
            PRIMARY KEY (ts_code, con_code)
        )
    """)
    cur.execute("ALTER TABLE ths_member ADD COLUMN IF NOT EXISTS synced_at TIMESTAMPTZ")
    cur.execute("UPDATE ths_member SET synced_at = NOW() WHERE synced_at IS NULL")
    cur.execute("ALTER TABLE ths_index ADD COLUMN IF NOT EXISTS member_synced_at TIMESTAMPTZ")
    cur.execute("""
        UPDATE ths_index i
        SET member_synced_at = m.max_synced_at
        FROM (
            SELECT ts_code, MAX(synced_at) AS max_synced_at
            FROM ths_member
            GROUP BY ts_code
        ) m
        WHERE i.ts_code = m.ts_code
          AND i.member_synced_at IS NULL
          AND m.max_synced_at IS NOT NULL
    """)
    cur.execute("CREATE SCHEMA IF NOT EXISTS sf")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sf.ths_member_sync_failures (
            index_code VARCHAR(20) PRIMARY KEY,
            failure_count INTEGER NOT NULL DEFAULT 0,
            last_reason VARCHAR(50),
            last_error TEXT,
            first_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_failed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            resolved_at TIMESTAMPTZ
        )
    """)


def get_pending_ths_member_codes(cur) -> list[str]:
    cur.execute("""
        WITH member_state AS (
            SELECT ts_code, COUNT(*) AS member_count, MAX(synced_at) AS max_synced_at
            FROM ths_member
            GROUP BY ts_code
        ),
        unresolved_failures AS (
            SELECT index_code
            FROM sf.ths_member_sync_failures
            WHERE resolved_at IS NULL
        )
        SELECT i.ts_code
        FROM ths_index i
        LEFT JOIN member_state m ON m.ts_code = i.ts_code
        LEFT JOIN unresolved_failures f ON f.index_code = i.ts_code
        WHERE i.ts_code IS NOT NULL
          AND (
              m.member_count IS NULL
              OR i.member_synced_at IS NULL
              OR f.index_code IS NOT NULL
          )
        ORDER BY
            CASE WHEN f.index_code IS NOT NULL THEN 0 ELSE 1 END,
            i.ts_code
    """)
    return [row[0] for row in cur.fetchall()]


def record_ths_member_sync_failure(cur, index_code: str, reason: str, error: str):
    cur.execute("""
        INSERT INTO sf.ths_member_sync_failures (
            index_code, failure_count, last_reason, last_error, first_failed_at, last_failed_at, resolved_at
        )
        VALUES (%s, 1, %s, %s, NOW(), NOW(), NULL)
        ON CONFLICT (index_code) DO UPDATE SET
            failure_count = sf.ths_member_sync_failures.failure_count + 1,
            last_reason = EXCLUDED.last_reason,
            last_error = EXCLUDED.last_error,
            last_failed_at = NOW(),
            resolved_at = NULL
    """, (index_code, reason, error[:1000]))


def resolve_ths_member_sync_failure(cur, index_code: str):
    cur.execute("""
        UPDATE sf.ths_member_sync_failures
        SET resolved_at = NOW()
        WHERE index_code = %s AND resolved_at IS NULL
    """, (index_code,))


def is_ths_member_circuit_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(keyword in message for keyword in ('502', 'bad gateway', 'timed out', 'timeout'))


def update_ths_member():
    """P0 同花顺概念成分：只同步新增/上次失败的 ths_index。"""
    print("🧩 同花顺行业概念成分 (ths_member)...")
    conn = get_db()
    cur = conn.cursor()
    ensure_ths_member_sync_tables(cur)

    cur.execute("SELECT COUNT(*) FROM ths_index")
    ths_index_count = cur.fetchone()[0]
    if ths_index_count == 0:
        print("   ths_index 为空，先同步同花顺指数列表")
        cur.close()
        conn.close()
        update_ths_index()
        conn = get_db()
        cur = conn.cursor()
        ensure_ths_member_sync_tables(cur)

    ths_codes = get_pending_ths_member_codes(cur)
    print(f"   待同步指数: {len(ths_codes)} 个")
    if not ths_codes:
        cur.close()
        conn.close()
        print("   无需更新")
        return 0

    total = 0
    failed = 0
    consecutive_circuit_errors = 0
    for idx, code in enumerate(ths_codes, start=1):
        try:
            items = call_tushare_mcp('ths_member', ts_code=code)
            rows = [
                (r.get('ts_code') or code, r.get('con_code'), r.get('con_name'))
                for r in items
                if (r.get('ts_code') or code) and r.get('con_code')
            ]
            if not rows:
                raise RuntimeError("ths_member 返回空结果")

            con_codes = [row[1] for row in rows]
            cur.execute(
                "DELETE FROM ths_member WHERE ts_code=%s AND NOT (con_code = ANY(%s))",
                (code, con_codes),
            )
            cur.executemany("""
                INSERT INTO ths_member (ts_code, con_code, con_name, synced_at)
                VALUES (%s,%s,%s,NOW())
                ON CONFLICT (ts_code, con_code) DO UPDATE SET
                    con_name=EXCLUDED.con_name,
                    synced_at=NOW()
            """, rows)
            cur.execute("UPDATE ths_index SET member_synced_at = NOW() WHERE ts_code = %s", (code,))
            resolve_ths_member_sync_failure(cur, code)
            total += len(rows)
            consecutive_circuit_errors = 0
        except Exception as exc:
            failed += 1
            reason = 'api_error'
            if is_ths_member_circuit_error(exc):
                consecutive_circuit_errors += 1
                reason = 'mcp_timeout_or_502'
            else:
                consecutive_circuit_errors = 0
            record_ths_member_sync_failure(cur, code, reason, str(exc))
            print(f"   ⚠️ {code} 同步失败: {str(exc)[:160]}")

            if consecutive_circuit_errors >= THS_MEMBER_CIRCUIT_BREAKER_THRESHOLD:
                remaining_codes = ths_codes[idx:]
                for remaining_code in remaining_codes:
                    record_ths_member_sync_failure(
                        cur,
                        remaining_code,
                        'circuit_breaker',
                        f'连续 {consecutive_circuit_errors} 次 MCP 502/timeout，跳过本轮剩余 ths_member',
                    )
                failed += len(remaining_codes)
                print(
                    f"   🧯 连续 {consecutive_circuit_errors} 次 MCP 502/timeout，"
                    f"跳过剩余 {len(remaining_codes)} 个指数"
                )
                break

        if idx % 50 == 0 or idx == len(ths_codes):
            print(f"   进度: {idx}/{len(ths_codes)}，写入 {total} 条，失败 {failed} 个")
            conn.commit()

    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条，失败/跳过: {failed}个")
    return total


def update_moneyflow_ind_ths():
    """P0 同花顺行业资金流：行业热度/资金评分。"""
    print("💸 行业资金流 THS (moneyflow_ind_ths)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS moneyflow_ind_ths (
            trade_date VARCHAR(10), ts_code VARCHAR(20), industry VARCHAR(100), lead_stock VARCHAR(100),
            close NUMERIC, pct_change NUMERIC, company_num INTEGER, pct_change_stock VARCHAR(100),
            close_price NUMERIC, net_buy_amount NUMERIC, net_sell_amount NUMERIC, net_amount NUMERIC,
            PRIMARY KEY (trade_date, ts_code)
        )
    """)
    last_date = _safe_get_last_date('moneyflow_ind_ths', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        items = call_tushare('moneyflow_ind_ths', trade_date=day)
        rows = [
            (
                r.get('trade_date'), r.get('ts_code'), r.get('industry'), r.get('lead_stock'),
                r.get('close'), r.get('pct_change'), r.get('company_num'), r.get('pct_change_stock'),
                r.get('close_price'), r.get('net_buy_amount'), r.get('net_sell_amount'), r.get('net_amount'),
            )
            for r in items
            if r.get('trade_date') and r.get('ts_code')
        ]
        cur.executemany("""
            INSERT INTO moneyflow_ind_ths (
                trade_date, ts_code, industry, lead_stock, close, pct_change, company_num,
                pct_change_stock, close_price, net_buy_amount, net_sell_amount, net_amount
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (trade_date, ts_code) DO UPDATE SET
                industry=EXCLUDED.industry, lead_stock=EXCLUDED.lead_stock,
                close=EXCLUDED.close, pct_change=EXCLUDED.pct_change,
                company_num=EXCLUDED.company_num, pct_change_stock=EXCLUDED.pct_change_stock,
                close_price=EXCLUDED.close_price, net_buy_amount=EXCLUDED.net_buy_amount,
                net_sell_amount=EXCLUDED.net_sell_amount, net_amount=EXCLUDED.net_amount
        """, rows)
        total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_moneyflow_ind_dc():
    """P0 东财板块资金流：行业/概念资金评分。"""
    print("💸 板块资金流 DC (moneyflow_ind_dc)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS moneyflow_ind_dc (
            trade_date VARCHAR(10), content_type VARCHAR(20), ts_code VARCHAR(20), name VARCHAR(100),
            pct_change NUMERIC, close NUMERIC, net_amount NUMERIC, net_amount_rate NUMERIC,
            buy_elg_amount NUMERIC, buy_elg_amount_rate NUMERIC,
            buy_lg_amount NUMERIC, buy_lg_amount_rate NUMERIC,
            buy_md_amount NUMERIC, buy_md_amount_rate NUMERIC,
            buy_sm_amount NUMERIC, buy_sm_amount_rate NUMERIC,
            buy_sm_amount_stock VARCHAR(100), rank INTEGER,
            PRIMARY KEY (trade_date, content_type, ts_code)
        )
    """)
    last_date = _safe_get_last_date('moneyflow_ind_dc', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        for content_type in ['行业', '概念', '地域']:
            items = call_tushare('moneyflow_ind_dc', trade_date=day, content_type=content_type)
            rows = [
                (
                    r.get('trade_date'), r.get('content_type') or content_type, r.get('ts_code'), r.get('name'),
                    r.get('pct_change'), r.get('close'), r.get('net_amount'), r.get('net_amount_rate'),
                    r.get('buy_elg_amount'), r.get('buy_elg_amount_rate'),
                    r.get('buy_lg_amount'), r.get('buy_lg_amount_rate'),
                    r.get('buy_md_amount'), r.get('buy_md_amount_rate'),
                    r.get('buy_sm_amount'), r.get('buy_sm_amount_rate'),
                    r.get('buy_sm_amount_stock'), r.get('rank'),
                )
                for r in items
                if r.get('trade_date') and r.get('ts_code')
            ]
            cur.executemany("""
                INSERT INTO moneyflow_ind_dc (
                    trade_date, content_type, ts_code, name, pct_change, close, net_amount,
                    net_amount_rate, buy_elg_amount, buy_elg_amount_rate, buy_lg_amount,
                    buy_lg_amount_rate, buy_md_amount, buy_md_amount_rate, buy_sm_amount,
                    buy_sm_amount_rate, buy_sm_amount_stock, rank
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (trade_date, content_type, ts_code) DO UPDATE SET
                    name=EXCLUDED.name, pct_change=EXCLUDED.pct_change, close=EXCLUDED.close,
                    net_amount=EXCLUDED.net_amount, net_amount_rate=EXCLUDED.net_amount_rate,
                    buy_elg_amount=EXCLUDED.buy_elg_amount, buy_elg_amount_rate=EXCLUDED.buy_elg_amount_rate,
                    buy_lg_amount=EXCLUDED.buy_lg_amount, buy_lg_amount_rate=EXCLUDED.buy_lg_amount_rate,
                    buy_md_amount=EXCLUDED.buy_md_amount, buy_md_amount_rate=EXCLUDED.buy_md_amount_rate,
                    buy_sm_amount=EXCLUDED.buy_sm_amount, buy_sm_amount_rate=EXCLUDED.buy_sm_amount_rate,
                    buy_sm_amount_stock=EXCLUDED.buy_sm_amount_stock, rank=EXCLUDED.rank
            """, rows)
            total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_moneyflow_mkt_dc():
    """P0 东财大盘资金流：全市场资金风险偏好。"""
    print("💸 大盘资金流 DC (moneyflow_mkt_dc)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS moneyflow_mkt_dc (
            trade_date VARCHAR(10) PRIMARY KEY,
            close_sh NUMERIC, pct_change_sh NUMERIC, close_sz NUMERIC, pct_change_sz NUMERIC,
            net_amount NUMERIC, net_amount_rate NUMERIC,
            buy_elg_amount NUMERIC, buy_elg_amount_rate NUMERIC,
            buy_lg_amount NUMERIC, buy_lg_amount_rate NUMERIC,
            buy_md_amount NUMERIC, buy_md_amount_rate NUMERIC,
            buy_sm_amount NUMERIC, buy_sm_amount_rate NUMERIC
        )
    """)
    last_date = _safe_get_last_date('moneyflow_mkt_dc', 'trade_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('moneyflow_mkt_dc', start_date=start, end_date=today)
    rows = [
        (
            r.get('trade_date'), r.get('close_sh'), r.get('pct_change_sh'),
            r.get('close_sz'), r.get('pct_change_sz'), r.get('net_amount'),
            r.get('net_amount_rate'), r.get('buy_elg_amount'), r.get('buy_elg_amount_rate'),
            r.get('buy_lg_amount'), r.get('buy_lg_amount_rate'), r.get('buy_md_amount'),
            r.get('buy_md_amount_rate'), r.get('buy_sm_amount'), r.get('buy_sm_amount_rate'),
        )
        for r in items
        if r.get('trade_date')
    ]
    cur.executemany("""
        INSERT INTO moneyflow_mkt_dc (
            trade_date, close_sh, pct_change_sh, close_sz, pct_change_sz, net_amount,
            net_amount_rate, buy_elg_amount, buy_elg_amount_rate, buy_lg_amount,
            buy_lg_amount_rate, buy_md_amount, buy_md_amount_rate, buy_sm_amount, buy_sm_amount_rate
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date) DO UPDATE SET
            close_sh=EXCLUDED.close_sh, pct_change_sh=EXCLUDED.pct_change_sh,
            close_sz=EXCLUDED.close_sz, pct_change_sz=EXCLUDED.pct_change_sz,
            net_amount=EXCLUDED.net_amount, net_amount_rate=EXCLUDED.net_amount_rate,
            buy_elg_amount=EXCLUDED.buy_elg_amount, buy_elg_amount_rate=EXCLUDED.buy_elg_amount_rate,
            buy_lg_amount=EXCLUDED.buy_lg_amount, buy_lg_amount_rate=EXCLUDED.buy_lg_amount_rate,
            buy_md_amount=EXCLUDED.buy_md_amount, buy_md_amount_rate=EXCLUDED.buy_md_amount_rate,
            buy_sm_amount=EXCLUDED.buy_sm_amount, buy_sm_amount_rate=EXCLUDED.buy_sm_amount_rate
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_dc_concept():
    """P0 东财题材库：题材强度与领涨股。"""
    print("🧠 东财题材库 (dc_concept)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS dc_concept (
            theme_code VARCHAR(20), trade_date VARCHAR(10), name VARCHAR(100),
            pct_change NUMERIC, hot NUMERIC, sort INTEGER, strength NUMERIC,
            z_t_num INTEGER, main_change NUMERIC, lead_stock VARCHAR(100),
            lead_stock_code VARCHAR(20), lead_stock_pct_change NUMERIC,
            PRIMARY KEY (trade_date, theme_code)
        )
    """)
    last_date = _safe_get_last_date('dc_concept', 'trade_date', _default_extension_start(10))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    total = 0
    for day in iter_dates(start, today):
        items = call_tushare('dc_concept', trade_date=day)
        rows = [
            (
                r.get('theme_code'), r.get('trade_date'), r.get('name'), r.get('pct_change'),
                r.get('hot'), r.get('sort'), r.get('strength'), r.get('z_t_num'),
                r.get('main_change'), r.get('lead_stock'), r.get('lead_stock_code'),
                r.get('lead_stock_pct_change'),
            )
            for r in items
            if r.get('theme_code') and r.get('trade_date')
        ]
        cur.executemany("""
            INSERT INTO dc_concept (
                theme_code, trade_date, name, pct_change, hot, sort, strength,
                z_t_num, main_change, lead_stock, lead_stock_code, lead_stock_pct_change
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (trade_date, theme_code) DO UPDATE SET
                name=EXCLUDED.name, pct_change=EXCLUDED.pct_change, hot=EXCLUDED.hot,
                sort=EXCLUDED.sort, strength=EXCLUDED.strength, z_t_num=EXCLUDED.z_t_num,
                main_change=EXCLUDED.main_change, lead_stock=EXCLUDED.lead_stock,
                lead_stock_code=EXCLUDED.lead_stock_code,
                lead_stock_pct_change=EXCLUDED.lead_stock_pct_change
        """, rows)
        total += len(rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_dc_concept_cons():
    """P0 东财题材成分：题材-股票映射。"""
    print("🧷 东财题材成分 (dc_concept_cons)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS dc_concept_cons (
            ts_code VARCHAR(20), trade_date VARCHAR(10), name VARCHAR(100),
            theme_code VARCHAR(20), industry_code VARCHAR(20), industry VARCHAR(100),
            reason TEXT, hot_num INTEGER,
            PRIMARY KEY (trade_date, theme_code, ts_code)
        )
    """)
    # 使用已入库题材代码；若没有则先取最新题材。
    cur.execute("SELECT DISTINCT theme_code, trade_date FROM dc_concept WHERE theme_code IS NOT NULL ORDER BY trade_date DESC LIMIT 300")
    concepts = [(row[0], row[1]) for row in cur.fetchall()]
    if not concepts:
        today = datetime.now().strftime('%Y%m%d')
        concepts = [(r.get('theme_code'), r.get('trade_date') or today) for r in call_tushare('dc_concept', trade_date=today) if r.get('theme_code')]

    force_refresh = os.environ.get('TUSHARE_DC_CONCEPT_CONS_FORCE_REFRESH', '').strip() in {'1', 'true', 'TRUE', 'yes', 'YES'}
    if not force_refresh and concepts:
        theme_codes = sorted({theme_code for theme_code, _ in concepts if theme_code})
        trade_dates = sorted({trade_date for _, trade_date in concepts if trade_date})
        cur.execute(
            """
            SELECT DISTINCT theme_code, trade_date
            FROM dc_concept_cons
            WHERE theme_code = ANY(%s) AND trade_date = ANY(%s)
            """,
            (theme_codes, trade_dates),
        )
        existing = {(row[0], row[1]) for row in cur.fetchall()}
        original_count = len(concepts)
        concepts = [
            (theme_code, trade_date)
            for theme_code, trade_date in concepts
            if (theme_code, trade_date) not in existing
        ]
        skipped = original_count - len(concepts)
        if skipped:
            print(f"   缓存命中: 跳过已同步题材 {skipped}/{original_count}")
    elif force_refresh:
        print("   强制刷新: 忽略 dc_concept_cons 已有缓存")

    total = 0
    completed = 0

    def fetch_concept_items(concept: tuple[str, str]) -> tuple[str, str, list]:
        theme_code, trade_date = concept
        items = call_tushare('dc_concept_cons', theme_code=theme_code, trade_date=trade_date)
        return theme_code, trade_date, items

    max_workers = min(MAX_WORKERS, len(concepts)) if concepts else 0
    if max_workers:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(fetch_concept_items, concept) for concept in concepts]
            iterator = as_completed(futures)
            for future in iterator:
                try:
                    theme_code, trade_date, items = future.result()
                except Exception as exc:
                    print(f"   ⚠️  dc_concept_cons 单题材拉取失败: {exc}")
                    completed += 1
                    continue
                rows = [
                    (
                        _sanitize_postgres_text(r.get('ts_code')),
                        _sanitize_postgres_text(r.get('trade_date') or trade_date),
                        _sanitize_postgres_text(r.get('name')),
                        _sanitize_postgres_text(r.get('theme_code') or theme_code),
                        _sanitize_postgres_text(r.get('industry_code')),
                        _sanitize_postgres_text(r.get('industry')),
                        _sanitize_postgres_text(r.get('reason')),
                        r.get('hot_num'),
                    )
                    for r in items
                    if r.get('ts_code')
                ]
                cur.executemany("""
                    INSERT INTO dc_concept_cons (
                        ts_code, trade_date, name, theme_code, industry_code, industry, reason, hot_num
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (trade_date, theme_code, ts_code) DO UPDATE SET
                        name=EXCLUDED.name, industry_code=EXCLUDED.industry_code,
                        industry=EXCLUDED.industry, reason=EXCLUDED.reason, hot_num=EXCLUDED.hot_num
                """, rows)
                total += len(rows)
                completed += 1
                if completed % 50 == 0 or completed == len(concepts):
                    print(f"   进度: {completed}/{len(concepts)}")
    else:
        print("   无需更新: dc_concept_cons 已覆盖当前题材列表")

    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {total}条")
    return total


def update_express():
    """P1 业绩快报：更新上市公司业绩快报数据。"""
    print("⚡ 业绩快报 (express)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS express (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            revenue NUMERIC, operate_profit NUMERIC, total_profit NUMERIC, n_income NUMERIC,
            total_assets NUMERIC, total_hldr_eqy_exc_min_int NUMERIC,
            diluted_eps NUMERIC, diluted_roe NUMERIC, yoy_net_profit NUMERIC,
            bps NUMERIC, yoy_sales NUMERIC, yoy_op NUMERIC, yoy_tp NUMERIC,
            yoy_dedu_np NUMERIC, yoy_eps NUMERIC, yoy_roe NUMERIC,
            growth_assets NUMERIC, yoy_equity NUMERIC, growth_bps NUMERIC,
            or_last_year NUMERIC, op_last_year NUMERIC, tp_last_year NUMERIC,
            np_last_year NUMERIC, eps_last_year NUMERIC, open_net_assets NUMERIC,
            open_bps NUMERIC, perf_summary TEXT, is_audit VARCHAR(10), remark TEXT,
            PRIMARY KEY (ts_code, ann_date, end_date)
        )
    """)
    last_date = _safe_get_last_date('express', 'ann_date', _default_extension_start(365))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('express', start_date=start, end_date=today)
    cols = [
        'ts_code', 'ann_date', 'end_date', 'revenue', 'operate_profit', 'total_profit', 'n_income',
        'total_assets', 'total_hldr_eqy_exc_min_int', 'diluted_eps', 'diluted_roe', 'yoy_net_profit',
        'bps', 'yoy_sales', 'yoy_op', 'yoy_tp', 'yoy_dedu_np', 'yoy_eps', 'yoy_roe', 'growth_assets',
        'yoy_equity', 'growth_bps', 'or_last_year', 'op_last_year', 'tp_last_year', 'np_last_year',
        'eps_last_year', 'open_net_assets', 'open_bps', 'perf_summary', 'is_audit', 'remark',
    ]
    rows = [tuple(r.get(col) for col in cols) for r in items if r.get('ts_code') and r.get('ann_date') and r.get('end_date')]
    cur.executemany(f"""
        INSERT INTO express ({', '.join(cols)})
        VALUES ({', '.join(['%s'] * len(cols))})
        ON CONFLICT (ts_code, ann_date, end_date) DO UPDATE SET
            revenue=EXCLUDED.revenue, operate_profit=EXCLUDED.operate_profit,
            total_profit=EXCLUDED.total_profit, n_income=EXCLUDED.n_income,
            total_assets=EXCLUDED.total_assets, total_hldr_eqy_exc_min_int=EXCLUDED.total_hldr_eqy_exc_min_int,
            diluted_eps=EXCLUDED.diluted_eps, diluted_roe=EXCLUDED.diluted_roe,
            yoy_net_profit=EXCLUDED.yoy_net_profit, bps=EXCLUDED.bps,
            yoy_sales=EXCLUDED.yoy_sales, yoy_op=EXCLUDED.yoy_op, yoy_tp=EXCLUDED.yoy_tp,
            yoy_dedu_np=EXCLUDED.yoy_dedu_np, yoy_eps=EXCLUDED.yoy_eps, yoy_roe=EXCLUDED.yoy_roe,
            growth_assets=EXCLUDED.growth_assets, yoy_equity=EXCLUDED.yoy_equity,
            growth_bps=EXCLUDED.growth_bps, or_last_year=EXCLUDED.or_last_year,
            op_last_year=EXCLUDED.op_last_year, tp_last_year=EXCLUDED.tp_last_year,
            np_last_year=EXCLUDED.np_last_year, eps_last_year=EXCLUDED.eps_last_year,
            open_net_assets=EXCLUDED.open_net_assets, open_bps=EXCLUDED.open_bps,
            perf_summary=EXCLUDED.perf_summary, is_audit=EXCLUDED.is_audit, remark=EXCLUDED.remark
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_fina_audit():
    """P1 财务审计意见：财报质量风险信号。"""
    print("🔍 财务审计意见 (fina_audit)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS fina_audit (
            ts_code VARCHAR(20), ann_date VARCHAR(10), end_date VARCHAR(10),
            audit_result VARCHAR(100), audit_fees NUMERIC, audit_agency VARCHAR(200), audit_sign TEXT,
            PRIMARY KEY (ts_code, end_date)
        )
    """)
    last_date = _safe_get_last_date('fina_audit', 'ann_date', _default_extension_start(365))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('fina_audit', start_date=start, end_date=today)
    rows = [
        (
            r.get('ts_code'), r.get('ann_date'), r.get('end_date'), r.get('audit_result'),
            r.get('audit_fees'), r.get('audit_agency'), r.get('audit_sign'),
        )
        for r in items
        if r.get('ts_code') and r.get('end_date')
    ]
    cur.executemany("""
        INSERT INTO fina_audit (ts_code, ann_date, end_date, audit_result, audit_fees, audit_agency, audit_sign)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (ts_code, end_date) DO UPDATE SET
            ann_date=EXCLUDED.ann_date, audit_result=EXCLUDED.audit_result,
            audit_fees=EXCLUDED.audit_fees, audit_agency=EXCLUDED.audit_agency,
            audit_sign=EXCLUDED.audit_sign
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_stock_company():
    """P1 上市公司信息：行业/地域/主营业务维表。"""
    print("🏢 上市公司基本信息 (stock_company)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_company (
            ts_code VARCHAR(20) PRIMARY KEY, exchange VARCHAR(20), chairman VARCHAR(100), manager VARCHAR(100), secretary VARCHAR(100),
            reg_capital NUMERIC, setup_date VARCHAR(10), province VARCHAR(50), city VARCHAR(50),
            introduction TEXT, website TEXT, email TEXT, office TEXT, employees INTEGER,
            main_business TEXT, business_scope TEXT
        )
    """)
    rows = []
    for exchange in ['SSE', 'SZSE', 'BSE']:
        items = call_tushare('stock_company', exchange=exchange)
        rows.extend([
            (
                r.get('ts_code'), r.get('exchange') or exchange,
                r.get('chairman'), r.get('manager'), r.get('secretary'), r.get('reg_capital'),
                r.get('setup_date'), r.get('province'), r.get('city'), r.get('introduction'),
                r.get('website'), r.get('email'), r.get('office'), r.get('employees'),
                r.get('main_business'), r.get('business_scope'),
            )
            for r in items
            if r.get('ts_code')
        ])
    cur.executemany("""
        INSERT INTO stock_company (
            ts_code, exchange, chairman, manager, secretary,
            reg_capital, setup_date, province, city, introduction, website, email, office, employees,
            main_business, business_scope
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (ts_code) DO UPDATE SET
            exchange=EXCLUDED.exchange,
            chairman=EXCLUDED.chairman, manager=EXCLUDED.manager, secretary=EXCLUDED.secretary,
            reg_capital=EXCLUDED.reg_capital, setup_date=EXCLUDED.setup_date,
            province=EXCLUDED.province, city=EXCLUDED.city, introduction=EXCLUDED.introduction,
            website=EXCLUDED.website, email=EXCLUDED.email, office=EXCLUDED.office,
            employees=EXCLUDED.employees, main_business=EXCLUDED.main_business,
            business_scope=EXCLUDED.business_scope
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_new_share():
    """P1 IPO 新股：新股/次新风险与事件监控。"""
    print("🆕 IPO新股上市 (new_share)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS new_share (
            ts_code VARCHAR(20), sub_code VARCHAR(20), name VARCHAR(100),
            ipo_date VARCHAR(10), issue_date VARCHAR(10), amount NUMERIC, market_amount NUMERIC,
            price NUMERIC, pe NUMERIC, limit_amount NUMERIC, funds NUMERIC, ballot NUMERIC,
            PRIMARY KEY (ts_code, ipo_date)
        )
    """)
    ensure_primary_key(cur, 'new_share', ['ts_code', 'ipo_date'])
    conn.commit()
    last_date = _safe_get_last_date('new_share', 'ipo_date', _default_extension_start(365))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('new_share', start_date=start, end_date=today)
    rows = [
        (
            r.get('ts_code'), r.get('sub_code'), r.get('name'), r.get('ipo_date'),
            r.get('issue_date'), r.get('amount'), r.get('market_amount'), r.get('price'),
            r.get('pe'), r.get('limit_amount'), r.get('funds'), r.get('ballot'),
        )
        for r in items
        if r.get('ts_code') and r.get('ipo_date')
    ]
    cur.executemany("""
        INSERT INTO new_share (
            ts_code, sub_code, name, ipo_date, issue_date, amount, market_amount,
            price, pe, limit_amount, funds, ballot
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (ts_code, ipo_date) DO UPDATE SET
            sub_code=EXCLUDED.sub_code, name=EXCLUDED.name, issue_date=EXCLUDED.issue_date,
            amount=EXCLUDED.amount, market_amount=EXCLUDED.market_amount, price=EXCLUDED.price,
            pe=EXCLUDED.pe, limit_amount=EXCLUDED.limit_amount, funds=EXCLUDED.funds,
            ballot=EXCLUDED.ballot
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_report_rc():
    """P1 券商盈利预测：机构预期/评级信号。"""
    print("📑 券商盈利预测 (report_rc)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS report_rc (
            ts_code VARCHAR(20), name VARCHAR(100), report_date VARCHAR(10), report_title TEXT,
            report_type VARCHAR(50), classify VARCHAR(50), org_name VARCHAR(200), author_name VARCHAR(100),
            quarter VARCHAR(20), op_rt NUMERIC, op_pr NUMERIC, tp NUMERIC, np NUMERIC,
            eps NUMERIC, pe NUMERIC, rd NUMERIC, roe NUMERIC, ev_ebitda NUMERIC,
            rating VARCHAR(50), max_price NUMERIC, min_price NUMERIC,
            PRIMARY KEY (ts_code, report_date, org_name, report_title)
        )
    """)
    last_date = _safe_get_last_date('report_rc', 'report_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('report_rc', start_date=start, end_date=today)
    cols = [
        'ts_code', 'name', 'report_date', 'report_title', 'report_type', 'classify', 'org_name',
        'author_name', 'quarter', 'op_rt', 'op_pr', 'tp', 'np', 'eps', 'pe', 'rd', 'roe',
        'ev_ebitda', 'rating', 'max_price', 'min_price',
    ]
    rows = [tuple(r.get(col) for col in cols) for r in items if r.get('ts_code') and r.get('report_date') and r.get('org_name') and r.get('report_title')]
    cur.executemany(f"""
        INSERT INTO report_rc ({', '.join(cols)})
        VALUES ({', '.join(['%s'] * len(cols))})
        ON CONFLICT (ts_code, report_date, org_name, report_title) DO UPDATE SET
            name=EXCLUDED.name, report_type=EXCLUDED.report_type, classify=EXCLUDED.classify,
            author_name=EXCLUDED.author_name, quarter=EXCLUDED.quarter, op_rt=EXCLUDED.op_rt,
            op_pr=EXCLUDED.op_pr, tp=EXCLUDED.tp, np=EXCLUDED.np, eps=EXCLUDED.eps,
            pe=EXCLUDED.pe, rd=EXCLUDED.rd, roe=EXCLUDED.roe, ev_ebitda=EXCLUDED.ev_ebitda,
            rating=EXCLUDED.rating, max_price=EXCLUDED.max_price, min_price=EXCLUDED.min_price
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


def update_research_report():
    """P1 券商研究报告：报告管线/情绪语料补充。"""
    print("📚 券商研究报告 (research_report)...")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        -- 已在 init_tables 中定义
        CREATE TABLE IF NOT EXISTS research_report (
            trade_date VARCHAR(10), title TEXT, report_type VARCHAR(50), author VARCHAR(100),
            name VARCHAR(100), ts_code VARCHAR(20), inst_csname VARCHAR(200), ind_name VARCHAR(100),
            url TEXT, abstr TEXT,
            PRIMARY KEY (trade_date, title, inst_csname)
        )
    """)
    last_date = _safe_get_last_date('research_report', 'trade_date', _default_extension_start(30))
    start = calc_increment_start(last_date)
    today = datetime.now().strftime('%Y%m%d')
    print(f"   增量: {start} ~ {today}")
    items = call_tushare('research_report', start_date=start, end_date=today)
    rows = [
        (
            r.get('trade_date'), r.get('title'), r.get('report_type'), r.get('author'),
            r.get('name'), r.get('ts_code'), r.get('inst_csname'), r.get('ind_name'),
            r.get('url'), r.get('abstr'),
        )
        for r in items
        if r.get('trade_date') and r.get('title') and r.get('inst_csname')
    ]
    cur.executemany("""
        INSERT INTO research_report (
            trade_date, title, report_type, author, name, ts_code, inst_csname, ind_name, url, abstr
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (trade_date, title, inst_csname) DO UPDATE SET
            report_type=EXCLUDED.report_type, author=EXCLUDED.author,
            name=EXCLUDED.name, ts_code=EXCLUDED.ts_code, ind_name=EXCLUDED.ind_name,
            url=EXCLUDED.url, abstr=EXCLUDED.abstr
    """, rows)
    conn.commit()
    cur.close()
    conn.close()
    print(f"   写入: {len(rows)}条")
    return len(rows)


P0_EXTENSION_UPDATERS = [
    update_suspend,
    update_hsgt_top10,
    update_hs_const,
    update_limit_list_ths,
    update_limit_step,
    update_index_classify,
    update_index_member_all,
    update_moneyflow_ind_ths,
    update_moneyflow_ind_dc,
    update_moneyflow_mkt_dc,
    update_dc_concept,
    update_dc_concept_cons,
]

P1_EXTENSION_UPDATERS = [
    update_ggt_top10,
    update_margin_secs,
    update_express,
    update_fina_audit,
    update_stock_company,
    update_new_share,
    update_report_rc,
    update_research_report,
]


def update_p0_p1_extensions():
    """统一执行 P0/P1 新增缺口数据源。单个接口失败不阻断主日更。"""
    print("=" * 60)
    print("🧱 P0/P1 Tushare 新数据源扩展更新")
    print("=" * 60)
    total = 0
    failed = []
    for updater in P0_EXTENSION_UPDATERS + P1_EXTENSION_UPDATERS:
        with timed_step(updater.__name__):
            try:
                total += int(updater() or 0)
            except Exception as exc:
                failed.append((updater.__name__, str(exc)))
                print(f"   ❌ {updater.__name__} 失败: {exc}")
    if failed:
        print("⚠️ P0/P1 扩展数据部分失败:")
        for name, error in failed:
            print(f"  - {name}: {error[:160]}")
    print(f"✅ P0/P1 扩展数据更新完成，写入/更新: {total}条")
    return total

def main(enable_enhanced: bool = False, full_refresh_basics: bool = False):
    t0 = time.time()
    today_str = datetime.now().strftime('%Y%m%d')
    weekday_names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    day_name = weekday_names[datetime.now().weekday()]

    print("="*60)
    print("📡 Tushare全面数据更新 v2")
    print(f"日期: {today_str} ({day_name})")
    print(f"并发配置: MAX_WORKERS={MAX_WORKERS}, CALL_INTERVAL={CALL_INTERVAL:.2f}s")
    print("="*60)

    # ── 非交易日检测 ──────────────────────────────────────────────
    if is_non_trade_day():
        print(f"\n⏭️  {today_str} ({day_name}) 为非交易日，跳过行情/特色/指数更新。")
        print("   仅执行基础数据更新（stock_basic / concept / concept_detail / ths_index）\n")

        with timed_step('init_tables'):
            init_tables()

        # 基础数据（不受交易日限制）
        with timed_step('update_stock_basic'):
            update_stock_basic()
        with timed_step('update_concept'):
            changed_concepts = update_concept()
        with timed_step('update_concept_detail'):
            update_concept_detail(changed_concepts, full_refresh=full_refresh_basics)
        with timed_step('update_ths_index'):
            update_ths_index()
        with timed_step('update_index_classify'):
            update_index_classify()
        with timed_step('update_index_member_all'):
            update_index_member_all()
        with timed_step('update_hs_const'):
            update_hs_const()
        with timed_step('update_stock_company'):
            update_stock_company()

        _write_crawler_status(
            'skipped',
            note=f'{today_str} ({day_name}) 非交易日，行情类数据正常为空；基础数据（含 concept_detail）已更新',
        )

        elapsed = time.time() - t0
        print("="*60)
        print(f"⏭️  非交易日更新完成! 耗时: {elapsed:.1f}s")
        print("="*60)
        print_openclaw_completion_summary(
            'skipped',
            f'{today_str} ({day_name}) 非交易日，行情类数据正常为空；基础数据已更新',
        )
        return

    # ── 交易日：正常全量更新 ───────────────────────────────────────
    with timed_step('init_tables'):
        init_tables()

    total_items = 0

    # ── 行情 ──
    with timed_step('update_daily'):
        update_daily()
    with timed_step('update_adj_factor'):
        update_adj_factor()
    with timed_step('update_daily_basic'):
        update_daily_basic()
    with timed_step('update_weekly'):
        update_weekly()
    with timed_step('update_realtime'):
        update_realtime()

    # ── 指数 ──
    with timed_step('update_index_daily'):
        update_index_daily()
    with timed_step('update_index_weight'):
        update_index_weight()

    # ── 基础 ──
    with timed_step('update_stock_basic'):
        update_stock_basic()
    with timed_step('update_concept'):
        changed_concepts = update_concept()
    with timed_step('update_ths_index'):
        update_ths_index()
    with timed_step('update_ths_daily'):
        update_ths_daily()
    with timed_step('update_concept_detail'):
        update_concept_detail(changed_concepts, full_refresh=full_refresh_basics)

    # ── 财务 ──
    configure_concurrency('regular')
    # update_fina_indicator()  # 跳过财务指标（全量太慢，本次忽略）
    with timed_step('update_income'):
        update_income()
    with timed_step('update_balancesheet'):
        update_balancesheet()
    with timed_step('update_cashflow'):
        update_cashflow()
    with timed_step('update_forecast'):
        update_forecast()
    with timed_step('update_disclosure_date'):
        update_disclosure_date()

    # ── 特色 ──
    configure_concurrency('regular')
    with timed_step('update_margin'):
        update_margin()
    if enable_enhanced:
        with timed_step('update_cyq_perf'):
            update_cyq_perf()
        with timed_step('update_cyq_chips'):
            update_cyq_chips()
        with timed_step('update_broker_recommend'):
            update_broker_recommend()
    else:
        print("⏭️  跳过 enhanced 特色数据（cyq_perf / cyq_chips / broker_recommend），由周任务负责")
    configure_concurrency('regular')
    with timed_step('update_moneyflow'):
        update_moneyflow()
    with timed_step('update_top_list'):
        update_top_list()
    with timed_step('update_block_trade'):
        update_block_trade()

    update_top_inst()       # 新增
    update_margin_summary() # 新增
    update_stock_moneyflow_hsgt() # 新增

    # ── P0/P1 缺口数据扩展 ──
    update_p0_p1_extensions()

    # ── 热股 / 回购 / 涨跌停 ──
    with timed_step('update_stock_dc_hot'):
        update_stock_dc_hot()
    with timed_step('update_stock_ths_hot'):
        update_stock_ths_hot()
    with timed_step('update_stock_repurchase'):
        update_stock_repurchase()
    with timed_step('update_stock_limit_list'):
        update_stock_limit_list()

    # ── 股本 ──
    if full_refresh_basics:
        with timed_step('update_share_float'):
            update_share_float()
        with timed_step('update_pledge_stat'):
            update_pledge_stat()
    else:
        print("⏭️  跳过股本全量/回填型任务（share_float / pledge_stat），由周任务负责")

    elapsed = time.time() - t0
    print("="*60)
    print(f"✅ 全部更新完成! 耗时: {elapsed:.1f}s ({elapsed/60:.1f}min)")
    print("="*60)

    # 验证状态
    print("\n📊 数据状态:")
    conn = get_db()
    cur = conn.cursor()
    checks = [
        ('stock_daily', 'trade_date'),
        ('stock_daily_basic', 'trade_date'),
        ('stock_moneyflow', 'trade_date'),
        ('moneyflow', 'trade_date'),
        ('margin', 'trade_date'),
        ('cyq_perf', 'trade_date'),
        ('cyq_chips', 'trade_date'),
        ('broker_recommend', 'month'),
        ('stock_realtime', 'trade_date'),
        ('stock_index_daily', 'trade_date'),
        ('income', 'end_date'),
        ('balancesheet', 'end_date'),
        ('cashflow', 'end_date'),
        ('forecast', 'ann_date'),
        ('disclosure_date', 'ann_date'),
        ('share_float', 'ann_date'),
        ('pledge_stat', 'end_date'),
        ('top_list', 'trade_date'),
        ('block_trade', 'trade_date'),
        ('stock_dc_hot', 'trade_date'),
        ('stock_ths_hot', 'trade_date'),
        ('stock_repurchase', 'ann_date'),
        ('stock_limit_list', 'trade_date'),
        ('concept_detail', 'id'),
        ('ths_index', 'ts_code'),
        ('ths_daily', 'trade_date'),
        ('index_weight', 'trade_date'),
        ('stock_suspend', 'suspend_date'),
        ('hsgt_top10', 'trade_date'),
        ('ggt_top10', 'trade_date'),
        ('hs_const', 'in_date'),
        ('margin_secs', 'trade_date'),
        ('limit_list_ths', 'trade_date'),
        ('limit_step', 'trade_date'),
        ('index_classify', 'index_code'),
        ('index_member_all', 'in_date'),
        ('ths_member', 'ts_code'),
        ('moneyflow_ind_ths', 'trade_date'),
        ('moneyflow_ind_dc', 'trade_date'),
        ('moneyflow_mkt_dc', 'trade_date'),
        ('dc_concept', 'trade_date'),
        ('dc_concept_cons', 'trade_date'),
        ('express', 'ann_date'),
        ('fina_audit', 'ann_date'),
        ('stock_company', 'ts_code'),
        ('new_share', 'ipo_date'),
        ('report_rc', 'report_date'),
        ('research_report', 'trade_date'),
    ]
    for tbl, col in checks:
        try:
            cur.execute(f"SELECT COUNT(*), MAX({col}) FROM {tbl}")
            cnt, mx = cur.fetchone()
            print(f"  {tbl}: {cnt} rows, max {col}={mx}")
        except Exception as e:
            conn.rollback()
            print(f"  {tbl}: ERROR {str(e)[:50]}")
    cur.close()
    conn.close()

    # 写入 crawler-status
    _write_crawler_status('success', note=f'{today_str} 交易日全量更新完成')
    print_openclaw_completion_summary('success', f'{today_str} 交易日全量更新完成')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Tushare 数据更新')
    parser.add_argument('--realtime', action='store_true', help='仅运行实时行情更新')
    parser.add_argument('--init', action='store_true', help='仅初始化表结构')
    parser.add_argument('--only', choices=['ths_member'], help='仅运行指定低频任务')
    parser.add_argument('--extensions-only', action='store_true', help='仅运行P0/P1新增数据源扩展更新')
    parser.add_argument('--enable-enhanced', action='store_true', help='启用周级 enhanced 特色数据（cyq_perf/cyq_chips/broker_recommend）')
    parser.add_argument('--full-refresh-basics', action='store_true', help='基础数据执行全量刷新（主要用于周任务）')
    parser.add_argument('--workers', type=int, default=DEFAULT_MAX_WORKERS, help='线程数，默认 regular 档位值 8')
    parser.add_argument(
        '--test-workers',
        type=str,
        help='benchmark 用的线程数组合，逗号分隔，例如 4,8,16,32'
    )
    args = parser.parse_args(sys.argv[1:])
    configure_concurrency(mode='regular', workers=args.workers)

    benchmark_results = None
    if args.test_workers:
        worker_values = [int(item.strip()) for item in args.test_workers.split(',') if item.strip()]
        benchmark_results = run_worker_benchmark(worker_values)
        print_benchmark_results(benchmark_results)
        sys.exit(0)

    if args.realtime:
        init_tables()
        update_realtime()
    elif args.init:
        init_tables()
    elif args.only == 'ths_member':
        init_tables()
        update_ths_member()
    elif args.extensions_only:
        init_tables()
        update_p0_p1_extensions()
    else:
        main(enable_enhanced=args.enable_enhanced, full_refresh_basics=args.full_refresh_basics)
