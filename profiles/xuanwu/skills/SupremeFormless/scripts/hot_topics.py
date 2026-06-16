#!/usr/bin/env python3
"""
热点话题分析 - 分析持仓股票相关的市场热点
整合 SupremeFormless 新闻数据与持仓分析
"""
import sys
import os
import psycopg
import re
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass

# 添加 SupremeFormless 模块路径
sys.path.insert(0, os.path.expanduser('~/.hermes/workspace'))
from skills.SupremeFormless.analysis.correlation import (
    CorrelationTopic, analyze_correlations, CorrelationResults,
    EmergingPattern, MomentumSignal, CrossSourceCorrelation, PredictiveSignal
)

from skills.SupremeFormless.core.settings import get_db_config

# 数据库配置通过 settings 模块统一获取
DB_CONFIG = get_db_config()


@dataclass
class HotTopicResult:
    """热点分析结果"""
    code: str
    name: str
    related_news: List[Dict]
    emerging_patterns: List[EmergingPattern]
    momentum_signals: List[MomentumSignal]
    cross_source_correlations: List[CrossSourceCorrelation]
    predictive_signals: List[PredictiveSignal]
    hot_score: float
    summary: str


def get_connection(db='supremeformless'):
    """获取数据库连接"""
    return psycopg.connect(**DB_CONFIG)


def get_positions() -> List[Dict]:
    """获取当前持仓"""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT code, name,
                   SUM(CASE WHEN trade_type='买入' THEN quantity ELSE -quantity END) as net_quantity
            FROM stock_trades
            GROUP BY code, name
            HAVING SUM(CASE WHEN trade_type='买入' THEN quantity ELSE -quantity END) > 0
            ORDER BY code
        """)
        positions = []
        for row in cur.fetchall():
            positions.append({
                'code': row[0],
                'name': row[1],
                'quantity': row[2]
            })
    return positions


def get_recent_news_for_stock(code: str, days: int = 7, limit: int = 50) -> List[Dict]:
    """获取与股票相关的近期新闻"""
    # 获取股票名称用于匹配
    ts_code = code
    if '.' not in code:
        if code.startswith('6'):
            ts_code = f"{code}.SH"
        else:
            ts_code = f"{code}.SZ"

    with get_connection() as conn:
        cur = conn.cursor()
        try:
            cur.execute("SELECT name FROM stock_basic WHERE ts_code = %s", (ts_code,))
            row = cur.fetchone()
            stock_name = row[0] if row else code
        except Exception:
            stock_name = code

        since_date = datetime.now() - timedelta(days=days)
        cur.execute(
            """SELECT title, content, source, pub_date, url
            FROM news_data
            WHERE (title ILIKE %s OR title ILIKE %s OR content ILIKE %s OR content ILIKE %s)
              AND pub_date >= %s
            ORDER BY pub_date DESC
            LIMIT %s""",
            (f"%{code}%", f"%{stock_name}%", f"%{code}%", f"%{stock_name}%", since_date, limit),
        )
        return [
            {"title": row[0], "content": row[1], "source": row[2], "pub_date": row[3], "link": row[4] or ""}
            for row in cur.fetchall()
        ]


def get_all_recent_news(days: int = 3, limit: int = 100) -> List[Dict]:
    """获取所有近期新闻（用于市场整体热点分析）"""
    conn = get_connection('supremeformless')
    cur = conn.cursor()
    
    since_date = datetime.now() - timedelta(days=days)
    
    cur.execute("""
        SELECT title, source, pub_date, url
        FROM news_data
        WHERE pub_date >= %s
        ORDER BY pub_date DESC
        LIMIT %s
    """, (since_date, limit))
    
    news = []
    for row in cur.fetchall():
        news.append({
            'title': row[0],
            'source': row[1],
            'pub_date': row[2],
            'link': row[3] or ''
        })
    
    conn.close()
    return news


def create_stock_correlation_topics(code: str, name: str) -> List[CorrelationTopic]:
    """为特定股票创建关联分析主题"""
    topics = []
    
    # 行业关键词（基于股票名称推测）
    industry_patterns = {
        '银行': [r'银行', r'金融', r'信贷', r'利率', r'存款', r'贷款'],
        '科技': [r'科技', r'芯片', r'半导体', r'人工智能', r'AI', r'算力', r'5G'],
        '医药': [r'医药', r'医疗', r'药品', r'疫苗', r'医保', r'健康'],
        '新能源': [r'新能源', r'光伏', r'风电', r'储能', r'电动车', r'锂电池'],
        '地产': [r'房地产', r'地产', r'楼市', r'房价', r'土地', r'住建部'],
        '消费': [r'消费', r'零售', r'电商', r'白酒', r'食品', r'家电'],
    }
    
    # 通用市场主题
    market_patterns = [
        (r'涨停', r'跌停', r'暴涨', r'暴跌', r'大涨', r'大跌'),
        (r'主力', r'资金', r'流入', r'流出', r'北向资金'),
        (r'政策', r'监管', r'证监会', r'央行', r'降息', r'降准'),
        (r'业绩', r'财报', r'营收', r'利润', r'增长', r'亏损'),
        (r'并购', r'重组', r'收购', r'合并', r'分拆'),
    ]
    
    # 为每个行业模式创建主题
    for industry, patterns in industry_patterns.items():
        topic = CorrelationTopic(
            id=f'{code}-{industry}',
            category='Industry',
            patterns=[re.compile(p, re.IGNORECASE) for p in patterns]
        )
        topics.append(topic)
    
    # 为市场模式创建主题
    for i, patterns in enumerate(market_patterns):
        topic = CorrelationTopic(
            id=f'{code}-market-{i}',
            category='Market',
            patterns=[re.compile(p, re.IGNORECASE) for p in patterns]
        )
        topics.append(topic)
    
    return topics


def create_global_correlation_topics() -> List[CorrelationTopic]:
    """创建全局市场热点分析主题"""
    topics = []
    
    # 政策主题
    policy_patterns = [
        (r'证监会', r'监管', r'政策', r'新规', r'改革'),
        (r'央行', r'降息', r'降准', r'货币政策', r'流动性'),
        (r'财政', r'税收', r'补贴', r'基建', r'投资'),
    ]
    
    # 行业主题
    sector_patterns = [
        (r'人工智能', r'AI', r'大模型', r'算力', r'ChatGPT'),
        (r'新能源', r'光伏', r'风电', r'储能', r'锂电池'),
        (r'芯片', r'半导体', r'光刻', r'国产替代'),
        (r'医药', r'创新药', r'医疗器械', r'医保'),
        (r'房地产', r'楼市', r'房价', r'房企'),
    ]
    
    # 市场情绪主题
    sentiment_patterns = [
        (r'牛市', r'熊市', r'反弹', r'回调', r'震荡'),
        (r'恐慌', r'贪婪', r'信心', r'预期'),
        (r'北向资金', r'外资', r'机构', r'主力'),
    ]
    
    all_patterns = [
        ('Policy', policy_patterns),
        ('Sector', sector_patterns),
        ('Sentiment', sentiment_patterns),
    ]
    
    for category, pattern_list in all_patterns:
        for i, patterns in enumerate(pattern_list):
            topic = CorrelationTopic(
                id=f'{category.lower()}-{i}',
                category=category,
                patterns=[re.compile(p, re.IGNORECASE) for p in patterns]
            )
            topics.append(topic)
    
    return topics


def analyze_stock_hot_topics(code: str, name: str) -> HotTopicResult:
    """分析单个股票的热点话题"""
    # 获取相关新闻
    related_news = get_recent_news_for_stock(code, days=7, limit=50)
    
    if not related_news:
        return HotTopicResult(
            code=code,
            name=name,
            related_news=[],
            emerging_patterns=[],
            momentum_signals=[],
            cross_source_correlations=[],
            predictive_signals=[],
            hot_score=0,
            summary=f"{code} {name}: 近期无相关新闻"
        )
    
    # 创建关联分析主题
    topics = create_stock_correlation_topics(code, name)
    
    # 执行关联分析
    results = analyze_correlations(related_news, topics)
    
    if not results:
        return HotTopicResult(
            code=code,
            name=name,
            related_news=related_news,
            emerging_patterns=[],
            momentum_signals=[],
            cross_source_correlations=[],
            predictive_signals=[],
            hot_score=0,
            summary=f"{code} {name}: 无显著热点模式"
        )
    
    # 计算热度分数
    hot_score = (
        len(results.emerging_patterns) * 10 +
        len(results.momentum_signals) * 15 +
        len(results.cross_source_correlations) * 20 +
        len(results.predictive_signals) * 25
    )
    
    # 生成摘要
    summary_parts = [f"{code} {name}: 发现{len(related_news)}条相关新闻"]
    
    if results.emerging_patterns:
        top_pattern = results.emerging_patterns[0]
        summary_parts.append(f"新兴模式: {top_pattern.name}({top_pattern.count}次)")
    
    if results.momentum_signals:
        top_momentum = results.momentum_signals[0]
        summary_parts.append(f"动量信号: {top_momentum.name}(+{top_momentum.delta})")
    
    if results.predictive_signals:
        top_predictive = results.predictive_signals[0]
        summary_parts.append(f"预测信号: {top_predictive.prediction}")
    
    return HotTopicResult(
        code=code,
        name=name,
        related_news=related_news,
        emerging_patterns=results.emerging_patterns,
        momentum_signals=results.momentum_signals,
        cross_source_correlations=results.cross_source_correlations,
        predictive_signals=results.predictive_signals,
        hot_score=hot_score,
        summary=" | ".join(summary_parts)
    )


def analyze_market_hot_topics() -> Dict:
    """分析市场整体热点话题"""
    # 获取所有近期新闻
    all_news = get_all_recent_news(days=3, limit=100)
    
    if not all_news:
        return {
            'total_news': 0,
            'emerging_patterns': [],
            'momentum_signals': [],
            'cross_source_correlations': [],
            'predictive_signals': [],
            'summary': '近期无市场新闻数据'
        }
    
    # 创建全局关联分析主题
    topics = create_global_correlation_topics()
    
    # 执行关联分析
    results = analyze_correlations(all_news, topics)
    
    if not results:
        return {
            'total_news': len(all_news),
            'emerging_patterns': [],
            'momentum_signals': [],
            'cross_source_correlations': [],
            'predictive_signals': [],
            'summary': '未发现显著市场热点模式'
        }
    
    return {
        'total_news': len(all_news),
        'emerging_patterns': results.emerging_patterns,
        'momentum_signals': results.momentum_signals,
        'cross_source_correlations': results.cross_source_correlations,
        'predictive_signals': results.predictive_signals,
        'summary': f"分析{len(all_news)}条新闻，发现{len(results.emerging_patterns)}个新兴模式"
    }


def generate_hot_topics_report():
    """生成热点话题分析报告"""
    print("\n" + "="*70)
    print("🔥 SupremeFormless - 持仓热点话题分析")
    print("="*70)
    print(f"📅 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    
    # 1. 市场整体热点
    print("-"*70)
    print("🏛️ 市场整体热点")
    print("-"*70)
    
    market_analysis = analyze_market_hot_topics()
    print(f"  分析新闻数: {market_analysis['total_news']}")
    
    if market_analysis['emerging_patterns']:
        print("\n  📈 新兴热点模式:")
        for pattern in market_analysis['emerging_patterns'][:5]:
            level_emoji = {'high': '🔴', 'elevated': '🟠', 'emerging': '🟡'}.get(pattern.level, '⚪')
            print(f"    {level_emoji} {pattern.name}: {pattern.count}次提及 ({pattern.category})")
    
    if market_analysis['momentum_signals']:
        print("\n  🚀 动量上升信号:")
        for signal in market_analysis['momentum_signals'][:5]:
            momentum_emoji = {'surging': '🚀', 'rising': '📈', 'stable': '➡️'}.get(signal.momentum, '⚪')
            print(f"    {momentum_emoji} {signal.name}: +{signal.delta} (当前{signal.current})")
    
    if market_analysis['predictive_signals']:
        print("\n  🔮 预测信号:")
        for signal in market_analysis['predictive_signals'][:3]:
            conf_emoji = {'high': '🔴', 'medium': '🟠', 'low': '🟡'}.get(signal.level, '⚪')
            print(f"    {conf_emoji} {signal.name}: {signal.prediction} (置信度{signal.confidence}%)")
    
    # 2. 持仓个股热点
    print("\n" + "-"*70)
    print("💼 持仓个股热点分析")
    print("-"*70)
    
    positions = get_positions()
    if not positions:
        print("  📭 当前无持仓")
        return
    
    stock_results = []
    for pos in positions:
        print(f"\n  分析 {pos['code']} {pos['name']}...", end='')
        result = analyze_stock_hot_topics(pos['code'], pos['name'])
        stock_results.append(result)
        print(f" 热度{result.hot_score:.0f}")
        
        if result.related_news:
            print(f"    相关新闻: {len(result.related_news)}条")
            
            if result.emerging_patterns:
                print(f"    热点模式: {len(result.emerging_patterns)}个")
                for pattern in result.emerging_patterns[:2]:
                    print(f"      • {pattern.name}: {pattern.count}次")
            
            if result.momentum_signals:
                print(f"    动量信号: {len(result.momentum_signals)}个")
                for signal in result.momentum_signals[:2]:
                    print(f"      • {signal.name}: +{signal.delta}")
            
            if result.predictive_signals:
                print(f"    预测信号: {len(result.predictive_signals)}个")
                for signal in result.predictive_signals[:1]:
                    print(f"      • {signal.prediction}")
    
    # 3. 汇总
    print("\n" + "="*70)
    print("📊 热点分析汇总")
    print("="*70)
    
    # 按热度排序
    stock_results.sort(key=lambda x: x.hot_score, reverse=True)
    
    print(f"\n  持仓数量: {len(stock_results)} 只")
    print(f"  平均热度: {sum(r.hot_score for r in stock_results) / len(stock_results):.1f}")
    
    print("\n  热度排名:")
    for i, result in enumerate(stock_results, 1):
        hot_emoji = '🔥' if result.hot_score >= 50 else '📰' if result.hot_score >= 20 else '⚪'
        print(f"    {hot_emoji} #{i} {result.code} {result.name}: 热度{result.hot_score:.0f}")
    
    # 风险提示
    high_hot_stocks = [r for r in stock_results if r.hot_score >= 50]
    if high_hot_stocks:
        print(f"\n  ⚠️ 高热度关注 ({len(high_hot_stocks)}只):")
        for stock in high_hot_stocks:
            print(f"    • {stock.code} {stock.name}: {stock.summary[:60]}...")
    
    print("\n" + "="*70)


def main():
    """命令行入口"""
    import argparse
    
    parser = argparse.ArgumentParser(description='热点话题分析工具')
    parser.add_argument('--stock', '-s', help='分析特定股票代码')
    parser.add_argument('--market', '-m', action='store_true', help='仅分析市场整体热点')
    parser.add_argument('--days', '-d', type=int, default=7, help='分析天数范围')
    
    args = parser.parse_args()
    
    if args.market:
        # 仅分析市场整体
        print("\n" + "="*70)
        print("🏛️ 市场整体热点分析")
        print("="*70)
        
        market_analysis = analyze_market_hot_topics()
        print(f"\n分析新闻数: {market_analysis['total_news']}")
        
        if market_analysis['emerging_patterns']:
            print("\n📈 新兴热点模式:")
            for pattern in market_analysis['emerging_patterns']:
                print(f"  • {pattern.name}: {pattern.count}次 ({pattern.category})")
        
        if market_analysis['momentum_signals']:
            print("\n🚀 动量上升信号:")
            for signal in market_analysis['momentum_signals']:
                print(f"  • {signal.name}: +{signal.delta} (当前{signal.current})")
        
        print("\n" + "="*70)
    
    elif args.stock:
        # 分析特定股票
        code = args.stock
        name = code  # 简化处理
        
        print(f"\n分析股票: {code}")
        result = analyze_stock_hot_topics(code, name)
        
        print(f"\n热度分数: {result.hot_score:.1f}")
        print(f"相关新闻: {len(result.related_news)}条")
        
        if result.emerging_patterns:
            print("\n热点模式:")
            for pattern in result.emerging_patterns:
                print(f"  • {pattern.name}: {pattern.count}次")
        
        if result.momentum_signals:
            print("\n动量信号:")
            for signal in result.momentum_signals:
                print(f"  • {signal.name}: +{signal.delta}")
        
        if result.predictive_signals:
            print("\n预测信号:")
            for signal in result.predictive_signals:
                print(f"  • {signal.prediction} (置信度{signal.confidence}%)")
    
    else:
        # 生成完整报告
        generate_hot_topics_report()


if __name__ == "__main__":
    main()
