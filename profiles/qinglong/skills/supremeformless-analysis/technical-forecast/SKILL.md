---
name: technical-forecast
description: 技术预判 — 历史相似走势回测模块。覆盖 cli.py 调用、回测、pitfall 排查。自动支持 A 股/港股/美股（复用 stock_report/fetcher.fetch_daily 多市场路由）。
---

# technical-forecast

纯技术分析 + 历史相似走势回测（标准化皮尔逊 r），做 1d/5d/10d 涨跌概率预测。

## Trigger

需要跑个股技术预判或回测验证时。

## 用法

```bash
cd /Users/loyuruan/.hermes/skills/SupremeFormless && source .env
venv/bin/python analysis/technical_forecast/cli.py <CODE>
venv/bin/python analysis/technical_forecast/backtest.py <CODE> --period 200 --output outputs/backtest_<CODE>.md
```

## 核心文件

- `analysis/technical_forecast/cli.py` — 入口
- `analysis/technical_forecast/fetcher.py` — 复用 stock_report/fetcher.fetch_daily（多市场路由：A 股/港股/美股）
- `analysis/technical_forecast/similarity.py` — 皮尔逊 r + min-max 归一化
- `analysis/technical_forecast/forecaster.py` — softmax 加权概率 + 期望收益
- `analysis/technical_forecast/backtest.py` — 200 日滚动回测 + 3 基线对比

## Pitfall

1. 排除当前窗口 + 前后 20 日（lookahead bias 防护）
2. top-1 相似度 < 0.5 → 直接返回"形态罕见"
3. 涨跌幅 > 50% 窗口排除（停牌后复牌异常）
5. **港美股数据依赖**：港股走 Tencent HTTP（无 qfq，长线回测精度略降），美股走 yfinance（需联网）→ Tencent 实时兜底。港美股估值/financials 数据源暂缺。
6. 标准免责声明必出
