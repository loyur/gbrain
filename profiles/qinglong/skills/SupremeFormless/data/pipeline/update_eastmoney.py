#!/usr/bin/env python3
"""
东方财富K线数据获取 - 替代Tushare
API: https://push2his.eastmoney.com/api/qt/stock/kline/get
"""
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg
import requests

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

# 导入 SupremeFormless 公共配置
from skills.SupremeFormless.core.settings import get_db_url


logger = logging.getLogger(__name__)


def _get_today_end_date() -> str:
    """返回当天日期的 YYYYMMDD 格式（留空则 API 默认返回最新）。"""
    return datetime.now().strftime("%Y%m%d")


def get_klines(ts_code, days=120):
    """获取单只股票K线数据"""
    market = '1' if ts_code.endswith('.SH') else '0'
    stock_code = ts_code.split('.')[0]
    
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "secid": f"{market}.{stock_code}",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",  # 日K
        "fqt": "1",    # 前复权
        "end": _get_today_end_date(),
        "lmt": str(days),
    }
    
    try:
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()
        
        if data.get('data') and data['data'].get('klines'):
            return data['data']['klines']
    except Exception as e:
        print(f"Error {ts_code}: {e}")
    return []

def main():
    with psycopg.connect(get_db_url()) as conn:
        with conn.cursor() as cur:
            # 获取所有需要更新的股票
            cur.execute("SELECT DISTINCT ts_code FROM (SELECT ts_code FROM pool_recommend UNION ALL SELECT ts_code FROM pool_candidate) sub")
            stocks = [r[0] for r in cur.fetchall()]
            
            if not stocks:
                # 获取所有A股
                cur.execute("SELECT ts_code FROM stock_basic WHERE ts_code LIKE '%.SH' OR ts_code LIKE '%.SZ' LIMIT 100")
                stocks = [r[0] for r in cur.fetchall()]
            
            print(f"Updating {len(stocks)} stocks...")
            
            success = 0
            for ts_code in stocks:
                klines = get_klines(ts_code)
                
                if klines:
                    for k in klines:
                        fields = k.split(',')
                        date, open_p, close, high, low, vol = fields[0], fields[1], fields[2], fields[3], fields[4], fields[5]
                        try:
                            cur.execute("""
                                INSERT INTO stock_daily (ts_code, trade_date, open, high, low, close, vol)
                                VALUES (%s, %s, %s, %s, %s, %s, %s)
                                ON CONFLICT (ts_code, trade_date) DO UPDATE SET 
                                    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low, 
                                    close = EXCLUDED.close, vol = EXCLUDED.vol
                            """, (ts_code, date, float(open_p), float(high), float(low), float(close), float(vol)))
                        except Exception as exc:
                            logger.warning("保存东方财富 K 线失败 ts_code=%s date=%s: %s", ts_code, date, exc)
                    success += 1
                    print(f"✓ {ts_code}: {len(klines)}")
                
                time.sleep(0.2)  # 避免请求过快
            
            print(f"\nSuccess: {success}/{len(stocks)}")
            
            # 统计
            cur.execute("SELECT COUNT(DISTINCT ts_code), COUNT(*) FROM stock_daily")
            r = cur.fetchone()
            print(f"Total: {r[0]} stocks, {r[1]} records")

if __name__ == "__main__":
    main()
