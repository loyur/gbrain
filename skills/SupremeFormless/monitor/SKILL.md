---
name: supremeformless-monitor
description: 当需要处理盘中快讯抓取、持仓池命中识别、重大消息分级和飞书提醒时使用。
---

# 盘中监控模块

`monitor` 是 SupremeFormless 的盘中监控层，专注于快讯事件发现、命中匹配和提醒推送，不承担报表生成、评分与交易执行。

## 职责

- 从东方财富快讯源获取盘中快讯水位列表并补齐分页。
- 维护 `stock_pool` 水位去重状态（首跑与增量场景）。
- 匹配持仓池（主公持仓 + 模拟盘）命中，触发高优先级单条告警。
- 对未命中但疑似重大事件进行候选筛选与模型判定。
- 将告警发送到飞书并保留执行摘要（`RunSummary`）。

## 入口

- 编排：`monitor/kuaixun_monitor.py`
  - 类：`IntradayKuaixunMonitor`
  - 数据结构：`RunSummary`
  - 时间窗口入口：`is_trading_window`
- 运行脚本：`scripts/intraday_kuaixun_monitor.py` <!-- verified: file exists -->
- 数据源客户端：`monitor/kuaixun_client.py`
- 命中与判定：
  - `monitor/news_matcher.py` <!-- verified: file exists -->
  - `monitor/kuaixun_client.py` <!-- verified: file exists -->
- 状态管理：`monitor/dedup_store.py`
- 通知：`monitor/notifier.py`

## 输入

- 运行时环境参数（cron 触发、窗口时间、`--page-size`、`--state-path`、`--dry-run`）。
- DB 连接与 `.env` 配置（用于持仓池加载）。
- 可选持久化路径：`run/intraday_kuaixun_monitor/state.json`

## 输出

- stdout JSON：`RunSummary` 字典，包含抓取数、命中数、推送数、跳过原因等。
- 快讯匹配/重大新闻告警到飞书（除 `--dry-run`）。
- `run/.../state.json` 去重水位与 sent 追踪。

## 禁止事项

- 仅做推送，不落库 `news_data`。
- 不替代已有东方财富爬虫体系与其他数据源回填任务。
- 避免在此层直接改动交易参数、实盘仓位或账务。

## 验证清单

- [ ] 非交易时段默认跳过（或由 `--ignore-time` 明确覆盖）。
- [ ] 首次运行只写水位，不回放历史快讯。
- [ ] sent 记录保留期/水位更新正常（避免重复推送）。
- [ ] 错误场景（API 异常、数据异常）可降级并可复现日志。
- [ ] 仅在 `dry-run=False` 时触发外部通知。

## 与外部模块关系

- `monitor` 只消费持仓快照，不做仓位变更：
  - 输入层：`portfolio` / `portfolio_pool`（主公持仓）
  - 模拟层：`qmt`（`sf.live_trading_pool`，旧实盘/模拟池）
  - 报警层：`modules`（用于可选新闻特征评分）和 `scripts/intraday_kuaixun_monitor.py`（调度）。 <!-- verified: file exists -->

## 监控树（最小化）

- `monitor/`
  - `kuaixun_monitor.py`（主循环）
  - `kuaixun_client.py`（快讯抓取）
  - `news_matcher.py`（规则匹配）
  - `dedup_store.py`（去重和水位）
  - `notifier.py`（外部通知）
