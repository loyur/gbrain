---
name: technical_forecast
description: 技术预判 — 历史相似走势回测 + 涨跌概率预测模块
---

# technical_forecast

纯技术分析 + 历史相似走势回测，做明天/未来 5 天/未来 10 天的大致涨跌 + 概率预测。

## Trigger

- 主公要求对某只 A 股做"技术面预测"时
- stock_report 技术分析章节需要追加"历史相似走势预判"段落时
- 需要评估个股短期方向偏向时

## 文件结构

```
analysis/technical_forecast/
├── __init__.py       # 导出 predict() 统一入口
├── cli.py            # 命令行入口
├── fetcher.py        # 数据获取（复用 stock_report/fetcher.py）
├── similarity.py     # 核心：历史窗口构建 + 标准化皮尔逊 r
├── forecaster.py     # 概率估计 + 输出表组装
└── backtest.py       # 滚动回测 + 校准 + 基线对比
```

## 用法

```bash
# 预测（三档周期 1d/5d/10d）
cd /path/to/SupremeFormless && source .env
venv/bin/python analysis/technical_forecast/cli.py 002600.SZ

# 指定参数
venv/bin/python analysis/technical_forecast/cli.py 002600.SZ --lookback 5y --top-k 15 --threshold 3.0

# 回测
venv/bin/python analysis/technical_forecast/backtest.py 002600.SZ --period 200 --output outputs/backtest_002600.md
```

## 核心参数

| 参数 | 默认 | 说明 |
|------|------|------|
| window | 20 | 近期匹配窗口长度（交易日） |
| top_k | 10 | 最相似案例数 |
| lookback | 3y | 历史检索范围 (1y/3y/5y) |
| threshold | 2.0% | 涨跌分类阈值 |
| temperature | 0.15 | softmax 温度（越小权重越集中） |
| min_similarity | 0.5 | 最低相似度阈值 |

## Pitfall

1. **排除自身窗口**：build_candidate_windows 自动排除末尾 40 行（当前窗口 + 前后 20 日）
2. **lookahead 防护**：回测日 t 只能用 t 之前数据
3. **最低相似度**：top-1 < 0.5 返回"形态罕见，预判不可靠"
4. **停牌排除**：涨跌幅 > 50% 的异常窗口自动过滤
5. **自动截断**：K 自动截断到 max(K, 相似度 > 0.6 的案例数)
6. **不构成投资建议**：所有输出含标准免责区块
