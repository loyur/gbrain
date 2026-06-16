#!/usr/bin/env python3
"""
股票识别工具 - 从文本中识别股票代码和名称
通用模块，所有爬虫可调用
"""

import re
import psycopg
import logging
from typing import List, Dict

try:
    from skills.SupremeFormless.core.stock_identity import normalize_ts_code
    from skills.SupremeFormless.core.settings import get_db_url
except ModuleNotFoundError:  # pragma: no cover - script entrypoints may import common.*
    from common.stock_identity import normalize_ts_code
    from common.settings import get_db_url

logger = logging.getLogger(__name__)

# 股票名称缓存
_stock_cache = None


def load_stock_names() -> Dict[str, str]:
    """加载所有股票名称到缓存"""
    global _stock_cache
    if _stock_cache is not None:
        return _stock_cache
    
    _stock_cache = {}
    try:
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT ts_code, name FROM stock_basic WHERE name IS NOT NULL")
                for ts_code, name in cur.fetchall():
                    if name:
                        # 存储全称
                        clean_name = re.sub(r'^[*STXB（）()ＡＡ]+', '', name).strip()
                        _stock_cache[clean_name] = ts_code
                        
                        # 转换为简体存储
                        simple_name = clean_name.replace('Ａ', 'A').replace('Ｂ', 'B').replace('Ｃ', 'C')
                        if simple_name != clean_name:
                            _stock_cache[simple_name] = ts_code
                            
                        # 存储前2-4个字作为简称
                        for i in range(2, min(len(clean_name) + 1, 5)):
                            short = clean_name[:i]
                            if short not in _stock_cache:
                                _stock_cache[short] = ts_code
                            short_simple = short.replace('Ａ', 'A')
                            if short_simple != short and short_simple not in _stock_cache:
                                _stock_cache[short_simple] = ts_code
    except Exception as e:
        logger.error(f"加载股票名称失败: {e}")
    
    return _stock_cache


def parse_stock_codes(text: str) -> List[str]:
    """
    从文本中识别股票代码和名称。

    返回规范化后的 Tushare 代码列表，如 ['600519.SH', '000858.SZ']。
    """
    if not text:
        return []
    
    codes = set()
    
    # 1. 匹配股票代码 (6位数字)
    code_pattern = r'\b([036]\d{5}|8\d{5})\b'
    for code in re.findall(code_pattern, text):
        if code.startswith('6'):
            codes.add(f"{code}.SH")
        elif code.startswith(('0', '3')):
            codes.add(f"{code}.SZ")
        elif code.startswith('8'):
            codes.add(f"{code}.BJ")
    
    # 2. 匹配股票名称
    stock_names = load_stock_names()
    
    # 按名称长度降序排序（优先匹配长名称）
    sorted_names = sorted(stock_names.keys(), key=len, reverse=True)
    
    for name in sorted_names:
        if name in text:
            ts_code = stock_names[name]
            # 简单边界检查：名称在文本开头或前面是标点/数字/空格
            idx = text.find(name)
            if idx == 0:
                # 在开头，可以匹配
                codes.add(ts_code)
            else:
                # 检查前面是否是边界字符
                prev_char = text[idx - 1]
                if not '\u4e00' <= prev_char <= '\u9fa5':
                    # 前面不是汉字，可以匹配
                    codes.add(ts_code)
    
    normalized = [normalize_ts_code(code) for code in codes]
    return [code for code in normalized if code][:10]  # 最多返回10只


def test():
    """测试"""
    tests = [
        "外交部：第六轮中美经贸磋商将举行",
        "印度因霍尔木兹海峡关闭请求中国放宽尿素出口限制 外交部回应",
        "股票私募仓位刷新十周新高 百亿私募加仓最激进",
        "3月13日涨停分析",
    ]
    
    for text in tests:
        codes = parse_stock_codes(text)
        print(f"文本: {text[:30]}...")
        print(f"识别: {codes}")
        print()


if __name__ == "__main__":
    test()
