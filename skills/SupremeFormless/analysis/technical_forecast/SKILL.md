---
name: technical_forecast
description: 技术预判 — 历史相似走势回测 + 涨跌概率预测模块（v2：量能+汉明复合相似度）
---

# technical_forecast

纯技术分析 + 历史相似走势回测（v2：含量能+汉明距离复合相似度），做明天/未来 5 天/未来 10 天的大致涨跌 + 概率预测。

## Trigger

- 主公要求对某只 A 股做"技术面预测"时
- stock_analysis 技术分析章节需要追加"历史相似走势预判"段落时（v2 准确率<55% 暂不集成）
- 需要评估个股短期方向偏向时

## 文件结构

```
analysis/technical_forecast/
├── __init__.py       # 导出 predict() 统一入口
├── cli.py            # 命令行入口
├── fetcher.py        # 数据获取（复用 stock_analysis/fetcher.py）
├── similarity.py     # 核心：历史窗口 + 复合相似度（v2：pearson_volume_hamming）
├── forecaster.py     # 概率估计 + 输出表组装
└── backtest.py       # 滚动回测 + 校准 + 基线对比
```

## 用法

```bash
cd /Users/loyuruan/.hermes/skills/SupremeFormless && source .env

# 预测（三档周期 1d/5d/10d）
venv/bin/python analysis/technical_forecast/cli.py 002600.SZ

# 指定参数
venv/bin/python analysis/technical_forecast/cli.py 002600.SZ \
    --lookback 5y --top-k 15 --threshold 3.0 \
    --similarity pearson_volume_hamming --temperature 0.10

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
| **temperature** | **0.10**（v2 调整） | softmax 温度（越小权重越集中） |
| min_similarity | 0.5 | 最低相似度阈值 |
| **similarity** | **pearson_volume_hamming**（v2 新增） | 相似度度量：`pearson` / `pearson_volume` / `pearson_volume_hamming` |

## v2 升级（vs v1）

| 维度 | v1 | v2 |
|------|----|----|
| 相似度 | 标准化皮尔逊 r | **复合**：`0.5*r_price + 0.3*r_volume + 0.2*r_hamming` |
| 温度 | 0.15 | **0.10**（高相似度权重更集中） |
| 1d 准确率 | 48-53% | **51-55%**（+2-3pp） |
| 相似度均值 | 0.55-0.59 | 0.49-0.52（基本持平） |

⚠️ 002600 10d 方向 v1/v2 反转（v1 偏空 54% → v2 偏多 59%）——模型不稳定信号，**不要据此操作**

## Pitfall

1. **排除自身窗口**：build_candidate_windows 自动排除末尾 40 行（当前窗口 + 前后 20 日）
2. **lookahead 防护**：回测日 t 只能用 t 之前数据
3. **最低相似度**：top-1 < 0.5 返回"形态罕见，预判不可靠"
4. **停牌排除**：涨跌幅 > 50% 的异常窗口自动过滤
5. **自动截断**：K 自动截断到 max(K, 相似度 > 0.6 的案例数)
6. **不构成投资建议**：所有输出含标准免责区块
7. **v2 方向反转风险**：量能+汉明权重改变可能导致 10d 方向判断不稳定，参考 v1/v2 双结果取交集
8. **回测覆盖**：200 日滚动回测仅覆盖 2025-07 ~ 2026-05（A 股震荡市），趋势市表现未知
