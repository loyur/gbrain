#!/usr/bin/env python3
"""东方财富新闻入口：抓取东方视点等 EastMoney 内容页列表。"""
from __future__ import annotations

import json

from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import Crawl4AICrawler


def main() -> int:
    crawler = Crawl4AICrawler()
    result = crawler.run(sources=["eastmoney"], limit_per_source=20)
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
