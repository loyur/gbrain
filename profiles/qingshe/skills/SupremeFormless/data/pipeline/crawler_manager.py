"""sf.data_pipeline.crawler_manager — 爬虫统一调度器。

负责注册、发现并执行各类爬虫。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional, Type

from skills.SupremeFormless.core.framework.base_crawler import BaseCrawler
from skills.SupremeFormless.core.framework.models import CrawlerResult

logger = logging.getLogger(__name__)


class CrawlerManager:
    """管理并执行所有爬虫的管理器。"""

    def __init__(self):
        self._crawlers: Dict[str, Type[Any]] = {}

    def register(self, name: str, crawler_cls: Type[Any]):
        """注册一个爬虫类。"""
        self._crawlers[name] = crawler_cls
        logger.debug("Registered crawler: %s", name)

    def get_crawler(self, name: str, **kwargs) -> Optional[Any]:
        """获取并实例化指定的爬虫。"""
        crawler_cls = self._crawlers.get(name)
        if not crawler_cls:
            logger.error("Crawler not found: %s", name)
            return None
        return crawler_cls(**kwargs)

    def _normalize_result(self, name: str, raw_result: Any, duration_sec: float) -> CrawlerResult:
        if isinstance(raw_result, CrawlerResult):
            raw_result.duration_sec = duration_sec
            raw_result.source_name = name
            return raw_result

        if isinstance(raw_result, dict):
            return CrawlerResult(
                status=str(raw_result.get("status", "error")),
                items_crawled=int(raw_result.get("items_crawled", 0) or 0),
                error=raw_result.get("error"),
                source_name=name,
                duration_sec=duration_sec,
            )

        if raw_result is None:
            return CrawlerResult(
                status="error",
                error=f"Crawler {name} returned None",
                source_name=name,
                duration_sec=duration_sec,
            )

        return CrawlerResult(
            status="error",
            error=f"Crawler {name} returned unsupported result type: {type(raw_result).__name__}",
            source_name=name,
            duration_sec=duration_sec,
        )

    def run_crawler(self, name: str, **kwargs) -> CrawlerResult:
        """执行指定的爬虫。"""
        crawler = self.get_crawler(name, **kwargs)
        if not crawler:
            return CrawlerResult(status="error", error=f"Crawler {name} not found", source_name=name)

        start_time = time.time()
        try:
            raw_result = crawler.run()
            return self._normalize_result(name, raw_result, time.time() - start_time)
        except Exception as e:
            logger.exception("Crawler %s failed with exception", name)
            return CrawlerResult(
                status="error",
                error=str(e),
                source_name=name,
                duration_sec=time.time() - start_time
            )

    def run_all(self, **kwargs) -> List[CrawlerResult]:
        """按序执行所有注册的爬虫。"""
        results = []
        for name in self._crawlers:
            logger.info("Starting crawler: %s", name)
            results.append(self.run_crawler(name, **kwargs))
        return results

    def list_crawlers(self) -> List[str]:
        """返回所有已注册的爬虫名称。"""
        return list(self._crawlers.keys())

    async def run_crawl4ai_fallback(
        self,
        url: str,
        extract_func: Optional[Callable[[Dict[str, Any]], Coroutine[Any, Any, Optional[Any]]]] = None,
        selectors: Optional[Dict[str, str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """通用 crawl4ai fallback 方法。

        当 HTTP 请求失败（超时/403/返回空内容）时，
        自动切换到 crawl4ai 浏览器渲染模式重新抓取。

        Args:
            url: 目标 URL
            extract_func: 可选的数据提取函数（async），接收 fetch 结果字典，返回提取后的数据
            selectors: 可选的 CSS 选择器字典

        Returns:
            抓取结果字典，失败返回 None
        """
        try:
            from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import Crawl4AICrawler
        except Exception as exc:
            logger.warning("crawl4ai fallback 不可用: %s", exc)
            return None

        try:
            crawler = Crawl4AICrawler()
            result = await crawler._fetch_page_sync(url, selectors=selectors)
            if extract_func and result:
                return await extract_func(result)
            return result
        except Exception as exc:
            logger.warning("crawl4ai fallback 失败 for %s: %s", url, exc)
            return None

    async def run_scrapling_fallback(
        self,
        url: str,
        extract_func: Optional[Callable[[Dict[str, Any]], Coroutine[Any, Any, Optional[Any]]]] = None,
        selectors: Optional[Dict[str, Any]] = None,
        *,
        backend: str = "static",
        adaptive: bool = False,
        adaptive_domain: Optional[str] = None,
        wait_selector: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        solve_cloudflare: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """可选 Scrapling fallback。

        Scrapling 通过 `SCRAPLING_PYTHON` 指向的外部 Python 环境运行，避免
        其 lxml/Playwright 依赖影响当前 Crawl4AI 主链路。未配置时返回 None。
        """
        try:
            from skills.SupremeFormless.data.crawlers.scrapling_adapter import fetch_with_scrapling
        except Exception as exc:
            logger.warning("scrapling fallback 不可用: %s", exc)
            return None

        try:
            result = await asyncio.to_thread(
                fetch_with_scrapling,
                url,
                selectors=selectors,
                backend=backend,
                adaptive=adaptive,
                adaptive_domain=adaptive_domain,
                wait_selector=wait_selector,
                timeout_seconds=timeout_seconds,
                solve_cloudflare=solve_cloudflare,
            )
        except Exception as exc:
            logger.warning("scrapling fallback 失败 for %s: %s", url, exc)
            return None
        if extract_func and result:
            return await extract_func(result)
        return result


# 全局单例
manager = CrawlerManager()


def bootstrap_manager():
    """预加载所有已知爬虫。"""
    from skills.SupremeFormless.data.crawlers.jiuyan_crawler import JiuYanCrawler
    from skills.SupremeFormless.data.crawlers.sina_finance_news_crawler import SinaFinanceNewsCrawler
    from skills.SupremeFormless.data.crawlers.zsxq_cli_crawler import run_configured_groups

    class ZsxqCLICrawler:
        def run(self):
            return run_configured_groups()

    try:
        from skills.SupremeFormless.data.crawlers.crawl4ai_crawler import Crawl4AICrawler
    except Exception as exc:
        logger.warning("Skip crawl4ai crawler registration: %s", exc)
    else:
        manager.register("crawl4ai", Crawl4AICrawler)

    manager.register("jiuyan", JiuYanCrawler)
    manager.register("jiuyan_http", JiuYanCrawler)
    try:
        from skills.SupremeFormless.data.crawlers.jiuyan_crawl4ai_crawler import JiuYanCrawl4AICrawler
    except Exception as exc:
        logger.warning("Skip jiuyan crawl4ai crawler registration; HTTP path remains default: %s", exc)
    else:
        manager.register("jiuyan_crawl4ai", JiuYanCrawl4AICrawler)
    manager.register("sina_finance", SinaFinanceNewsCrawler)
    manager.register("zsxq_cli", ZsxqCLICrawler)

    # 研报爬虫
    try:
        from skills.SupremeFormless.data.crawlers.eastmoney_report_crawler import EastMoneyReportCrawler
        manager.register("eastmoney_report", EastMoneyReportCrawler)
    except Exception as exc:
        logger.warning("Skip eastmoney_report crawler registration: %s", exc)
    try:
        from skills.SupremeFormless.data.crawlers.iwencai_crawler import IwencaiCrawler
        manager.register("iwencai", IwencaiCrawler)
    except Exception as exc:
        logger.warning("Skip iwencai crawler registration: %s", exc)

    return manager
