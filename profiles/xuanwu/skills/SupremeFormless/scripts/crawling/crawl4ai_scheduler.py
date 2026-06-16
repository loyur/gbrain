#!/usr/bin/env python3
"""crawl4ai 爬虫定时任务。

说明:
- 替代历史 scrapling_scheduler.py 的浏览器抓取职责
- eastmoney / xueqiu / ths 使用 crawl4ai 抓取列表页
- zsxq 继续沿用既有 Browser Relay 入口
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

SCRIPT_DIR = Path(__file__).resolve().parent
DXWX_ROOT = SCRIPT_DIR.parents[1]
WORKSPACE_ROOT = DXWX_ROOT.parent

sys.path.insert(0, str(SCRIPT_DIR))
sys.path.insert(0, str(DXWX_ROOT))
sys.path.insert(0, str(WORKSPACE_ROOT))
os.chdir(str(SCRIPT_DIR))

from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import Crawl4AICrawler

# Deprecated: this scheduler is not invoked by any cron job. run_all.sh calls
# individual crawlers directly. Kept as reference; zsxq_browser.py was removed.
try:
    from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status
except ImportError:
    update_crawler_status = None  # type: ignore[assignment]

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DEFAULT_SOURCES = ["xueqiu", "ths", "zsxq"]

_SOURCE_KEY_MAP = {
    "xueqiu": "xueqiu_sentiment",
    "ths": "ths_crawler",
    "zsxq": "zsxq_knowledge",
}


def _load_zsxq_browser_main():
    # zsxq_browser.py was removed during SupremeFormless migration.
    # Use zsxq_cli_crawler.py (invoked by run_all.sh) instead.
    raise RuntimeError(
        "zsxq_browser.py was removed. Use zsxq_cli_crawler.py (called by run_all.sh) for zsxq crawling."
    )


def _run_zsxq_browser() -> Dict[str, Dict[str, Any]]:
    os.environ.setdefault("OPENCLAW_WORKSPACE", WORKSPACE_ROOT)
    if not os.environ.get("ZSXQ_CDP_URL") and not os.environ.get("CDP_URL"):
        os.environ["ZSXQ_CDP_URL"] = "http://127.0.0.1:9222/json/version"

    zsxq_main = _load_zsxq_browser_main()
    try:
        results = zsxq_main() or {}
    except SystemExit as exc:
        raise RuntimeError(f"zsxq_browser 退出码异常: {exc.code}") from exc

    if not isinstance(results, dict):
        raise RuntimeError(f"zsxq_browser 返回格式异常: {type(results)}")
    return results


def _summarize_zsxq(results: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    summary = {"fetched": 0, "saved": 0, "updated": 0, "skipped": 0, "failed": 0}
    for item in results.values():
        if not isinstance(item, dict):
            continue
        for key in summary:
            summary[key] += int(item.get(key, 0) or 0)
    return summary


def run_scheduler(limit_per_source: int = 20) -> Dict[str, Any]:
    logger.info("=" * 50)
    logger.info("开始 crawl4ai 爬虫任务 - %s", datetime.now())
    logger.info("=" * 50)

    try:
        sources = list(DEFAULT_SOURCES)
        logger.info("计划抓取来源: %s", sources)

        crawler = Crawl4AICrawler()
        browser_sources = [source for source in sources if source != "zsxq"]
        result = crawler.run(sources=browser_sources, limit_per_source=limit_per_source)
        result["sources"] = sources

        for source in browser_sources:
            status_key = _SOURCE_KEY_MAP.get(source)
            if not status_key:
                continue
            source_stat = (result.get("source_stats") or {}).get(source, {})
            items = source_stat.get("saved", 0) or source_stat.get("fetched", 0) or 0
            source_error = source_stat.get("error")
            if source_error:
                update_crawler_status(
                    status_key,
                    "error",
                    items_crawled=items,
                    error=str(source_error),
                    note=f"crawl4ai {source} 执行失败",
                )
            else:
                update_crawler_status(
                    status_key,
                    "success" if items > 0 else "empty",
                    items_crawled=items,
                    note=f"crawl4ai {source} 完成",
                )

        if "zsxq" in sources:
            logger.info("开始执行 zsxq Browser Relay 抓取")
            try:
                zsxq_results = _run_zsxq_browser()
                zsxq_summary = _summarize_zsxq(zsxq_results)
                result["zsxq"] = zsxq_results
                result.setdefault("source_stats", {})["zsxq"] = zsxq_summary
                result["total"] = int(result.get("total", 0) or 0) + zsxq_summary["fetched"]
                result["saved"] = int(result.get("saved", 0) or 0) + zsxq_summary["saved"]

                update_crawler_status(
                    "zsxq_knowledge",
                    "success" if zsxq_summary["saved"] > 0 else "empty",
                    items_crawled=zsxq_summary["saved"],
                    note=(
                        f"zsxq Browser Relay 完成: fetched={zsxq_summary['fetched']} "
                        f"saved={zsxq_summary['saved']}"
                    ),
                )
                logger.info(
                    "zsxq 汇总: fetched=%s saved=%s updated=%s skipped=%s failed=%s",
                    zsxq_summary["fetched"],
                    zsxq_summary["saved"],
                    zsxq_summary["updated"],
                    zsxq_summary["skipped"],
                    zsxq_summary["failed"],
                )
            except Exception as exc:
                update_crawler_status(
                    "zsxq_knowledge",
                    "error",
                    error=str(exc),
                    note="zsxq Browser Relay 执行失败",
                )
                logger.error("zsxq Browser Relay 失败: %s", exc)
                result.setdefault("source_stats", {})["zsxq"] = {"fetched": 0, "saved": 0, "error": str(exc)}

        logger.info("任务完成:")
        logger.info("  - 获取新闻: %s 条", result.get("total", 0))
        logger.info("  - 保存成功: %s 条", result.get("saved", 0))

        if result.get("news"):
            logger.info("  - 示例新闻:")
            for news in result["news"][:3]:
                logger.info("    * %s", news.get("title", "N/A")[:60])
                logger.info("      股票: %s", news.get("stock_codes", []))

        return result

    except Exception as exc:
        logger.error("任务执行失败: %s", exc)
        import traceback

        traceback.print_exc()
        for source in DEFAULT_SOURCES:
            status_key = _SOURCE_KEY_MAP.get(source)
            if status_key:
                update_crawler_status(
                    status_key,
                    "error",
                    error=str(exc),
                    note=f"crawl4ai_scheduler 整体失败: {exc}",
                )
        return {"total": 0, "saved": 0, "error": str(exc)}


if __name__ == "__main__":
    result = run_scheduler()
    print(f"\n执行结果: {result}")
