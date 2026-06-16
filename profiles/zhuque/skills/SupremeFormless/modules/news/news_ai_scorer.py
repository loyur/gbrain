#!/usr/bin/env python3
"""
新闻AI评分模块
使用规则对新闻进行智能评分 (0-100分)

评分维度：
1. 情感倾向 (正面/负面/中性)
2. 重要性 (重大消息/一般消息)
3. 时效性 (最新消息/旧消息)
4. 可信度 (官方来源/自媒体)
"""

import re
import sys
from pathlib import Path

import psycopg
from typing import Dict, Tuple

try:
    from skills.SupremeFormless.core.settings import get_db_config
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from skills.SupremeFormless.core.settings import get_db_config


class NewsAIScorer:
    """新闻AI评分器"""
    
    # 正面关键词及权重
    POSITIVE_KEYWORDS = {
        # 业绩类 (高权重)
        '业绩大增': 25, '业绩预增': 20, '净利润增长': 20, '营收增长': 18,
        '扭亏为盈': 22, '业绩爆发': 25, '超预期': 20, '业绩拐点': 22,
        '盈利增长': 18, '利润增长': 18, '业绩增长': 18, '营收大增': 18,
        
        # 重大利好
        '重大利好': 25, '重大合同': 22, '重大订单': 22, '重大突破': 20,
        '重大进展': 18, '战略合作': 15, '强强联合': 15, '并购重组': 18,
        '资产注入': 20, '借壳上市': 18, 'IPO成功': 20, '上市获批': 18,
        
        # 市场表现
        '涨停': 15, '涨停板': 15, '强势涨停': 18, '连板': 18,
        '创新高': 15, '突破': 12, '主升浪': 15, '拉升': 12,
        '资金流入': 12, '主力买入': 12, '机构买入': 15, '北向资金': 12,
        
        # 政策/行业利好
        '政策利好': 18, '行业利好': 15, '补贴': 12, '税收优惠': 12,
        '准入许可': 15, '牌照获批': 18, '资质认证': 12,
        
        # 公司行为
        '增持': 15, '回购': 15, '大股东增持': 18, '员工持股': 12,
        '分红': 12, '高送转': 15, '派息': 10, '股权激励': 12,
        '引入战投': 15, '战略合作': 12, '技术合作': 12,
        
        # 产品/技术
        '新品发布': 12, '技术突破': 18, '专利获批': 12, '产品获批': 15,
        '订单饱满': 15, '产能扩张': 12, '供不应求': 15, '满产满销': 18,
        
        # 分析师评级
        '买入评级': 15, '强烈推荐': 18, '目标价上调': 15, '评级上调': 15,
        '看好': 10, '推荐': 10, '看涨': 12,
        
        # 涨价概念
        '涨价': 15, '价格上涨': 15, '提价': 15, '涨价潮': 18,
        '供应紧张': 12, '产能受限': 10,
    }
    
    # 负面关键词及权重
    NEGATIVE_KEYWORDS = {
        # 业绩类 (高权重)
        '业绩暴雷': -25, '业绩预亏': -20, '业绩下滑': -18, '亏损扩大': -20,
        '净利润下降': -18, '营收下降': -15, '由盈转亏': -22, '业绩不及预期': -18,
        '业绩预警': -15, '业绩变脸': -20, '商誉减值': -18, '资产减值': -15,
        
        # 重大利空
        '重大利空': -25, '黑天鹅': -25, '暴雷': -22, '危机': -18,
        '破产': -25, '倒闭': -25, '退市': -25, 'ST': -20, '*ST': -25,
        '暂停上市': -22, '终止上市': -25, '强制退市': -25,
        
        # 市场表现
        '跌停': -15, '跌停板': -15, '强势跌停': -18, '连跌': -15,
        '创新低': -15, '破位': -12, '崩盘': -20, '暴跌': -18,
        '资金流出': -12, '主力卖出': -12, '机构卖出': -15, '北向流出': -12,
        '清仓': -18, '减持': -15, '大股东减持': -18, '高管减持': -15,
        
        # 违规/风险
        '立案调查': -22, '违规': -18, '处罚': -15, '罚款': -12,
        '问询函': -12, '关注函': -10, '监管函': -12, '警示函': -10,
        '内幕交易': -20, '操纵市场': -22, '财务造假': -25, '造假': -22,
        '欺诈': -20, '违规担保': -18, '资金占用': -18,
        
        # 债务风险
        '债务违约': -22, '债券违约': -22, '信用评级下调': -18,
        '流动性危机': -20, '资金链断裂': -22, '资不抵债': -22,
        
        # 经营风险
        '停产': -18, '停工': -15, '裁员': -12, '业务收缩': -12,
        '订单取消': -15, '客户流失': -12, '市场份额下降': -12,
        
        # 法律风险
        '诉讼': -12, '仲裁': -10, '赔偿': -12, '败诉': -15,
        '专利纠纷': -12, '侵权': -15,
        
        # 分析师评级
        '卖出评级': -15, '下调评级': -12, '目标价下调': -12,
        '看空': -12, '回避': -10, '减持评级': -12,
        
        # 降价概念
        '降价': -15, '价格下跌': -15, '降价潮': -18, '价格战': -15,
        '供过于求': -12, '库存积压': -12, '产能过剩': -12,
    }
    
    # 来源可信度权重
    SOURCE_WEIGHTS = {
        # 官方媒体 (高可信度)
        '财联社': 1.2, '证券时报': 1.2, '上海证券报': 1.2, 
        '中国证券报': 1.2, '证券日报': 1.2, '新华社': 1.3,
        '央视': 1.2, '人民日报': 1.3, '证监会': 1.3, '交易所': 1.2,
        
        # 专业财经媒体
        '第一财经': 1.1, '财新': 1.15, '华尔街见闻': 1.05,
        '雪球': 1.0, '东方财富': 1.0, '同花顺': 1.0,
        
        # 公司官方
        '公司公告': 1.25, '交易所公告': 1.25, '官方': 1.1,
        
        # 研究机构
        '券商研报': 1.1, '研报': 1.05, '研究报告': 1.05,
        
        # 默认
        'default': 1.0
    }
    
    def __init__(self):
        self.conn = None
    
    def _get_connection(self):
        """获取数据库连接"""
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(**get_db_config())
        return self.conn
    
    def close(self):
        """关闭连接"""
        if self.conn and not self.conn.closed:
            self.conn.close()
            self.conn = None
    
    def calculate_score(self, title: str, content: str, source: str = '') -> float:
        """
        计算新闻评分 (0-100)
        
        Args:
            title: 新闻标题
            content: 新闻内容
            source: 新闻来源
            
        Returns:
            0-100的评分，50为中性
        """
        text = f"{title or ''} {content or ''}"
        
        if not text.strip():
            return 50.0
        
        # 基础分50分（中性）
        base_score = 50.0
        
        # 计算正面得分
        positive_score = 0
        for keyword, weight in self.POSITIVE_KEYWORDS.items():
            try:
                count = len(re.findall(re.escape(keyword), text))
                if count > 0:
                    # 每个关键词最多生效2次，第二次权重减半
                    effective_count = min(count, 2)
                    multiplier = 1.0 if effective_count == 1 else 1.5
                    positive_score += weight * multiplier
            except re.error:
                # 如果正则表达式错误，使用简单字符串匹配
                count = text.count(keyword)
                if count > 0:
                    effective_count = min(count, 2)
                    multiplier = 1.0 if effective_count == 1 else 1.5
                    positive_score += weight * multiplier
        
        # 计算负面得分
        negative_score = 0
        for keyword, weight in self.NEGATIVE_KEYWORDS.items():
            try:
                count = len(re.findall(re.escape(keyword), text))
                if count > 0:
                    effective_count = min(count, 2)
                    multiplier = 1.0 if effective_count == 1 else 1.5
                    negative_score += weight * multiplier
            except re.error:
                # 如果正则表达式错误，使用简单字符串匹配
                count = text.count(keyword)
                if count > 0:
                    effective_count = min(count, 2)
                    multiplier = 1.0 if effective_count == 1 else 1.5
                    negative_score += weight * multiplier
        
        # 合并得分
        score = base_score + positive_score + negative_score
        
        # 来源可信度调整
        source_weight = self.SOURCE_WEIGHTS.get('default')
        for src_key, weight in self.SOURCE_WEIGHTS.items():
            if src_key in source:
                source_weight = weight
                break
        
        # 来源权重调整：高分更高，低分更低
        if score > 50:
            score = 50 + (score - 50) * source_weight
        elif score < 50:
            score = 50 - (50 - score) * source_weight
        
        # 限制范围
        return max(0.0, min(100.0, round(score, 1)))
    
    def get_sentiment(self, score: float) -> str:
        """根据评分获取情感标签"""
        if score >= 70:
            return 'positive'
        elif score >= 55:
            return 'slightly_positive'
        elif score >= 45:
            return 'neutral'
        elif score >= 30:
            return 'slightly_negative'
        else:
            return 'negative'
    
    def score_news(self, news_id: int, title: str, content: str, source: str = '') -> float:
        """
        对单条新闻进行评分并更新数据库
        
        Args:
            news_id: 新闻ID
            title: 标题
            content: 内容
            source: 来源
            
        Returns:
            评分值
        """
        score = self.calculate_score(title, content, source)
        sentiment = self.get_sentiment(score)
        
        # 更新数据库
        conn = self._get_connection()
        cur = conn.cursor()
        try:
            cur.execute("""
                UPDATE news_data 
                SET score = %s, sentiment = %s, updated_at = NOW()
                WHERE id = %s
            """, (score, sentiment, news_id))
            conn.commit()
        except Exception as e:
            print(f"更新新闻评分失败 (id={news_id}): {e}")
            conn.rollback()
        finally:
            cur.close()
        
        return score
    
    def score_all_unscored_news(self) -> Tuple[int, int]:
        """
        对所有未评分的新闻进行评分
        
        Returns:
            (处理数量, 成功数量)
        """
        conn = self._get_connection()
        cur = conn.cursor()
        
        try:
            # 获取所有未评分或评分为50(默认值)的新闻
            cur.execute("""
                SELECT id, title, content, source 
                FROM news_data 
                WHERE score IS NULL OR score = 50
                ORDER BY created_at DESC
            """)
            
            rows = cur.fetchall()
            total = len(rows)
            success = 0
            
            print(f"发现 {total} 条未评分新闻")
            
            for i, (news_id, title, content, source) in enumerate(rows, 1):
                try:
                    score = self.score_news(news_id, title, content, source or '')
                    success += 1
                    
                    if i % 100 == 0 or i == total:
                        print(f"  进度: {i}/{total} ({i/total*100:.1f}%) - 当前评分: {score}")
                        
                except Exception as e:
                    print(f"  评分失败 (id={news_id}): {e}")
                    continue
            
            return total, success
            
        finally:
            cur.close()
    
    def score_news_batch(self, limit: int = 1000) -> Tuple[int, int]:
        """
        批量评分新闻（用于定时任务）
        
        Args:
            limit: 最大处理数量
            
        Returns:
            (处理数量, 成功数量)
        """
        conn = self._get_connection()
        cur = conn.cursor()
        
        try:
            # 获取需要评分的新闻
            cur.execute("""
                SELECT id, title, content, source 
                FROM news_data 
                WHERE score IS NULL OR score = 50
                ORDER BY created_at DESC
                LIMIT %s
            """, (limit,))
            
            rows = cur.fetchall()
            total = len(rows)
            success = 0
            
            for news_id, title, content, source in rows:
                try:
                    self.score_news(news_id, title, content, source or '')
                    success += 1
                except Exception as e:
                    print(f"评分失败 (id={news_id}): {e}")
                    continue
            
            return total, success
            
        finally:
            cur.close()
    
    def get_score_stats(self) -> Dict:
        """获取评分统计信息"""
        conn = self._get_connection()
        cur = conn.cursor()
        
        try:
            # 总体统计
            cur.execute("""
                SELECT 
                    COUNT(*) as total,
                    COUNT(CASE WHEN score IS NOT NULL THEN 1 END) as scored,
                    COUNT(CASE WHEN score IS NULL OR score = 50 THEN 1 END) as unscored,
                    AVG(score) as avg_score,
                    MIN(score) as min_score,
                    MAX(score) as max_score
                FROM news_data
            """)
            row = cur.fetchone()
            
            stats = {
                'total': row[0],
                'scored': row[1],
                'unscored': row[2],
                'avg_score': round(row[3], 2) if row[3] else None,
                'min_score': row[4],
                'max_score': row[5]
            }
            
            # 评分分布
            cur.execute("""
                SELECT 
                    CASE 
                        WHEN score >= 80 THEN '80-100(强烈推荐)'
                        WHEN score >= 70 THEN '70-79(推荐)'
                        WHEN score >= 60 THEN '60-69(观望)'
                        WHEN score >= 50 THEN '50-59(中性)'
                        WHEN score >= 40 THEN '40-49(谨慎)'
                        WHEN score >= 30 THEN '30-39(回避)'
                        WHEN score >= 0 THEN '0-29(强烈回避)'
                        ELSE '未评分'
                    END as score_range,
                    COUNT(*) as count
                FROM news_data
                WHERE score IS NOT NULL
                GROUP BY 1
                ORDER BY 1
            """)
            
            stats['distribution'] = {row[0]: row[1] for row in cur.fetchall()}
            
            return stats
            
        finally:
            cur.close()


def main():
    """主函数 - 用于命令行运行"""
    import argparse
    
    parser = argparse.ArgumentParser(description='新闻AI评分工具')
    parser.add_argument('--all', action='store_true', help='评分所有未评分新闻')
    parser.add_argument('--batch', type=int, default=1000, help='批量评分数量')
    parser.add_argument('--stats', action='store_true', help='显示评分统计')
    parser.add_argument('--test', type=str, help='测试评分指定文本')
    
    args = parser.parse_args()
    
    scorer = NewsAIScorer()
    
    if args.test:
        score = scorer.calculate_score(args.test, '', '')
        sentiment = scorer.get_sentiment(score)
        print(f"文本: {args.test}")
        print(f"评分: {score}")
        print(f"情感: {sentiment}")
        
    elif args.stats:
        stats = scorer.get_score_stats()
        print("=" * 50)
        print("新闻评分统计")
        print("=" * 50)
        print(f"总新闻数: {stats['total']}")
        print(f"已评分: {stats['scored']}")
        print(f"未评分: {stats['unscored']}")
        print(f"平均分: {stats['avg_score']}")
        print(f"最低分: {stats['min_score']}")
        print(f"最高分: {stats['max_score']}")
        print("\n评分分布:")
        for range_name, count in stats['distribution'].items():
            print(f"  {range_name}: {count}条")
            
    elif args.all:
        print("开始评分所有未评分新闻...")
        total, success = scorer.score_all_unscored_news()
        print(f"\n完成: 处理 {total} 条, 成功 {success} 条")
        
    else:
        print("开始批量评分...")
        total, success = scorer.score_news_batch(args.batch)
        print(f"完成: 处理 {total} 条, 成功 {success} 条")
    
    scorer.close()


if __name__ == '__main__':
    main()
