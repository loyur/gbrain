#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""i问财研报数据爬虫。

基于 pywencai 包，查询 i问财平台的个股研报数据，
写入 news_data 表，source='iwencai'。

用法：
  python -m sf.data_sources.iwencai_crawler --days 3 --max-pages 3 --page-size 50
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Optional

import pandas as pd
import psycopg

from skills.SupremeFormless.core.framework.base_crawler import BaseCrawler, CST
from skills.SupremeFormless.core.framework.models import CrawlerResult, NewsItem
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_items
from skills.SupremeFormless.data.crawlers.postgres_text import remove_nul_bytes, sanitize_postgres_text

logger = logging.getLogger(__name__)

# 列名中带日期范围后缀，如 "最新报告日期[20260404-20260505]"
_COL_SUFFIX_RE = re.compile(r"\[(\d{8})-(\d{8})\].*$")


class IwencaiCrawler(BaseCrawler):
    """抓取 i问财 个股研报数据并写入 news_data。"""

    def __init__(
        self,
        days: int = 3,
        max_pages: int = 3,
        page_size: int = 50,
        **kwargs,
    ):
        super().__init__(source_name="iwencai", **kwargs)
        self.days = max(1, days)
        self.max_pages = max(1, max_pages)
        self.page_size = max(1, min(page_size, 100))

    # ── 日期工具 ────────────────────────────────────────────

    def _date_range(self) -> list[str]:
        end = datetime.now(CST).date()
        return [(end - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(self.days)]

    # ── 列名匹配 ────────────────────────────────────────────

    @staticmethod
    def _build_col_map(columns: list[str]) -> dict[str, str]:
        """映射：标准化列名 → 实际列名（去除日期后缀匹配）。"""
        col_map: dict[str, str] = {}
        for col in columns:
            col_clean = _COL_SUFFIX_RE.sub("", col)  # 去掉 [yyyymmdd-yyyymmdd] 后缀
            if "股票代码" in col:
                col_map.setdefault("股票代码", col)
            elif "股票简称" in col:
                col_map.setdefault("股票简称", col)
            elif "最新价" in col and "涨跌幅" not in col:
                col_map.setdefault("最新价", col)
            elif "涨跌幅" in col:
                col_map.setdefault("最新涨跌幅", col)
            elif "报告日期" in col:
                col_map.setdefault("最新报告日期", col)
            elif "研报标题" in col:
                col_map.setdefault("研报标题", col)
            elif "原始评级" in col:
                col_map.setdefault("最新研究机构原始评级", col)
            elif "同花顺评级" in col and "上次" not in col:
                col_map.setdefault("最新同花顺评级", col)
            elif "上次同花顺评级" in col:
                col_map.setdefault("上次同花顺评级", col)
            elif "评级调整方向" in col:
                col_map.setdefault("评级调整方向", col)
            elif "目标价" in col:
                col_map.setdefault("研报目标价", col)
            elif "机构简称" in col:
                col_map.setdefault("研究机构简称", col)
            elif "机构名称" in col:
                col_map.setdefault("研究机构名称", col)
            elif "研究员" in col:
                col_map.setdefault("研究员姓名", col)
            elif "研报" in col and "标题" not in col and "日期" not in col and "评级" not in col and "目标价" not in col:
                col_map.setdefault("研报链接", col)
        return col_map

    # ── 查询 ────────────────────────────────────────────────

    def _fetch_reports(self) -> Optional[pd.DataFrame]:
        """查询 i问财研报（单次查询，不限制日期）。

        pywencai 不支持日期过滤查询，返回的数据列名自带日期区间
        （如 [20260404-20260505]），我们在解析时按 days 参数过滤。
        """
        import pywencai

        try:
            df = pywencai.get(query="研报", perpage=self.page_size, query_type="stock")
            if df is None or (hasattr(df, "empty") and df.empty):
                return None
            return df
        except Exception as exc:
            logger.warning("iwencai query failed: %s", exc)
            return None

    # ── 解析 ────────────────────────────────────────────────

    @staticmethod
    def _parse_title(raw: Any) -> tuple[str, str, Optional[datetime]]:
        """解析研报标题（可能为 dict），返回 (title, url, publish_time)。"""
        if isinstance(raw, dict):
            title = str(raw.get("PageRawTitle", "") or raw.get("title", "")).strip()
            url = str(raw.get("URL", "") or raw.get("url", "")).strip()
            ts = raw.get("PublishTime") or raw.get("publish_time")
            pub_time = None
            if ts:
                try:
                    pub_time = datetime.fromtimestamp(int(ts), tz=CST)
                except (OSError, ValueError, TypeError):
                    pass
            return title, url, pub_time
        if isinstance(raw, str):
            return raw.strip(), "", None
        return "", "", None

    @staticmethod
    def _parse_report_date(col_name: str, row: pd.Series) -> Optional[datetime]:
        """从列名或行值中解析报告日期。"""
        m = _COL_SUFFIX_RE.search(col_name)
        if m:
            try:
                return datetime.strptime(m.group(2), "%Y%m%d").replace(tzinfo=CST)
            except ValueError:
                pass

        val = row.get(col_name)
        if val is not None:
            if isinstance(val, (int, float)):
                try:
                    return datetime.fromtimestamp(int(val), tz=CST)
                except (OSError, ValueError):
                    pass
            val_str = str(val).strip()
            for fmt in ("%Y-%m-%d", "%Y%m%d"):
                try:
                    return datetime.strptime(val_str, fmt).replace(tzinfo=CST)
                except ValueError:
                    continue
        return datetime.now(CST)

    def to_news_item(self, row: pd.Series, col_map: dict[str, str]) -> Optional[NewsItem]:
        stock_code = str(row.get(col_map.get("股票代码", ""), "")).strip()
        stock_name = str(row.get(col_map.get("股票简称", ""), "")).strip()
        if not stock_code:
            return None

        title, report_url, report_pub_time = self._parse_title(
            row.get(col_map.get("研报标题", ""))
        )
        if not title:
            return None

        # 确定 ts_code
        if "." not in stock_code:
            if stock_code.startswith(("6", "9")):
                ts_code = f"{stock_code}.SH"
            elif stock_code.startswith("8"):
                ts_code = f"{stock_code}.BJ"
            else:
                ts_code = f"{stock_code}.SZ"
        else:
            ts_code = stock_code

        # 日期
        date_col = col_map.get("最新报告日期", "")
        pub_date = self._parse_report_date(date_col, row) if date_col else datetime.now(CST)
        if report_pub_time:
            pub_date = report_pub_time

        # 评级
        rating = str(row.get(col_map.get("最新同花顺评级", ""), "")).strip()
        original_rating = str(row.get(col_map.get("最新研究机构原始评级", ""), "")).strip()
        rating_adjust = str(row.get(col_map.get("评级调整方向", ""), "")).strip()
        target_price = row.get(col_map.get("研报目标价", ""), None)

        # 机构 & 研究员
        org_name = str(row.get(col_map.get("研究机构名称", ""), "")).strip()
        org_short = str(row.get(col_map.get("研究机构简称", ""), "")).strip()
        researcher = str(row.get(col_map.get("研究员姓名", ""), "")).strip()

        # 行情
        latest_price = row.get(col_map.get("最新价", ""), None)
        latest_pct = row.get(col_map.get("最新涨跌幅", ""), None)

        # msg_id
        unique_id = report_url or f"{stock_code}:{stock_name}:{title}"
        msg_id = f"iwc:{hashlib.sha256(unique_id.encode('utf-8')).hexdigest()[:32]}"

        # content
        parts = [title]
        if stock_name and stock_code:
            parts.append(f"标的：{stock_name}({stock_code})")
        if rating:
            parts.append(f"评级：{rating}")
        if rating_adjust:
            parts.append(f"调整方向：{rating_adjust}")
        if target_price is not None and str(target_price) not in ("nan", "NaN", ""):
            parts.append(f"目标价：{target_price}")
        content = "；".join(parts)

        return NewsItem(
            msg_id=msg_id,
            title=title,
            content=self.normalize_text(content),
            pub_date=pub_date,
            source="iwencai",
            category="个股研报",
            author=researcher or org_short or org_name or "i问财",
            url=report_url,
            stock_codes=[ts_code],
            title_hash=self.compute_hash(title),
            extra={
                "source_key": self.source_name,
                "group_name": "i问财研报",
                "stocks": [{"ts_code": ts_code, "symbol": stock_code.split(".")[0], "name": stock_name}],
                "stock_names": [stock_name],
                "org_name": org_name,
                "org_short_name": org_short,
                "rating": rating,
                "original_rating": original_rating,
                "rating_adjust": rating_adjust,
                "target_price": str(target_price) if target_price is not None and str(target_price) not in ("nan", "NaN", "") else None,
                "latest_price": str(latest_price) if latest_price is not None and str(latest_price) not in ("nan", "NaN", "") else None,
                "latest_pct": str(latest_pct) if latest_pct is not None and str(latest_pct) not in ("nan", "NaN", "") else None,
                "researcher": researcher,
            },
        )

    # ── 存储 ────────────────────────────────────────────────

    def _save_reports(self, items: list[NewsItem]) -> int:
        if not items:
            return 0
        items = preprocess_news_items(items, source_name=self.source_name)
        count = 0
        try:
            with psycopg.connect(self.db_url) as conn:
                with conn.cursor() as cur:
                    for item in items:
                        try:
                            extra = sanitize_postgres_text(item.extra or {})
                            stocks = sanitize_postgres_text(extra.get("stocks") or [])
                            stock_codes = sanitize_postgres_text(item.stock_codes or [])
                            stock_names = sanitize_postgres_text(extra.get("stock_names") or [])
                            group_name = (
                                remove_nul_bytes(extra.get("group_name"))
                                if extra.get("group_name") is not None
                                else None
                            )
                            author = remove_nul_bytes(item.author) if item.author is not None else None
                            title = remove_nul_bytes(item.title)
                            content = remove_nul_bytes(item.content)
                            source = remove_nul_bytes(item.source)
                            category = remove_nul_bytes(item.category)
                            url = remove_nul_bytes(item.url)
                            content_hash = self.compute_hash(content or title)
                            cur.execute(
                                """
                                INSERT INTO news_data (
                                    msg_id, source, group_name, author, title, content,
                                    pub_date, stocks, stock_codes, stock_names, category,
                                    url, source_url, content_hash, title_hash, fetched_at,
                                    extended_fields
                                ) VALUES (
                                    %s, %s, %s, %s, %s, %s,
                                    %s, %s, %s, %s, %s,
                                    %s, %s, %s, %s, NOW(), %s
                                )
                                ON CONFLICT (msg_id) DO NOTHING
                                """,
                                (
                                    item.msg_id,
                                    source,
                                    group_name,
                                    author,
                                    title,
                                    content,
                                    item.pub_date.replace(tzinfo=None) if item.pub_date else None,
                                    psycopg.types.json.Jsonb(stocks),
                                    stock_codes,
                                    stock_names,
                                    category,
                                    url,
                                    url,
                                    content_hash,
                                    item.title_hash or self.compute_hash(title),
                                    psycopg.types.json.Jsonb(extra),
                                ),
                            )
                            if cur.rowcount > 0:
                                count += 1
                        except Exception as exc:
                            logger.warning("insert iwencai report failed %s: %s", item.msg_id, exc)
                    conn.commit()
        except Exception as exc:
            logger.error("failed to save iwencai reports: %s", exc)
            return count
        return count

    # ── 主流程 ──────────────────────────────────────────────

    def _run(self) -> CrawlerResult:
        start = time.monotonic()
        logger.info("📡 Starting IwencaiCrawler days=%s page_size=%s", self.days, self.page_size)

        try:
            df = self._fetch_reports()
            if df is None or df.empty:
                logger.info("No iwencai data returned")
                return CrawlerResult(
                    status="empty",
                    items_crawled=0,
                    source_name=self.source_name,
                    duration_sec=time.monotonic() - start,
                )

            col_map = self._build_col_map(list(df.columns))
            if "研报标题" not in col_map:
                logger.warning("No 研报标题 column found, columns: %s", list(df.columns))
                return CrawlerResult(
                    status="error",
                    error="No 研报标题 column found",
                    source_name=self.source_name,
                    duration_sec=time.monotonic() - start,
                )

            # 计算日期阈值
            cutoff_date = datetime.now(CST).date() - timedelta(days=self.days)
            date_col = col_map.get("最新报告日期", "")

            items: list[NewsItem] = []
            for _, row in df.iterrows():
                # 按天数过滤
                if date_col:
                    report_date = self._parse_report_date(date_col, row)
                    if report_date and report_date.date() < cutoff_date:
                        continue

                item = self.to_news_item(row, col_map)
                if item:
                    items.append(item)

            # 去重
            if items:
                existing = self._msg_id_exists_batch([item.msg_id for item in items])
                fresh = [item for item in items if item.msg_id not in existing]
            else:
                fresh = []

            inserted = self._save_reports(fresh)
            logger.info("✅ Iwencai reports completed: total=%d fresh=%d inserted=%d", len(items), len(fresh), inserted)
            return CrawlerResult(
                status="success",
                items_crawled=inserted,
                items=fresh,
                source_name=self.source_name,
                duration_sec=time.monotonic() - start,
            )
        except Exception as exc:
            logger.exception("Iwencai crawler failed")
            return CrawlerResult(
                status="error",
                error=str(exc),
                source_name=self.source_name,
                duration_sec=time.monotonic() - start,
            )

    def run(self) -> CrawlerResult:
        return self._run()


# ── CLI ──────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="i问财研报爬虫")
    parser.add_argument("--days", type=int, default=3, help="抓取最近 N 天，默认 3")
    parser.add_argument("--max-pages", type=int, default=3, help="最大页数（保留参数，pywencai 按 perpage 分页）")
    parser.add_argument("--page-size", type=int, default=50, help="每页数量，默认 50")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    crawler = IwencaiCrawler(
        days=args.days,
        max_pages=args.max_pages,
        page_size=args.page_size,
    )
    result = crawler.run()
    print(json.dumps(
        {"status": result.status, "items_crawled": result.items_crawled, "error": result.error},
        ensure_ascii=False,
    ))
    return 0 if result.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
