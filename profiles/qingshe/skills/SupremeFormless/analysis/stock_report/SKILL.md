# stock_report — 个股投资研究报告生成模块

## 概述
对标券商投行标准的个股研究报告生成器。按四层架构设计：
**Data Layer → Signal Layer → Decision Layer → Report Layer**。

参考 vibe-trading `report-generate` 专业投研报告标准。

## 模块结构
```
analysis/stock_report/
├── __init__.py              # 导出 main_analyze 入口
├── SKILL.md                 # 本说明文件
├── cli.py                   # CLI 入口：python cli.py 300724.SZ
├── fetcher.py               # Data Layer：Tushare/DB/AKShare 数据获取
├── indicators.py            # Signal Base：TA-Lib + 本地指标（MA/MACD/RSI/BOLL/KDJ/CCI/ADX）
├── technical_engine.py      # Signal → 三维复合信号（趋势+均值+量价投票）
├── candlestick.py           # Signal → 15 种 K 线形态检测
├── fundamental_quality.py   # Signal → 财务质量分析（YoY/QoQ/ROE 趋势）
├── valuation.py             # Signal → 估值分析（PE-Band/PB-ROE/目标价）
├── events.py                # Signal → 公司事件驱动（财报/大宗交易）
├── wiki_context.py          # T0 Finance Wiki 上下文读取（个股页/相关概念页，只读）
└── reporter.py              # Report Layer：专业研报格式化输出
```

## 报告结构
1. **投资摘要** — 4-5 个核心结论要点
2. **Finance Wiki 知识库补充** — 读取 `finance/compiled/个股分析/<CODE>-<名称>.md` 和相关概念/复盘页，补充公司、产业链、历史事件和来源锚点
3. **核心观点** — 3 段数据支撑（估值/技术/基本面）
4. **行情与估值** — PE-Band 分位 + PB-ROE + 目标价
5. **技术分析** — 三维复合信号 + K 线形态 + 均线 + 关键价位
6. **基本面分析** — YoY/QoQ + ROE 趋势 + 财务质量评估
7. **催化剂分析** — 机构覆盖、事件驱动
8. **风险提示** — 3-5 条具体风险 + 影响程度
9. **投资建议** — 评级 + 方向 + 仓位 + 期限 + 三维评分卡

## 评级体系
| 综合评分 | 评级 |
|----------|------|
| 23-30 分 | 买入 🟢 |
| 17-22 分 | 中性 🟡 |
| 0-16 分 | 回避 🔴 |

## 技术指标
- TA-Lib（pandas 降级备选）：MA/MACD/RSI/ADX
- 本地指标库（`src/indicators/`）：BOLL/KDJ/CCI/OBV/ATR
- **复合信号**：EMA(12/26)+ADX(趋势) + BB+RSI(均值回归) + OBV+量比(量价)
- **K 线形态**：15 种（锤子线、吞没、十字星、三白兵、三乌鸦等）

## 用法
```bash
cd /path/to/SupremeFormless
source .env
venv/bin/python analysis/stock_report/cli.py 300724.SZ
```

## Finance Wiki 上下文

- 报告生成时优先读取本地 T0 知识库：`skills/rainevo/memory/MacClaw/finance/compiled/`。
- 个股页匹配：A 股 `compiled/个股分析/<CODE>-<名称>.md`，港股 `compiled/个股分析/港股/<CODE>.HK-<名称>.md`，美股 `compiled/个股分析/美股/<TICKER>.US-<名称>.md`，台湾股 `compiled/个股分析/台湾股/<CODE>.TW-<名称>.md`；相关页匹配：其他 compiled 页面中包含股票代码或名称的页面。
- Wiki 读取只做上下文补充，不写入 Wiki，不替代行情/财务/公告数据；报告必须标注路径、更新时间和来源锚点。
