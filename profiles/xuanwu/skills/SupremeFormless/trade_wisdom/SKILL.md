---
name: supremeformless-trade-wisdom
description: 当需要分析交割单、提取交易经验、匹配交易模式、写入 trade_wisdom 或生成交易复盘洞察时使用；不用于记录持仓买卖。
---

# Trade Wisdom 交割单经验模块

`trade_wisdom` 从交割单或交易记录中提取经验和模式。它不修改主公持仓账务。

## 输入

- 交割单文件（PDF/CSV/文本）与时间段
- 复盘目标：样本范围、标的范围、归因粒度（策略/执行/情绪）
- 运行模式：dry-run / 持久化写库（默认先归档并校验）

## 入口

- CLI：`python -m skills.SupremeFormless.trade_wisdom`
- 命令实现：`skills/SupremeFormless/trade_wisdom/cli.py`
- 交割单解析：`skills/SupremeFormless/trade_wisdom/statement_parser.py`
- 经验提取：`skills/SupremeFormless/trade_wisdom/extractor.py`
- 写入：`skills/SupremeFormless/trade_wisdom/writer.py`

## 分流规则

用户上传交割单时必须先确认用途：

- “我的持仓操作”：不要用本模块，转 `portfolio_pool`。
- “需要分析的交割单”：使用本模块。

## 输出

- 经验条目：可复用交易模式、触发条件和复盘建议
- 交割单解析摘要：样本清单、归因标签、失败样本列表
- 报告：面向策略优化与复盘会前共享材料

## 禁止事项

- 不使用本模块直接修改 `public.portfolio_holding` / `public.stock_trades`。
- 不在未验证样本下生成交易执行动作。
- 不把历史交割单异常自动映射为固定仓位规则。

## Check

- [ ] 已确认用途是分析经验，不是记录持仓操作。
- [ ] 输出包含样本范围、胜败归因和可复用经验。
- [ ] 未修改 `public.portfolio_holding` 或 `public.stock_trades`。

## 核验清单

- [ ] 解析成功率与失败样本归因在报告中明确。
- [ ] 输出经验与原始样本可追溯（时间、文件名、标的、来源记录）。
- [ ] 未出现写库/写文件副作用与交易指令输出。
