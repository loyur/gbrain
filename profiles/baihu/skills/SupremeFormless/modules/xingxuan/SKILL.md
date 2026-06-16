---
name: supremeformless-xingxuan
description: 当需要执行星选资讯分析、从知识星球/韭研公社信息中筛选高价值 A 股线索、进行个股 PnL/技术复核并输出推荐前五时使用。
---

# 星选模块

星选从知识星球、韭研公社等信息源中提炼高价值个股线索，做信息价值评分和个股复核，输出关注建议。它是决策辅助，不直接下单。

## 流程

1. 从 `news_data` 读取目标日期的知识星球/韭研公社记录。
2. 预处理：超短/弱内容预筛跳过 LLM，其余生成 LLM 摘要片段（head+stock邻近段+tail）。
3. 调用统一 LLM 链（MiMo v2.5 优先，玄武本地 oMLX fallback，MiniMax 兜底）对信息做结构化提炼，输出信息分。
4. 筛选信息分不低于 70 的高价值信息。
5. 提取并规范化股票代码。
6. 调用 PnL / 技术相关评分做个股复核。
7. 计算综合分并输出前 5 只优先关注个股。

## 数据与依赖

- Database：`postgresql://postgres@127.0.0.1:5432/supremeformless`
- 数据表：`news_data`
- 主脚本：`skills/SupremeFormless/modules/xingxuan/xingxuan_analyzer.py`
- Cron 名称：`星选资讯分析`
- Cron 入口：`exec:bash /Users/loyuruan/.hermes/workspace/skills/SupremeFormless/modules/xingxuan/run_xingxuan.sh`
- Cron 运行约定：保留 OpenClaw 调度，但使用 `lightContext: true`、`toolsAllow: ["exec"]`、`delivery.mode=none`，避免长日志进入 agent 上下文。
- 输出目录：`logs/supremeformless/xingxuan/`
- Cron 日志：`logs/supremeformless/xingxuan/cron.log`
- 模型：`mimo/mimo-v2.5`；`wiki-local/openclaw-smallcode-qwen36-27b-mtp` 为本地 fallback；`minimax/MiniMax-M2.7` 为兜底

## 运行

```bash
cd /Users/loyuruan/.hermes/workspace
skills/SupremeFormless/venv/bin/python skills/SupremeFormless/modules/xingxuan/xingxuan_analyzer.py
skills/SupremeFormless/venv/bin/python skills/SupremeFormless/modules/xingxuan/xingxuan_analyzer.py --date 2026-04-20
skills/SupremeFormless/venv/bin/python skills/SupremeFormless/modules/xingxuan/xingxuan_analyzer.py --date 2026-04-20 --dry-run
```

## 输出

Markdown 表格至少包含：排名、股票代码、股票名称、信息分、复核分、综合分、推荐理由。

## 禁止事项

- 不直接下单。
- 不替代主公最终买卖决策。
- 不因信息分高而跳过行情/技术/PnL 复核。
- 不使用无后缀股票代码。

## Check

- [ ] 已确认目标日期和数据源。
- [ ] 信息分低于 70 的记录未进入后续推荐。
- [ ] 股票代码已规范化为 `XXXXXX.SH` / `XXXXXX.SZ`。
- [ ] 输出是关注建议，不包含自动委托动作。
