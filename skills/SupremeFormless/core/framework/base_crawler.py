"""sf.core.base_crawler — 基础爬虫抽象类。

封装数据库连接、增量过滤、文本清洗等公用逻辑。
"""

from __future__ import annotations

import hashlib
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set

import psycopg
from skills.SupremeFormless.core.settings import get_db_url
from skills.SupremeFormless.core.framework.models import NewsItem, CrawlerResult
from skills.SupremeFormless.core.framework.utils import normalize_codes, retry
from skills.SupremeFormless.data.crawlers.llm_preprocess import preprocess_news_items

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))


class BaseCrawler(ABC):
    """所有爬虫的基类。"""

    def __init__(
        self,
        db_url: Optional[str] = None,
        early_exit_threshold: int = 3,
        source_name: str = "base",
    ):
        self.db_url = db_url or get_db_url()
        self.early_exit_threshold = max(1, early_exit_threshold)
        self.source_name = source_name

    @abstractmethod
    def run(self) -> CrawlerResult:
        """执行爬取逻辑的入口，由子类实现。"""
        pass

    def _msg_id_exists_batch(self, msg_ids: List[str], table: str = "news_data") -> Set[str]:
        """批量检查 msg_id 是否已存在。"""
        if not msg_ids:
            return set()

        try:
            with psycopg.connect(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT msg_id FROM {table} WHERE msg_id = ANY(%s)",
                        (msg_ids,),
                    )
                    return {row[0] for row in cur.fetchall()}
        except Exception as e:
            logger.error("Batch checking msg_id failed: %s", e)
            return set()

    def _filter_incremental_items(
        self, 
        items: List[Dict[str, Any]], 
        msg_id_key: str = "msg_id"
    ) -> List[Dict[str, Any]]:
        """过滤掉数据库中已存在的项目。支持早停逻辑。"""
        msg_ids = [item.get(msg_id_key) for item in items if item.get(msg_id_key)]
        if not msg_ids:
            return items

        existing_ids = self._msg_id_exists_batch(msg_ids)
        if not existing_ids:
            return items

        fresh_items: List[Dict[str, Any]] = []
        consecutive_existing = 0
        for item in items:
            mid = item.get(msg_id_key)
            if mid in existing_ids:
                consecutive_existing += 1
                if consecutive_existing >= self.early_exit_threshold:
                    logger.info("Reached early exit threshold (%d) for %s", self.early_exit_threshold, self.source_name)
                    break
                continue
            
            consecutive_existing = 0
            fresh_items.append(item)
        
        return fresh_items

    @staticmethod
    def compute_hash(text: str) -> str:
        """计算文本的 SHA256 哈希值。"""
        if not text:
            return ""
        return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:32]

    def _save_news_batch(self, items: List[NewsItem]) -> int:
        """将 NewsItem 列表批量保存到数据库。"""
        if not items:
            return 0

        items = preprocess_news_items(items, source_name=self.source_name)
        
        count = 0
        try:
            with psycopg.connect(self.db_url) as conn:
                with conn.cursor() as cur:
                    for item in items:
                        # 再次检查防重（标题哈希 + 日期）
                        if item.title_hash and self._is_cross_source_dup(cur, item.title_hash, item.pub_date or item.created_at, item.msg_id):
                            continue
                            
                        cur.execute(
                            """
                            INSERT INTO news_data (
                                msg_id, title, content, pub_date, source,
                                category, author, url, stock_codes, title_hash, extended_fields
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (msg_id) DO NOTHING
                            """,
                            (
                                item.msg_id, item.title, item.content, item.pub_date, item.source,
                                item.category, item.author, item.url, item.stock_codes, 
                                item.title_hash or self.compute_hash(item.title),
                                psycopg.types.json.Jsonb(item.extra)
                            )
                        )
                        if cur.rowcount > 0:
                            count += 1
                conn.commit()
            return count
        except Exception as e:
            logger.error("Failed to save news batch for %s: %s", self.source_name, e)
            return 0

    @staticmethod
    def _is_cross_source_dup(cur, title_hash: str, pub_date: datetime, current_msg_id: str) -> bool:
        """跨源重复检查。"""
        cur.execute(
            """
            SELECT 1 FROM news_data 
            WHERE title_hash = %s 
              AND DATE(COALESCE(pub_date, created_at)) = DATE(%s)
              AND msg_id <> %s
            LIMIT 1
            """,
            (title_hash, pub_date, current_msg_id)
        )
        return cur.fetchone() is not None

    def normalize_text(self, text: str) -> str:
        """通用文本清洗逻辑。"""
        import re
        if not text:
            return ""
        # 移除 HTML 标签
        text = re.sub(r"<[^>]+>", " ", text)
        # 移除多余空白
        text = re.sub(r"\s+", " ", text).strip()
        return text
