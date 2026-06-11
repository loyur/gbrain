#!/usr/bin/env python3
"""使用 signal.alarm 实现超时控制的 news_knowledge_extractor 入口"""
import signal
import sys

TIMEOUT = 1200  # 20分钟

def timeout_handler(signum, frame):
    print(f"[timeout] 已达到 {TIMEOUT}s 限制，保存进度退出。")
    sys.exit(0)

signal.signal(signal.SIGALRM, timeout_handler)
signal.alarm(TIMEOUT)

# 执行主脚本
exec(open('/Users/loyuruan/.hermes/scripts/news_knowledge_extractor.py').read())
