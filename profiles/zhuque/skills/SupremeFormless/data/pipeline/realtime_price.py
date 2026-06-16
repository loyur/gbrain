#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
实时行情模块 - 工作日 9:00-15:00 股票行情查询
数据来源：腾讯实时行情 API（Tushare daily 仅提供日终数据，故使用腾讯 API）
写入表：stock_realtime（ts_code, name, trade_date, latest_price, open_price,
                            high_price, low_price, prev_close, volume, amount, update_time）

用法：
  import realtime_price as rp
  rp.get_realtime_price(['000001.SZ', '600000.SH'])

  # 或直接运行
  python realtime_price.py
  python -m update_tushare --realtime   # 需要 update_tushare.py 支持 --realtime 参数
"""

import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, time as dtime
from pathlib import Path
from typing import Optional

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import get_db_url

# ── 禁用代理 ──────────────────────────────────────────────────────────────────
os.environ.pop('HTTP_PROXY', None)
os.environ.pop('HTTPS_PROXY', None)
os.environ.pop('http_proxy', None)
os.environ.pop('https_proxy', None)

# ── DB 配置（与 SupremeFormless 公共配置保持一致）────────────────────────────

logger = logging.getLogger(__name__)

# ── 腾讯实时行情 API ──────────────────────────────────────────────────────────
_TENCENT_Q_URL = 'http://qt.gtimg.cn/q='

# ── 内部字段映射（腾讯 qt.gtimg.cn 协议，index: name）──────────────────────────
# 0=指数类型, 1=股票名称, 3=当前价格, 4=昨收, 5=今开,
# 6=成交量(手), 7=外盘(外:主动买), 8=内盘(内:主动卖),
# 9=买入价, 10=卖出价, 11=买一量, 12=买一价,
# 22=涨停价, 23=跌停价, 30=证券代码,
# 31=涨跌额, 32=涨跌幅, 33=最高, 34=最低,
# 36=成交额, 37=换手率, 38=市盈率,
# 39=量比, 40=今最高, 41=今最低
_TDX_FIELDS = {
    'name':      1,
    'price':     3,
    'prev_close': 4,
    'open':      5,
    'volume':    6,   # 成交量：手
    'buy1':      9,
    'sell1':    10,
    'change':   31,
    'pct_chg':  32,
    'high':     33,
    'low':      34,
    'amount':   36,   # 成交额：万元 → 元
    'turnover': 37,  # 换手率 %
    'pe':       38,
    'vol_ratio': 39, # 量比
}


# ─────────────────────────────────────────────────────────────────────────────
#  交易时段判断
# ─────────────────────────────────────────────────────────────────────────────

def is_trading_time() -> bool:
    """判断当前是否为 A 股交易时段（工作日 9:00-15:00）
    
    规则：
      - 工作日（weekday 0-4）
      - 9:30 ≤ now < 15:00（含午间休市 11:30-13:00）
    """
    now = datetime.now()
    return (
        now.weekday() < 5          # 周一至周五
        and dtime(9, 30) <= now.time() <= dtime(14, 59, 59)
    )


def trading_time_msg() -> str:
    """返回当前交易状态描述"""
    now = datetime.now()
    weekday_names = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    day_name = weekday_names[now.weekday()]
    t = now.strftime('%H:%M:%S')
    if now.weekday() >= 5:
        return f"非交易时段（{day_name} {t}，周末休市）"
    if now.time() < dtime(9, 30):
        return f"非交易时段（{day_name} {t}，9:30 开市）"
    if now.time() >= dtime(15, 0):
        return f"非交易时段（{day_name} {t}，已收盘）"
    return f"交易时段（{day_name} {t}）"


# ─────────────────────────────────────────────────────────────────────────────
#  数据库
# ─────────────────────────────────────────────────────────────────────────────

@contextmanager
def get_db():
    import psycopg

    with psycopg.connect(get_db_url()) as conn:
        yield conn


# ─────────────────────────────────────────────────────────────────────────────
#  腾讯行情 API
# ─────────────────────────────────────────────────────────────────────────────

def _tencent_fetch(codes: list[str]) -> list[dict]:
    """调用腾讯实时行情 API，返回 dict 列表
    
    Args:
        codes: 形如 ['000001.SZ', '600000.SH'] 的股票代码列表
    Returns:
        [{ts_code, name, price, prev_close, open, volume, amount, high, low, change, pct_chg, ...}, ...]
    """
    if not codes:
        return []

    # 转换为腾讯格式: sz000001 / sh600000
    tdx_codes = []
    for c in codes:
        c = c.strip()
        if c.endswith('.SH'):
            tdx_codes.append('sh' + c[:-3])
        elif c.endswith('.SZ'):
            tdx_codes.append('sz' + c[:-3])
        elif c.endswith('.BJ'):
            tdx_codes.append('bj' + c[:-3])
        else:
            # 裸代码，推断交易所
            clean = c.replace('.', '')
            if clean.startswith(('6', '5', '9')):
                tdx_codes.append('sh' + clean)
            else:
                tdx_codes.append('sz' + clean)

    url = _TENCENT_Q_URL + ','.join(tdx_codes)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode('gbk', errors='replace')
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
        raise RuntimeError(f'腾讯行情API请求失败: {e}')

    results = []
    today_str = datetime.now().strftime('%Y-%m-%d')

    for line in raw.split('\n'):
        if '="' not in line:
            continue
        parts = line.split('="')
        if len(parts) < 2:
            continue
        # 腾讯格式: v_sz000001="..." → 提取 sz000001
        tdx_code = parts[0].replace('v_', '').strip()
        fields = parts[1].rstrip('";\n').split('~')
        if len(fields) <= _TDX_FIELDS['price']:
            continue

        # 还原 ts_code
        tdx_code_lower = tdx_code.lower()
        if tdx_code_lower.startswith('sh'):
            ts_code = tdx_code_lower[2:] + '.SH'
        elif tdx_code_lower.startswith('sz'):
            ts_code = tdx_code_lower[2:] + '.SZ'
        elif tdx_code_lower.startswith('bj'):
            ts_code = tdx_code_lower[2:] + '.BJ'
        else:
            ts_code = tdx_code_lower

        price_str = fields[_TDX_FIELDS['price']]
        if not price_str or price_str == '0' or price_str == '0.00':
            continue  # 跳过停牌/无数据

        try:
            row = {
                'ts_code':   ts_code,
                'name':      fields[_TDX_FIELDS['name']],
                'price':     float(fields[_TDX_FIELDS['price']]),
                'prev_close': float(fields[_TDX_FIELDS['prev_close']]),
                'open':      float(fields[_TDX_FIELDS['open']]),
                'high':      float(fields[_TDX_FIELDS['high']]),
                'low':       float(fields[_TDX_FIELDS['low']]),
                'volume':    int(float(fields[_TDX_FIELDS['volume']])),   # 手 → 股
                'amount':    float(fields[_TDX_FIELDS['amount']]) * 10000, # 万元 → 元
                'change':    float(fields[_TDX_FIELDS['change']]),
                'pct_chg':   float(fields[_TDX_FIELDS['pct_chg']]),
                'trade_date': today_str,
                'update_time': datetime.now(),
            }
        except (ValueError, IndexError):
            continue

        results.append(row)

    return results


# ─────────────────────────────────────────────────────────────────────────────
#  核心 API
# ─────────────────────────────────────────────────────────────────────────────

def get_realtime_price(ts_codes: list[str]) -> dict:
    """获取股票实时行情（主入口）
    
    工作日 9:00-15:00 之外的时间直接返回提示，不调用外部 API。
    
    Args:
        ts_codes: 形如 ['000001.SZ', '600000.SH'] 的股票代码列表
    Returns:
        {
            'status': 'ok' | 'non_trading_hours' | 'error',
            'trading_time': bool,
            'time_msg': str,
            'data': {ts_code: {...}},   # status=='ok' 时有
            'error': str,               # status=='error' 时有
            'not_found': [ts_code, ...], # 部分股票找不到时
            'count': int,
        }
    """
    result = {
        'status': 'ok',
        'trading_time': is_trading_time(),
        'time_msg': trading_time_msg(),
        'data': {},
        'not_found': [],
        'count': 0,
    }

    if not result['trading_time']:
        result['status'] = 'non_trading_hours'
        return result

    if not ts_codes:
        result['status'] = 'error'
        result['error'] = 'ts_codes 不能为空'
        return result

    # 每批 200 只，批量查询
    batch_size = 200
    all_rows = []
    errors = []

    for i in range(0, len(ts_codes), batch_size):
        batch = ts_codes[i:i + batch_size]
        try:
            rows = _tencent_fetch(batch)
            all_rows.extend(rows)
        except RuntimeError as e:
            errors.append(str(e))

    if errors:
        result['status'] = 'error'
        result['error'] = ' | '.join(errors)
        return result

    found_codes = set()
    for row in all_rows:
        ts = row['ts_code']
        found_codes.add(ts)
        result['data'][ts] = row

    result['not_found'] = [c for c in ts_codes if c not in found_codes]
    result['count'] = len(result['data'])

    return result


def save_to_db(rows: list[dict]) -> int:
    """将实时行情数据写入 stock_realtime 表（upsert）
    
    Args:
        rows: _tencent_fetch 返回的 dict 列表
    Returns:
        写入行数
    """
    if not rows:
        return 0

    import psycopg

    written = 0
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            for row in rows:
                try:
                    cur.execute("""
                        INSERT INTO stock_realtime
                            (ts_code, name, trade_date, latest_price, open_price,
                             high_price, low_price, prev_close, volume, amount, update_time)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (ts_code)
                        DO UPDATE SET
                            name          = EXCLUDED.name,
                            trade_date    = EXCLUDED.trade_date,
                            latest_price  = EXCLUDED.latest_price,
                            open_price    = EXCLUDED.open_price,
                            high_price    = EXCLUDED.high_price,
                            low_price     = EXCLUDED.low_price,
                            prev_close    = EXCLUDED.prev_close,
                            volume        = EXCLUDED.volume,
                            amount        = EXCLUDED.amount,
                            update_time   = EXCLUDED.update_time
                    """, (
                        row['ts_code'], row['name'], row['trade_date'],
                        row['price'], row['open'], row['high'], row['low'],
                        row['prev_close'], row['volume'], row['amount'],
                        row['update_time'],
                    ))
                    written += 1
                except Exception as exc:
                    logger.warning("保存实时行情失败 ts_code=%s: %s", row.get('ts_code'), exc)
    return written


# ─────────────────────────────────────────────────────────────────────────────
#  CLI 入口
# ─────────────────────────────────────────────────────────────────────────────

def main():
    """演示：获取并打印指定股票的实时行情"""
    # 默认演示股票池
    default_stocks = [
        '000001.SZ', '600000.SH', '600519.SH', '000002.SZ',
        '000858.SZ', '600036.SH', '601318.SH', '000333.SZ',
    ]

    stocks = sys.argv[1:] if len(sys.argv) > 1 else default_stocks

    print(f"\n{'='*60}")
    print("⚡ 实时行情查询")
    print(f"{'='*60}")
    print(f"查询股票: {stocks}")
    print(f"交易状态: {trading_time_msg()}")
    print(f"{'='*60}")

    if not is_trading_time():
        print("\n⏳ 非交易时段，退出。")
        print("提示：工作日 9:30-15:00 才可以获取实时行情。")
        sys.exit(0)

    result = get_realtime_price(stocks)

    if result['status'] == 'error':
        print(f"\n❌ 查询失败: {result['error']}")
        sys.exit(1)

    print(f"\n查询到 {result['count']} 只股票的行情：\n")
    print(f"{'代码':<12} {'名称':<8} {'现价':>8} {'涨跌额':>8} {'涨跌幅':>8} {'今开':>8} {'最高':>8} {'最低':>8} {'成交量(手)':>12} {'更新时间'}")
    print('-' * 100)

    for ts_code, row in sorted(result['data'].items()):
        print(
            f"{ts_code:<12} {row['name']:<8} "
            f"{row['price']:>8.2f} {row['change']:>8.2f} {row['pct_chg']:>7.2f}% "
            f"{row['open']:>8.2f} {row['high']:>8.2f} {row['low']:>8.2f} "
            f"{row['volume']:>12,} "
            f"{row['update_time'].strftime('%H:%M:%S')}"
        )

    if result['not_found']:
        print(f"\n⚠️ 未找到: {result['not_found']}")

    # 写入数据库
    rows = list(result['data'].values())
    written = save_to_db(rows)
    print(f"\n📝 已写入 stock_realtime 表: {written} 条")
    print(f"{'='*60}\n")


if __name__ == '__main__':
    main()
