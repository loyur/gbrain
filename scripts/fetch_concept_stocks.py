#!/usr/bin/env python3
"""Fetch tushare concept member stocks. Args: concept_code"""
import tushare as ts, json, sys, os

with open(os.path.expanduser("~/.hermes/.env")) as f:
    for l in f:
        if l.startswith("TUSHARE_TOKEN"):
            ts.set_token(l.split("=")[1].strip())
            break

pro = ts.pro_api()
code = sys.argv[1]
try:
    df = pro.ths_member(ts_code=code)
    stocks = [{"code": r["con_code"], "name": r["con_name"]} for _, r in df.iterrows()]
    print(json.dumps(stocks, ensure_ascii=False))
except Exception as e:
    print(json.dumps({"error": str(e)}))
