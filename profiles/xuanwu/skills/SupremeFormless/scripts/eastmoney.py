#!/usr/bin/env python3
"""
东方财富数据查询 - 整合进 SupremeFormless
"""
import os
import sys
import subprocess

API_KEY = os.environ.get("EASTMONEY_API_KEY", "")
if not API_KEY:
    raise RuntimeError("EASTMONEY_API_KEY is required; set it in the environment or local .env")

def query_financial_data(query: str):
    """查询金融数据"""
    result = subprocess.run([
        'python3', 
        '/Users/loyuruan/.hermes/workspace/skills/eastmoney-financial-data/scripts/query.py',
        query
    ], capture_output=True, text=True, env={**os.environ, 'EASTMONEY_API_KEY': API_KEY, 'EASTMONEY_APIKEY': API_KEY})
    return result.stdout

def search_news(query: str):
    """搜索资讯"""
    result = subprocess.run([
        'python3', 
        '/Users/loyuruan/.hermes/workspace/skills/eastmoney-financial-search/scripts/search.py',
        query
    ], capture_output=True, text=True, env={**os.environ, 'EASTMONEY_API_KEY': API_KEY, 'EASTMONEY_APIKEY': API_KEY})
    return result.stdout

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("使用: python eastmoney.py [data|search] <查询内容>")
        sys.exit(1)
    
    mode = sys.argv[1]
    query = ' '.join(sys.argv[2:]) if len(sys.argv) > 2 else 'A股'
    
    if mode == 'data':
        print(query_financial_data(query))
    elif mode == 'search':
        print(search_news(query))
    else:
        print(f"未知模式: {mode}")
