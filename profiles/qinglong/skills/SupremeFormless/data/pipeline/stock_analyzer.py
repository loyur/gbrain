#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股分析模块 - 大象无形
对个股进行技术评分 + 消息汇总 + 建议

Usage:
    python stock_analyzer.py 300782.SZ
"""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

WORKSPACE_ROOT = Path.home() / ".hermes" / "workspace"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

# 添加路径
DATA_ROOT = Path(__file__).resolve().parents[1]
MODULES_ROOT = Path(__file__).resolve().parents[2] / 'modules'
for path in (DATA_ROOT, MODULES_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from skills.SupremeFormless.core.settings import get_db_url

# 评分模块 - 直接使用数据库
# 不再依赖Tushare


class StockAnalyzer:
    """个股分析器"""
    
    def __init__(self, db_config: dict = None):
        # db_config 参数保留作向后兼容；连接配置统一由 settings.get_db_url() 提供。
        self.db_config = db_config
    
    @contextmanager
    def get_db_connection(self):
        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            yield conn
    
    def get_stock_info(self, ts_code: str, conn=None) -> Optional[Dict]:
        """获取股票基本信息"""
        if conn is not None:
            with conn.cursor() as cur:
                return self._get_stock_info_with_cursor(cur, ts_code)
        with self.get_db_connection() as own_conn:
            with own_conn.cursor() as cur:
                return self._get_stock_info_with_cursor(cur, ts_code)

    def _get_stock_info_with_cursor(self, cur, ts_code: str) -> Optional[Dict]:
        cur.execute("""
            SELECT ts_code, name, pool_type, source, reason, created_at
            FROM (
                SELECT ts_code, name, '推荐' AS pool_type, source, reason, created_at FROM pool_recommend WHERE active=true
                UNION ALL
                SELECT ts_code, name, '备选', source, reason, created_at FROM pool_candidate WHERE active=true
            ) sub
            WHERE ts_code = %s
        """, (ts_code,))
        return cur.fetchone()
    
    def get_technical_score(self, ts_code: str, conn=None) -> Dict:
        """获取技术评分"""
        try:
            if conn is not None:
                with conn.cursor() as cur:
                    return self._get_technical_score_with_cursor(cur, ts_code)
            with self.get_db_connection() as own_conn:
                with own_conn.cursor() as cur:
                    return self._get_technical_score_with_cursor(cur, ts_code)
        except Exception as e:
            return {'score': 0, 'tech_score': 0, 'reason': str(e)}

    def _get_technical_score_with_cursor(self, cur, ts_code: str) -> Dict:
        cur.execute("""
            SELECT total_score, tech_score, news_score, data_score, created_at
            FROM stock_score 
            WHERE ts_code = %s
            ORDER BY created_at DESC
            LIMIT 1
        """, (ts_code,))
        row = cur.fetchone()
        
        if row:
            return {
                'score': float(row['total_score']) if row['total_score'] else 0,
                'tech_score': float(row['tech_score']) if row['tech_score'] else 0,
                'news_score': float(row['news_score']) if row['news_score'] else 0,
                'data_score': float(row['data_score']) if row['data_score'] else 0,
                'date': str(row['created_at']) if row['created_at'] else '',
                'reason': '数据库评分'
            }
        
        # 如果没有评分，返回默认
        return {'score': 50, 'tech_score': 50, 'reason': '无评分数据'}
    
    def get_news_summary(self, ts_code: str, months: int = 6, conn=None) -> List[Dict]:
        """获取个股过去N个月的消息汇总"""
        if conn is not None:
            with conn.cursor() as cur:
                return self._get_news_summary_with_cursor(cur, ts_code, months)
        with self.get_db_connection() as own_conn:
            with own_conn.cursor() as cur:
                return self._get_news_summary_with_cursor(cur, ts_code, months)

    def _get_news_summary_with_cursor(self, cur, ts_code: str, months: int = 6) -> List[Dict]:
        # 计算日期
        since_date = datetime.now() - timedelta(days=months*30)
        
        # 提取股票代码（去掉.SH/.SZ后缀）
        symbol = ts_code.replace('.SH', '').replace('.SZ', '')
        
        # 查询消息 - 支持多种格式
        cur.execute("""
            SELECT id, msg_id, source, title, content, stocks, score, created_at
            FROM news_data 
            WHERE (stocks::text LIKE %s OR stocks::text LIKE %s OR stocks::text LIKE %s)
            AND created_at >= %s
            ORDER BY created_at DESC
            LIMIT 50
        """, (
            f'%{symbol}%',
            f'%{ts_code}%',
            f'%{ts_code.replace(".", "")}%',
            since_date
        ))
        
        results = cur.fetchall()
        
        return [dict(r) for r in results]
    
    def analyze(self, ts_code: str, news_months: int = 6) -> Dict:
        """
        完整的个股分析
        
        Args:
            ts_code: 股票代码，如 300782.SZ
            news_months: 消息汇总月数
            
        Returns:
            分析结果字典
        """
        with self.get_db_connection() as conn:
            # 1. 获取股票基本信息
            stock_info = self.get_stock_info(ts_code, conn=conn)
            
            # 2. 技术评分
            tech_result = self.get_technical_score(ts_code, conn=conn)
            
            # 3. 消息汇总
            news_list = self.get_news_summary(ts_code, news_months, conn=conn)
        
        # 4. 消息分析
        news_summary = self._summarize_news(news_list)
        
        # 5. 生成建议
        recommendation = self._generate_recommendation(ts_code, tech_result, news_summary)
        
        return {
            'ts_code': ts_code,
            'stock_info': stock_info,
            'technical_score': tech_result,
            'news_summary': news_summary,
            'recommendation': recommendation,
            'analyzed_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    
    def _summarize_news(self, news_list: List[Dict]) -> Dict:
        """汇总消息要点"""
        if not news_list:
            return {
                'total_count': 0,
                'by_source': {},
                'by_sentiment': {'positive': 0, 'negative': 0, 'neutral': 0},
                'key_topics': [],
                'latest_news': []
            }
        
        # 按来源统计
        by_source = {}
        for news in news_list:
            source = news.get('source', 'unknown')
            by_source[source] = by_source.get(source, 0) + 1
        
        # 按情感统计
        positive_count = sum(1 for n in news_list if n.get('score', 50) > 60)
        negative_count = sum(1 for n in news_list if n.get('score', 50) < 40)
        neutral_count = len(news_list) - positive_count - negative_count
        
        # 提取关键词
        all_text = ' '.join([n.get('title', '') + ' ' + n.get('content', '') for n in news_list])
        keywords = self._extract_keywords(all_text)
        
        # 最新消息
        latest = news_list[:5]
        
        return {
            'total_count': len(news_list),
            'by_source': by_source,
            'by_sentiment': {
                'positive': positive_count,
                'negative': negative_count,
                'neutral': neutral_count
            },
            'key_topics': keywords[:10],
            'latest_news': [
                {
                    'title': n.get('title', '')[:50],
                    'source': n.get('source', ''),
                    'score': n.get('score', 0),
                    'date': n.get('created_at', '').strftime('%m-%d') if n.get('created_at') else ''
                }
                for n in latest
            ]
        }
    
    def _extract_keywords(self, text: str) -> List[str]:
        """提取关键词"""
        import re
        # 简单关键词提取
        keywords = []
        patterns = [
            '涨价', '业绩', '利润', '增长', '下跌', '涨停', '跌停',
            '利好', '利空', '订单', '合同', '研发', '量产',
            '扩产', '收购', '减持', '增持', '回购'
        ]
        for p in patterns:
            if p in text:
                keywords.append(p)
        return list(set(keywords))
    
    def _generate_recommendation(self, ts_code: str, tech_result: Dict, news_summary: Dict) -> Dict:
        """生成投资建议"""
        score = tech_result.get('score', 0)
        sentiment = news_summary.get('by_sentiment', {})
        
        # 计算综合信号
        positive = sentiment.get('positive', 0)
        negative = sentiment.get('negative', 0)
        
        if positive > negative * 2:
            signal = '积极'
        elif negative > positive * 2:
            signal = '谨慎'
        elif score >= 70:
            signal = '看好'
        elif score <= 30:
            signal = '回避'
        else:
            signal = '中性'
        
        # 生成建议
        if score >= 70 and positive > negative:
            advice = '技术面强势，基本面消息偏多，可考虑关注'
        elif score >= 50:
            advice = '技术面中性，建议观望为主'
        elif score >= 30:
            advice = '技术面偏弱，注意风险'
        else:
            advice = '建议回避，等待企稳'
        
        # 风险提示
        risks = []
        if negative > positive:
            risks.append('负面消息较多')
        if score < 30:
            risks.append('技术面弱势')
        if news_summary.get('total_count', 0) < 3:
            risks.append('近期缺乏消息关注')
        
        return {
            'signal': signal,
            'score': score,
            'advice': advice,
            'risks': risks if risks else ['无明显风险'],
            'next_review': '建议1周后复查'
        }
    
    def format_report(self, result: Dict) -> str:
        """格式化报告"""
        ts_code = result.get('ts_code', '')
        info = result.get('stock_info', {})
        tech = result.get('technical_score', {})
        news = result.get('news_summary', {})
        rec = result.get('recommendation', {})
        
        lines = [
            f"🐘 个股分析报告 - {ts_code} {info.get('name', '')}",
            "=" * 50,
            f"\n📊 技术评分: {tech.get('score', 0):.1f}分",
            f"   评分说明: {tech.get('reason', '暂无')[:30]}...",
            f"\n📰 消息汇总 (近6个月)",
            f"   总数: {news.get('total_count', 0)}条",
            f"   正面: {news.get('by_sentiment', {}).get('positive', 0)}条",
            f"   负面: {news.get('by_sentiment', {}).get('negative', 0)}条",
            f"   关键词: {', '.join(news.get('key_topics', [])[:5])}",
            f"\n💡 建议: {rec.get('advice', '暂无')}",
            f"   信号: {rec.get('signal', '暂无')}",
            f"   风险: {', '.join(rec.get('risks', []))}",
            f"\n⏰ 分析时间: {result.get('analyzed_at', '')}",
        ]
        
        return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='个股分析')
    parser.add_argument('ts_code', help='股票代码，如 300782.SZ')
    parser.add_argument('--months', type=int, default=6, help='消息汇总月数')
    args = parser.parse_args()
    
    analyzer = StockAnalyzer()
    result = analyzer.analyze(args.ts_code, args.months)
    
    # 打印报告
    print(analyzer.format_report(result))


if __name__ == '__main__':
    main()
