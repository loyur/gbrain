# Tushare SDK → MCP 优先迁移梳理

## 结论

- 新增 `skills/SupremeFormless/data/tushare_mcp_client.py`，统一封装 MCP `tools/call`，失败自动降级到原 SDK/HTTP fallback，返回 `list[dict]`。
- `data/pipeline/update_tushare.py` 已迁移为 MCP 优先；原直接 HTTP 请求逻辑保留为 `call_tushare_sdk_fallback()`。通用默认 fallback 顺序为 Python SDK → HTTP。
- 高频/核心评分与报告调用点已迁移：单票评分 `query_single_stock.py`、盘后复盘交易日判断 `daily_market_review.py`、星选回测行情拉取 `xingxuan_validate.py`。

## SDK / Tushare 调用点清单

| 文件 | 接口 | 使用场景 | 优先级 | 迁移状态 |
|---|---|---|---|---|
| `data/pipeline/update_tushare.py` | `stock_basic`, `trade_cal`, `daily`, `adj_factor`, `daily_basic`, `fina_indicator`, `forecast`, `disclosure_date`, `concept`, `concept_detail`, `index_daily`, `index_weight`, `top_list`, `top_inst`, `dc_hot`, `ths_hot`, `repurchase`, `limit_list`, `cyq_chips`, `cyq_perf`, `broker_recommend`, `block_trade`, `ths_index`, `ths_daily`, `moneyflow`, `moneyflow_hsgt` 等 | cron 主入口 / 批量入库 / 高频核心 | 高频核心 | 已迁移为 MCP 优先，原 HTTP fallback 保留 |
| `scripts/backtest_buy_strategy.py` | 通过 `update_tushare.call_tushare()` 动态调用 `daily` / `index_daily` | 回测脚本，本地 DB 缺失时补拉行情 | 中频辅助 | 继承 `update_tushare.call_tushare()`，已 MCP 优先 |
| `scripts/scoring/query_single_stock.py` | `daily` | 单票查询评分，AkShare 失败时拉 Tushare 日线 | 高频核心（交互查询） | 已迁移为 `call_tushare("daily")` |
| `qmt/scripts/daily_market_review.py` | `trade_cal` | 21:12 盘后复盘 cron：判断明天是否交易日 | 高频核心（cron） | 已迁移为 `call_tushare("trade_cal")` |
| `backtest/strategies/xingxuan_validate.py` | `index_daily`, `daily`, SDK `pro_bar` | 星选推荐回测/验证脚本 | 低频辅助 | `index_daily` / `daily` 已 MCP 优先；`pro_bar` 保留为复权行情 SDK fallback |
| `core/settings.py` | `TUSHARE_URL`, `get_tushare_token()` | 配置/凭证入口 | 基础设施 | 无 SDK 调用，无需迁移 |
| `src/flow/parallel_fetch.py` | 字符串数据源名 `tushare` | 并行数据源定义 | 辅助 | 未发现 SDK/API 调用 |

## 适配层设计要点

- MCP 调用：POST JSON-RPC 到 `/mcp/?token=...`，method=`tools/call`，params=`{"name": api, "arguments": kwargs}`。
- 返回解析：兼容 MCP `content[].text` 中 JSON 字符串、Tushare HTTP `data.fields/items`、`list[dict]`。
- fallback：MCP 出错后调用注入的 fallback；默认 fallback 为 Python SDK，SDK 不可用时再走 Tushare HTTP 协议。`update_tushare.py` 注入原直接 HTTP 实现，保留既有并发/限流节奏。
- 日志脱敏：所有异常日志通过 `_mask_token()` 处理，不输出 token。
- 异常处理：识别权限/积分错误、超时、429、网关错误等；MCP retry 后仍失败则 fallback。
- 空数据：正常返回 `[]`，不抛异常，保持原调用语义。

## 风险/备注

- `xingxuan_validate.py` 原 `pro_bar(adj="hfq")` 是复权行情；MCP 没有等价 `pro_bar` 工具时，先用 MCP `daily`，空数据时保留 SDK `pro_bar` fallback。
- 未新增 cron、未修改持久配置，不改变原调度入口。
