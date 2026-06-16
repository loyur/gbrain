#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信公众号文章爬虫 - 从微信文章URL抓取内容并入库。

继承自 BaseCrawler，使用 zhipu-web-reader 工具获取文章内容。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from skills.SupremeFormless.core.framework.base_crawler import BaseCrawler, CST
from skills.SupremeFormless.core.framework.models import NewsItem, CrawlerResult

logger = logging.getLogger(__name__)

# 股票代码正则
_STOCK_CODE_RE = re.compile(r"\b([036]\d{5}|6\d{5}|8\d{5})\b")
# A股名称到代码的映射（常见股票）
_STOCK_NAME_MAP = {
    "新易盛": "300502",
    "剑桥科技": "603083",
    "中际旭创": "300308",
    "天孚通信": "300394",
    "长芯博创": "688313",
    "太辰光": "300570",
    "通鼎互联": "002491",
    "特发信息": "000070",
    "致尚科技": "301486",
    "长飞光纤": "601869",
    "亨通光电": "600487",
    "中天科技": "600522",
    "烽火通信": "600498",
    "华西股份": "000936",
    "源杰科技": "688498",
    "长光华芯": "688048",
    "世嘉科技": "002796",
    "宁波中百": "600857",
    "雷迪克": "300652",
    "易天股份": "300812",
    "罗博特科": "300757",
    "广电计量": "002967",
    "日联科技": "688531",
    "可川科技": "688052",
    "茂莱光学": "688502",
    "远东股份": "600869",
    "华正新材": "603186",
    "胜宏科技": "300476",
    "东山精密": "002384",
    "瑞斯康达": "603803",
    "初灵信息": "300250",
    "易点天下": "301171",
    "中青宝": "300052",
    "迈富时": "02556",  # 港股
    "华策影视": "300133",
    "奥雅股份": "300949",
    "利通电子": "603629",
    "协创数据": "300857",
    "宏景科技": "301396",
    "华胜天成": "600410",
    "首都在线": "300846",
    "网宿科技": "300017",
    "弘信电子": "300657",
    "润泽科技": "300442",
    "科华数据": "002335",
    "群兴玩具": "002575",
    "蓝色光标": "300058",
    "昆仑万维": "300418",
    "三六零": "601360",
    "宏和科技": "603256",
    "德福科技": "301511",
    "菲利华": "300395",
    "中材科技": "002080",
    "中国巨石": "600176",
    "国际复材": "301526",
    "圣泉集团": "605589",
    "东材科技": "601208",
    "凌玮科技": "301373",
    "联瑞新材": "688300",
    "平安电工": "001359",
    "莱特光电": "688150",
    "聚杰微纤": "300819",
    "迎丰股份": "605055",
    "方邦股份": "688020",
    "泰金新能": "688719",
    "铜冠铜箔": "301217",
    "海亮股份": "002203",
    "诺德股份": "600110",
    "中钨高新": "000657",
    "振华股份": "603067",
    "连城数控": "835368",
    "锌业股份": "000751",
    "中金岭南": "000060",
    "恒光股份": "301118",
    "戈碧迦": "835438",
    "凯盛科技": "600552",
    "旗滨集团": "601636",
    "长川科技": "300604",
    "华中数控": "300161",
    "东芯股份": "688110",
    "澜起科技": "688008",
    "聚辰股份": "688123",
    "斯迪克": "300806",
    "芯原股份": "688521",
    "晶丰明源": "688368",
    "紫光国微": "002049",
    "和顺石油": "603353",
    "精测电子": "300567",
    "中科飞测": "688361",
    "天和防务": "300397",
    "聚和材料": "688503",
    "品质国际": "02430",  # 港股
    "华兴源创": "688001",
    "金沃股份": "300984",
    "拓荆科技": "688072",
    "纽威数控": "688697",
    "国盛智科": "688558",
    "津上机床": "01651",  # 港股
    "模塑科技": "000700",
    "科森科技": "603626",
    "中控技术": "688777",
    "麦格米特": "002851",
    "大唐发电": "601991",
    "甘肃能源": "000791",
    "金开新能": "600821",
    "安科瑞": "300286",
    "国电南自": "600268",
    "特锐德": "300001",
    "四方股份": "601126",
    "思源电气": "002028",
    "金盘科技": "688676",
    "凯添燃气": "831010",
    "平治信息": "300571",
    "金螳螂": "002081",
    "鲁信创投": "600783",
    "中远海能": "600026",
    "永杉锂业": "603399",
    "天银机电": "300342",
    "晓程科技": "300139",
    "美诺华": "603538",
    "招商轮船": "601872",
    "招商南油": "601975",
    "国航远洋": "833171",
    "宁德时代": "300750",
    "天华新能": "603819",
    "省广集团": "002400",
    "粤传媒": "002181",
    "康宁": "GLW",  # 美股
}


class WechatArticleCrawler(BaseCrawler):
    """微信公众号文章爬虫。
    
    使用 zhipu-web-reader 工具获取微信文章内容，解析后存入 news_data 表。
    """

    def __init__(
        self,
        url: Optional[str] = None,
        **kwargs
    ):
        super().__init__(source_name="wechat_article", **kwargs)
        self.url = url

    def _extract_stock_codes(self, text: str) -> List[str]:
        """从文本中提取股票代码。"""
        stocks = set()
        
        # 正则匹配股票代码
        for m in _STOCK_CODE_RE.finditer(text):
            stocks.add(m.group(0))
        
        # 通过股票名称匹配（使用更精确的匹配逻辑）
        for name, code in _STOCK_NAME_MAP.items():
            # 使用前后非汉字字符或边界来精确匹配股票名称
            # 避免 "华" 匹配到 "华为" 等情况
            pattern = f"(?:^|[^\\u4e00-\\u9fa5]){re.escape(name)}(?:[^\\u4e00-\\u9fa5]|$)"
            if re.search(pattern, text):
                stocks.add(code)
        
        return sorted(list(stocks))

    def _extract_sectors(self, text: str) -> List[str]:
        """提取涉及的行业/板块。"""
        sectors = []
        sector_keywords = {
            "光通信": ["光通信", "光模块", "光芯片", "光纤", "MPO", "MMC", "NPO"],
            "算力": ["算力", "AIDC", "数据中心", "服务器", "AI 硬件"],
            "AI应用": ["AI应用", "大模型", "Token", "MaaS", "算力租赁"],
            "半导体": ["半导体", "芯片", "存储", "DRAM", "封装", "测试"],
            "PCB": ["PCB", "覆铜板", "CCL", "铜箔"],
            "新能源": ["锂", "碳酸锂", "光伏", "储能"],
            "航运": ["航运", "海运", "油运", "运价"],
            "工业母机": ["机床", "数控", "工业母机"],
            "机器人": ["机器人", "具身智能", "人形机器人"],
            "电力": ["电力", "发电", "电网", "绿电"],
        }
        
        for sector, keywords in sector_keywords.items():
            for kw in keywords:
                if kw in text:
                    sectors.append(sector)
                    break
        
        return sectors

    def _parse_article(self, data: Dict[str, Any]) -> Optional[NewsItem]:
        """解析微信文章数据为 NewsItem。"""
        content = data.get("content", "")
        metadata = data.get("metadata", {})
        
        title = data.get("title", "").strip()
        if not title:
            title = metadata.get("og:title", "").strip()
        
        author = metadata.get("author", "")
        if not author:
            author = metadata.get("og:article:author", "")
        
        url = data.get("url", self.url or "")
        
        # 提取发布时间（微信文章通常没有明确时间，使用当前时间）
        now = datetime.now(CST)
        if now.hour >= 21:
            pub_date = now + timedelta(days=1)
            pub_date = pub_date.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            pub_date = now
        
        # 生成唯一 msg_id
        raw_id = f"wechat|{url}"
        msg_id = f"wc:{hashlib.sha256(raw_id.encode()).hexdigest()[:32]}"
        
        # 提取股票代码
        stock_codes = self._extract_stock_codes(content)
        
        # 提取板块
        sectors = self._extract_sectors(content)
        
        # 构建摘要（前500字）
        summary = content[:500] + "..." if len(content) > 500 else content
        
        return NewsItem(
            msg_id=msg_id,
            title=title,
            content=content,
            pub_date=pub_date,
            source="微信公众号",
            category="微信文章",
            author=author,
            url=url,
            stock_codes=stock_codes,
            title_hash=self.compute_hash(title),
            extra={
                "sectors": sectors,
                "summary": summary,
                "word_count": len(content),
            }
        )

    def run(self) -> CrawlerResult:
        """执行爬取逻辑。"""
        if not self.url:
            return CrawlerResult(
                status="error",
                error="未提供微信文章URL",
                source_name=self.source_name
            )
        
        logger.info("📡 开始抓取微信文章: %s", self.url)
        
        try:
            # 使用 zhipu-web-reader 获取文章内容
            # 注意：这里假设 zhipu-web-reader 的结果已经被解析为字典
            # 实际调用时需要外部传入或使用其他方式获取
            
            # 由于 zhipu-web-reader 是外部工具，这里提供一个接口
            # 实际使用时需要外部调用工具后传入数据
            return CrawlerResult(
                status="error",
                error="请通过外部工具调用 zhipu-web-reader 获取数据后，调用 save_article 方法入库",
                source_name=self.source_name
            )
            
        except Exception as e:
            logger.error("抓取微信文章失败: %s", e)
            return CrawlerResult(
                status="error",
                error=str(e),
                source_name=self.source_name
            )

    def save_article(self, article_data: Dict[str, Any]) -> CrawlerResult:
        """保存已获取的文章数据到数据库。
        
        Args:
            article_data: zhipu-web-reader 返回的文章数据字典
        
        Returns:
            CrawlerResult: 保存结果
        """
        try:
            item = self._parse_article(article_data)
            if not item:
                return CrawlerResult(
                    status="error",
                    error="无法解析文章数据",
                    source_name=self.source_name
                )
            
            # 检查是否已存在
            existing = self._msg_id_exists_batch([item.msg_id])
            if item.msg_id in existing:
                logger.info("文章已存在，跳过: %s", item.title)
                return CrawlerResult(
                    status="success",
                    items_crawled=0,
                    items=[item],
                    source_name=self.source_name
                )
            
            # 保存到数据库
            inserted = self._save_news_batch([item])
            
            logger.info("✅ 文章入库成功: %s (插入 %d 条)", item.title, inserted)
            
            return CrawlerResult(
                status="success",
                items_crawled=inserted,
                items=[item],
                source_name=self.source_name
            )
            
        except Exception as e:
            logger.error("保存文章失败: %s", e)
            return CrawlerResult(
                status="error",
                error=str(e),
                source_name=self.source_name
            )


def crawl_and_save(url: str, article_data: Dict[str, Any]) -> CrawlerResult:
    """便捷函数：创建爬虫并保存文章。
    
    Args:
        url: 微信文章URL
        article_data: zhipu-web-reader 返回的数据
    
    Returns:
        CrawlerResult: 操作结果
    """
    crawler = WechatArticleCrawler(url=url)
    return crawler.save_article(article_data)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    # 示例用法
    print("请使用 crawl_and_save(url, article_data) 函数入库")
