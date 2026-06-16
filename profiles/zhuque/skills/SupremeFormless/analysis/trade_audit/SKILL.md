# trade_audit — 交易行为审计模块

## 概述
独立的交易行为审计模块，分析交易记录，检测行为偏差并生成结构化的审计报告。
参考 vibe-trading 的 analyze_trade_journal + behavioral-finance 思路实现。

## 目录结构
```
analysis/trade_audit/
├── __init__.py       # 导出 main_audit 函数
├── SKILL.md          # 本说明文档
├── fetcher.py        # 从 DB 拉取交易/持仓数据
├── metrics.py        # 交易统计指标（胜率、盈亏比、持仓分布）
├── behaviors.py      # 行为偏差检测（处置效应、过度交易、追涨杀跌、集中度）
├── shadow.py         # 影子账户：盈利模式提取（>5%收益交易分析）
├── roundtrip.py      # 交易回合清洗（FIFO 配对）
├── reporter.py       # 报告生成（结构化 Markdown）
└── cli.py            # CLI 入口
```

## 用法
```bash
cd /path/to/SupremeFormless
source .env
venv/bin/python analysis/trade_audit/cli.py
```

## 行为偏差检测
1. **处置效应**：盈利票持有短 vs 亏损票持有长
2. **过度交易**：日/周交易频次分析
3. **追涨杀跌**：买入/卖出方向与描述分析
4. **集中度风险**：单票持仓占比、最大亏损

## 数据来源
- stock_trades 表（2644+ 条交易记录）
- portfolio_holding 表（当前持仓）
- portfolio_holding_history 表（历史持仓）
- trade_wisdom 表（外部交易智慧记录）
