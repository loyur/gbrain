---
name: supremeformless-sentiment
description: 当需要扫描 SupremeFormless 市场情绪、散户情绪、新闻情绪、微博情绪、雪球个股情绪、热点主题或情绪报告原材料时使用。
---

# Sentiment 情绪模块

`sentiment` 提供市场情绪、散户情绪和新闻情绪原材料，供评分与报告使用。情绪分是辅助信号，不单独构成交易指令。

## 输入

- 扫描类型：市场情绪、微博情绪、雪球个股情绪、韭研文章情绪
- 时间范围：默认交易日窗口，可按 `--date` / `--days` 指定区间
- 目标池：默认来自持仓与模拟池，支持 `include_recommended=True` 附加推荐池
- 环境依赖：CDP 登录态（雪球）与反爬组件状态（`anti_crawl.py`）

## 输出

- 原始情绪快照：`sf.stock_social_sentiment` 的 `bullish/bearish/neutral/sentiment_score/sentiment_label`
- 融合情绪接口：`get_fused_portfolio_sentiments()`
- 调度可观测性：`crawler-status.json` 与定时任务日志中的抓取成功率、解析报错与空样本归因

## 入口

- 市场情绪扫描：`skills/SupremeFormless/sentiment/market_sentiment_scan.py`
- 微博情绪扫描：`skills/SupremeFormless/sentiment/weibo_sentiment_scan.py`
- 雪球个股情绪：`skills/SupremeFormless/sentiment/xueqiu_sentiment.py`
- 韭研个股情绪：`skills/SupremeFormless/sentiment/jiuyan_sentiment.py`
- 雪球×韭研融合情绪：`skills/SupremeFormless/sentiment/fused_sentiment.py`
- 新闻情绪批处理：`skills/SupremeFormless/scripts/scoring/batch_news_sentiment.py`
- 报告格式：`skills/SupremeFormless/references/report_formats.md`

## 禁止事项

- 不直接把情绪当交易依据；必须经 `scoring/modules/strategies` 复核后进入决策。
- 不在 parse_error 未核实时把抓取 0 条当作“无情绪事件”。
- 不在未经授权状态下维持雪球 CDP 常驻；按需启动/回收。

## 雪球个股情绪 (xueqiu_sentiment.py)

通过 CDP 浏览器爬取雪球个股讨论页（SSR 内容），逐帖做情绪评分后写入
`sf.stock_social_sentiment` 表。

**数据表**：`sf.stock_social_sentiment`
| 字段 | 说明 |
|------|------|
| ts_code | 股票代码（如 301123.SZ） |
| trade_date | 交易日期 |
| source | 来源（xueqiu） |
| total_posts | 总帖子数 |
| relevant_posts | 关联帖子数 |
| bullish/bearish/neutral | 看多/看空/中性帖数 |
| sentiment_score | 情绪分（-100~+100） |
| sentiment_label | 标签（strongly_bullish/bullish/neutral/bearish/strongly_bearish） |
| topics | 热点关键词 |
| sample_comments | 采样评论 |

**定时任务**：
- 已并入内容爬虫统一入口 `scripts/crawling/run_all.sh` <!-- verified: file exists -->
- 11:40（工作日内容爬虫窗口）— 午盘前扫描
- 20:00（工作日内容爬虫窗口）— 收盘后扫描

**股票池来源**：`sentiment/portfolio_stocks.py` 默认从 `public.portfolio_holding`（主公持仓池）+ `sf.live_trading_pool`（旧实盘/模拟池）读取；DB 不可用或为空时回退到历史硬编码列表。推荐池只在调用方显式传入 `include_recommended=True` 时附加。

**稳定性与诊断**：
- 雪球 Chrome/CDP 不要求平时常驻；`scripts/crawling/run_all.sh` 在工作日午间/晚间窗口后置调用 `scripts/crawling/run_xueqiu.sh`，由后者通过 `xueqiu_cdp_start.sh` / `xueqiu_cdp_stop.sh` 在爬虫窗口按需启动并回收专用 Chrome profile 与 proxy。 <!-- verified: run_all.sh and run_xueqiu.sh both exist -->
- CDP proxy 需支持 `/wait` 与 `/html`：抓取个股页后先等待 feed selector，避免 JS 尚未渲染时误判为空。
- feed selector 全部失效时记录 `parse_error`，诊断信息包含页面 title、url、HTML hash、HTML 长度和正文样本；该错误会写入 `crawler-status.json`，不再伪装成成功的 0 条数据。
- 情绪判断默认使用关键词规则；若环境安装 `vaderSentiment`，会叠加 VADER compound score，安装失败时自动回退关键词规则，不作为硬依赖。

## 韭研个股情绪 (jiuyan_sentiment.py)

复用 `data/crawlers/jiuyan_crawler.py` 的列表/详情抓取能力，批量抓取韭研文章后，**只保留 `stock_list` 明确包含持仓/模拟盘股票代码的文章**，做情绪统计并写入同一张表：

- 数据表：`sf.stock_social_sentiment`
- source：`jiuyan`
- 过滤口径：`stock_list.code` 归一化后匹配 `SZ301123/SH600198/...`

## 雪球×韭研融合情绪 (fused_sentiment.py)

从 `sf.stock_social_sentiment` 读取当日 `source in ('xueqiu','jiuyan')` 的个股情绪，按来源加权融合：

- xueqiu：0.6（更实时、讨论频率更高）
- jiuyan：0.4（文章更深度、频率更低）

融合结果不另建表，作为报告读取接口：`get_fused_portfolio_sentiments()`。

**集成点**（仅影响持仓池个股，不参与常规评分）：
- 融合报告：`sentiment/evening_report_fused.py` — 独立「雪球×韭研持仓个股情绪」章节
- 盘后复盘：`qmt/scripts/daily_market_review.py` — 市场情绪后追加融合个股情绪段
- 午盘简报：`qmt/scripts/midday_plan.py` — 模拟盘持仓后追加融合情绪段

## 模块树（最小）

```text
sentiment/
  |-- market_sentiment_scan.py
  |-- weibo_sentiment_scan.py
  |-- xueqiu_sentiment.py
  |-- jiuyan_sentiment.py
  |-- fused_sentiment.py
  |-- portfolio_stocks.py
  `-- batch_news_sentiment.py
```

## 检查清单

- [ ] 已确认样本来源、样本数量和日期范围。
- [ ] 输出包含看多/看空/中性比例或可解释标签。
- [ ] 情绪结论不直接转化为下单动作。
- [ ] 雪球 CDP 爬虫确认专用 Chrome profile 已登录；默认无需手工保持 Chrome/CDP proxy 常驻，`run_all.sh` 后置调用的 `run_xueqiu.sh` 会按需启动。
- [ ] 雪球抓取若为 0 条，先查看是否为 `parse_error` 或 selector 结构变更，而不是直接视为无讨论。
- [ ] 已接入 anti_crawl.py 反爬工具：UA 轮换、随机延迟、CDP 连接健康检查。

## 核验清单

- [ ] 情绪采集与入库路径闭环（输入 → 扫描 → 入库 → 融合）完整且可复现。
- [ ] 融合情绪与常规评分链路是独立输入，不直接覆盖评分主链路。
- [ ] 同日重复运行可对齐 `sf.stock_social_sentiment` 并保持可追溯日志。
