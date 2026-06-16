---
name: supremeformless-data
description: 当需要处理 SupremeFormless 数据采集、爬虫、新闻/研报/财联社/知识星球/韭研公社数据同步、数据新鲜度或 crawler 排障时使用。
---

# Data 数据模块

`data` 负责外部数据采集、同步和新鲜度监控，为评分、报告、星选和复盘提供原材料。

## 入口

- 爬虫统一调度：`scripts/crawling/run_all.sh` — 5 个 cron slot 入口（子夜/盘前/午间/盘后/晚间），带全局 flock 防重入
- 轻量增量调度：`scripts/crawling/run_lightweight.sh` — 14:00 轻量入口，只跑 `jiuyan` / `sina_finance` / `eastmoney_report`
- 雪球/浏览器阶段：`scripts/crawling/run_all.sh` 后置调用 `scripts/crawling/run_xueqiu.sh` — 工作日午间/晚间内容爬虫窗口执行，内存预检 + lock 防重入
- 浏览器后端基准：`scripts/crawling/benchmark_browser_backends.py` — 对比 Chrome CDP proxy / Camofox / CloakBrowser 的 RSS、耗时、成功率（`--cloakbrowser` 标志启用 CloakBrowser）
- 爬虫管理：`skills/SupremeFormless/data/pipeline/crawler_manager.py`
- 共享反爬工具：`skills/SupremeFormless/data/crawlers/anti_crawl.py`
- 可选 Scrapling 试点：`skills/SupremeFormless/data/crawlers/scrapling_adapter.py` — 仅通过外部 `SCRAPLING_PYTHON` 子进程启用，不安装进主 venv；用于选择器漂移站点的小范围 fallback
- 入库前 8B 预处理：`skills/SupremeFormless/data/crawlers/llm_preprocess.py` — 默认 `loyu-qwen3-8b`，只写 `extended_fields.llm_preprocess` / `llm_preprocess_8b` 等结构化元数据，不改正文/标题；失败不阻断入库
- 发帖前 27B 清洗：同一模块提供 `clean_text_for_forwarding()`，由 `scripts/crawling/run_forward_zsjx.sh` 默认开启；只清理乱码、HTML/知识星球残留标签、重复空行和无用按钮文案，不做摘要、不新增事实
- Tushare 数据更新：`skills/SupremeFormless/data/pipeline/update_tushare.py` — 日频同步（MCP 优先 + SDK fallback）

### 爬虫列表

| 数据源 | 爬虫 | 手段 |
|--------|------|------|
| 知识星球 | `zsxq_cli_crawler.py`（Browser Relay）/ `zsxq_api_crawler.py`（API） | httpx + MCP/HTTP |
| 韭研公社 | `jiuyan_crawler.py` | httpx（APP API）+ CloakBrowser（登录）于 WAF 封禁时用 |
| 新浪财经 | `sina_finance_news_crawler.py` | async httpx + crawl4ai fallback |
| 东方财富研报 | `eastmoney_report_crawler.py` | async httpx 指数退避重试 |
| 发现报告 | `fxbaogao_crawler.py` | CloakBrowser（humanize 默认开启，登录态持久化） |
| Tushare 更新 | `pipeline/update_tushare.py` | 日频同步（MCP 优先 + SDK fallback） |
| 问财 | `iwencai_crawler.py` | 按需查询 |
| 雪球情绪 | `sentiment/xueqiu_sentiment.py` | CloakBrowser（C++ 源码级指纹修改） |

### Tushare 数据架构

**调用链路**：`call_tushare_mcp_first()` → MCP 服务 → 失败/不可用时 → `call_tushare_sdk_fallback()` 直接 HTTP

- **MCP 优先**：通过 `skills/SupremeFormless/data/tushare_mcp_client.py` 调用本地 MCP 服务，统一接口、自动字段映射
- **SDK fallback**：MCP 不可用时回退到直接 HTTP 请求（保留原 `urllib` 逻辑），含 3 次指数退避重试
- **权限错误处理**：fallback 中检测 Tushare 返回的权限错误（`code` 为负数，如 `-200`），记录 `LOGGER.warning` 而非静默吞没

## 内容爬虫 IP 池

- 可选代理池文件：`skills/SupremeFormless/config/crawler_ip_pool.txt`，一行一个代理；仅韭研公社与雪球爬虫读取，新浪财经、东方财富研报等保持直连。
- 示例文件：`skills/SupremeFormless/config/crawler_ip_pool.example.txt`。
- 支持动态 IP 源：`CRAWLER_IP_POOL_SOURCE_URL`；本地池为空时自动拉取一个代理，可用 `CRAWLER_IP_POOL_AUTH_KEY` / `CRAWLER_IP_POOL_AUTH_PASSWORD` 拼接账密代理，探测通过才给韭研公社/雪球使用，探测失败返回 `None` 并直连。
- 动态源默认有效期按 `CRAWLER_IP_POOL_TTL_SECONDS=21600` 缓存；探测失败按 `CRAWLER_IP_POOL_FAILURE_TTL_SECONDS=300` 短缓存，避免每个请求反复拉取坏 IP。默认探测地址为 `https://test.ipw.cn`，可用 `CRAWLER_IP_POOL_TEST_URL` 覆盖。
- 支持环境变量：`CRAWLER_IP_POOL_FILE`、`CRAWLER_IP_POOL`、`CRAWLER_PROXY_LIST`、`PROXY_LIST`。
- 支持格式：`host:port`、`http://host:port`、`http://user:password@host:port`。
- 韭研公社公开页支持 GitHub 免费代理源作为最后兜底，仅在无认证 Cookie/登录态时启用；禁止把账号密码、登录 Cookie 通过免费代理发送。可用 `CRAWLER_FREE_PROXY_MAX_CANDIDATES`、`CRAWLER_FREE_PROXY_TEST_TIMEOUT`、`CRAWLER_FREE_PROXY_TTL_SECONDS` 调整探测数量、超时和缓存。

### Tushare 数据源列表（21 个扩展表）

| 优先级 | 表名 | 说明 | 主键 |
|--------|------|------|------|
| P0 | `stock_suspend` | 停牌/复牌信息 | `(ts_code, suspend_date)` |
| P0 | `hsgt_top10` | 沪深股通十大成交 | `(trade_date, ts_code, market_type)` |
| P0 | `hs_const` | 沪深成分股 | `(ts_code, hs_type, in_date)` |
| P0 | `limit_list_ths` | 同花顺涨停池 | `(trade_date, ts_code)` |
| P0 | `limit_step` | 连板梯队 | `(trade_date, ts_code)` |
| P0 | `index_classify` | 指数分类 | `(level, c_name, index_code)` |
| P0 | `index_member_all` | 指数成分全量 | `(index_code, con_code)` |
| P0 | `ths_member` | 同花顺概念成分 | `(ts_code, concept_code)` |
| P0 | `moneyflow_ind_ths` | 同花顺行业资金流向 | `(trade_date, industry_code)` |
| P0 | `moneyflow_ind_dc` | 东方财富行业资金流向 | `(trade_date, industry_code)` |
| P0 | `moneyflow_mkt_dc` | 东方财富市场资金流向 | `(trade_date, market)` |
| P0 | `dc_concept` | 东方财富概念列表 | `(code, name)` |
| P0 | `dc_concept_cons` | 东方财富概念成分 | `(ts_code, concept_code)` |
| P1 | `ggt_top10` | 港股通十大成交 | `(trade_date, ts_code, market_type)` |
| P1 | `margin_secs` | 融资融券标的 | `(ts_code, exchange_id)` |
| P1 | `express` | 业绩快报 | `(ts_code, ann_date, end_date)` |
| P1 | `fina_audit` | 财务审计意见 | `(ts_code, end_date)` |
| P1 | `stock_company` | 上市公司基本信息 | `(ts_code)` |
| P1 | `new_share` | 新股列表 | `(ts_code, ipo_date)` |
| P1 | `report_rc` | 券商盈利预测 | `(ts_code, report_date, org_name, report_title)` |
| P1 | `research_report` | 券商研究报告 | `(trade_date, title, inst_csname)` |

**交易日历与缺口补数**：
- 本地交易日历镜像表：`trade_calendar(exchange, cal_date, is_open, pretrade_date)`；补数前先用 Tushare `trade_cal` 更新，再取 `cal_date <= today AND is_open=1` 的最大值作为最新交易日。
- 非交易日补缺口时不要直接跑主 `main()`，因为主流程会跳过行情类更新；应按缺口调用 `update_daily` / `update_adj_factor` / `update_daily_basic` / `update_index_daily` / `update_moneyflow` / `update_stock_limit_list` / P0/P1 对应 updater。
- `ggt_top10` 需按 `trade_date` 逐日调用；`start_date/end_date` 会触发 Tushare 参数校验失败。
- `new_share` 使用 `(ts_code, ipo_date)` 作为主键；历史库若仍是 `(ts_code)`，`update_new_share()` 会修正主键后再补数。
- `ths_member` 是概念成分维表，可能长时间静默运行；它不作为“最新交易日”行情新鲜度判断项。

### 调度与反爬优化

`anti_crawl.py` 提供跨爬虫共享的反爬工具（所有 HTTP 爬虫已接入）：

- **UA 轮换**：10+ 种不同浏览器/系统的 User-Agent 池
- **随机延迟**：请求间随机间隔（1.5-3s），避免固定间隔被识别
- **韭研爬虫频率优化（2026-05-27）**：
  - 列表延迟：`(4.0, 9.0)` 秒
  - 详情延迟：`(10.0, 22.0)` 秒
  - 冷却周期：每 12 次请求后冷却 90-180 秒
  - 并发：串行（max_concurrency=1）
  - SSR 重试：2 次 × 10-20s（之前 CDN 返回 403 是因多轮补跑 + 旧 bug 叠加，非计划内 5 次/天的问题）
- **指数退避重试**：3 次重试，2/4/8s 递增，区分网络错误和 HTTP 429/403
- **滑动窗口限速**：RateLimiter 类，限制每分钟最多 N 次请求
- **代理读取**：若配置代理列表则自动轮换
- **请求头 jitter**：Accept-Language、Sec-Ch-Ua 等头顺序随机化

**浏览器爬虫优化**（xueqiu 在 run_all.sh 后置阶段运行 / fxbaogao 在常规内容组运行）：

*Scrapling — 隔离试点（默认关闭）：*
- 主 venv 不安装 Scrapling，避免其 `lxml` / Playwright 约束影响 Crawl4AI；需要试点时设置 `SCRAPLING_PYTHON=/path/to/scrapling-venv/bin/python`。
- 入口：`CrawlerManager.run_scrapling_fallback()` → `scrapling_adapter.py` → 外部 `scrapling_worker.py`，返回统一 `html/text/title/links/selectors/status/backend` 字典。
- 使用边界：只用于页面可访问但 CSS/XPath 经常漂移的站点；强登录/WAF 站点仍优先 CloakBrowser，普通动态页仍优先 Crawl4AI。

*雪球 — CloakBrowser（2026-05-18 迁移完成）：*
- 后端：`from cloakbrowser import launch` — C++ 源码级指纹修改的 Chromium，drop-in Playwright 替换
- 人机化：`humanize=True`（默认开启），Bézier 曲线鼠标轨迹 + 逐字打字延迟
- 链路：`run_xueqiu.sh` → `xueqiu_sentiment.py`（直接启停 browser，无外部进程依赖）
- 已移除：`xueqiu_cdp_start.sh`、`xueqiu_cdp_stop.sh`（不再需要 Chrome profile + CDP proxy 外部管理）
- 保留：lock 防重入、随机 jitter、内存预检、cooldown（逻辑在 `run_xueqiu.sh`）
- 雪球结构诊断：feed selector 失效时记录 `parse_error` 和页面快照摘要，避免把页面结构变化误判为成功抓取 0 条

*Camofox — 评估暂停：*
- 下载失败（CLI 卡死），CloakBrowser 已满足需求，不再推进 Camofox

*韭研登录 — CloakBrowser（2026-05-27 改造完成）：*
- 后端：`from cloakbrowser import launch_async`，替换原 Playwright 方案
- 触发条件：WAF/Cloudflare 检测到 Puppeteer/Playwright 指纹时，改用 CloakBrowser 手动登录
- 登录方式：弹出 CloakBrowser 窗口后人工操作，捕获 Cookie 文件持久化
- 日常公开内容爬取仍用 httpx（APP API），不经过浏览器

*fxbaogao — CloakBrowser（2026-05-18 迁移完成）：*
- 后端：`from cloakbrowser import launch_async`，humanize 默认开启，storage_state 兼容
- 登录态持久化：`FXBAOGAO_STORAGE_STATE_PATH` 缓存，7 天有效期
- 登录态过期自动重登：检测"登录"关键词，调用 `/api/user/login` + `page.evaluate`
- 详情抓取：通过 `page.evaluate` 发 fetch 请求（避免 goto 中断并发），5 并发信号量

*已移除的 CDP 链路：*
- `chrome_cdp_proxy.py` 不再用于雪球和 fxbaogao（两个爬虫都已迁到 CloakBrowser）
- `xueqiu_cdp_start.sh`、`xueqiu_cdp_stop.sh` 不再需要

**并发调度**（run_all.sh）：
- HTTP/API 组：最多 3 个并行（& + wait），降低总耗时
- CDP/browser 阶段：雪球在 HTTP/PDF 工作者结束后后置执行，只在工作日午间/晚间内容爬虫窗口运行，避免与高吞吐内容抓取抢资源
- 转发阶段：`forward-zsjx` 已从 `run_all.sh` 拆出，后续独立低频调度
- 发现报告：详情抓取前按 `docId` 生成 `msg_id=fxbaogao:{docId}` 查库，已存在记录直接跳过，避免重复详情抓取和预处理
- 去重策略：`jiuyan` / `sina_finance` / `eastmoney_report` 均在详情或 PDF 抓取前查 `news_data.msg_id`；`zsxq` 按页入库并在连续命中已存在 topic 后停止翻页；`xueqiu` 按 `sf.stock_social_sentiment(ts_code, trade_date, source)` 跳过今日已完成股票。
- 每个爬虫独立超时 900s（cron 级别，2026-05-27 从 1800s 下调，避免单任务阻塞排期）
- 爬虫 cron 使用 `qingshe` agent（sessionTarget=isolated），5 个独立 slot：子夜 00:00 / 早间 08:00 / 午间 11:40 / 盘后 16:02 / 晚间 20:04
- 内容入库前统一走 8B 轻量预处理；本机文件锁保证并行爬虫按序调用本地预处理模型。可用 `SF_CRAWLER_PREPROCESS_ENABLED=0` 临时关闭，`SF_CRAWLER_PREPROCESS_MODEL` 覆盖模型。默认后端为 `SF_CRAWLER_PREPROCESS_BACKEND=mlx`，不再依赖 Ollama。

**Tushare 更新调度**：
- 主日更：18:05 `scripts/run_tushare_group.sh core_daily_all` 调用 `data/pipeline/update_tushare.py`
- 扩展日更：18:05 `run_tushare_group.sh core_daily_all` 会在主日更内执行 P0/P1 扩展表更新
- 补跑方式：`--extensions-only` 模式仅用于手动补跑 21 个 P0/P1 扩展表；评分调池任务不应触发 Tushare 更新

## 数据查询优先级

SupremeFormless 查询任何数据时，按下述优先级从高到低依次查找：

1. **T0 — Finance Wiki 知识库**（本机 `MacClaw/finance/compiled/`）
   - 个股信息、行业概念、公司基本面、产业链关系等 solid 知识
   - 入口：`python3 -m skills.rainevo.cli recall "<query>"` 或 `python3 -m skills.rainevo.cli search "<query>"`
   - 个股页：`compiled/个股分析/<stock_code>-<stock_name>.md`
   - 概念页：`compiled/<大类>/<概念>.md`
   - **核心原则：Wiki 有准确信息时，不得跳过直接查外部 API**
2. **T0.5 — 本地数据库**（PostgreSQL `supremeformless` 下的行情/财务/资金流向表）
3. **T1 — Tushare / 外部 API**（实时行情、最新财务公告）
4. **T2 — 网页搜索**（仅当上述层级全部缺失时使用）

以上层级应在查询结论中注明数据来源。

## 规则

- 采集任务只写数据原材料，不直接改持仓、评分阈值或实盘委托。
- 报告或评分前必须确认数据新鲜度；过期数据要明确标注或拒绝生成。
- 爬虫认证信息不得写入日志；知识星球 token 等只从环境或 Keychain/secret 读取。

## 输入

- 数据源类型：HTTP/API/SQL/Browser 采集目标
- 时间范围：单日、回补区间、交易日历窗口
- 目标表名：`public.news_data`、`public.stock_daily`、`moneyflow_*` 等
- 身份与鉴权：`.env`、secret manager、cookie/session（仅限爬虫上下文）

## 输出

- 结构化原始数据与派生字段（含 `llm_preprocess` 元字段）
- 更新后的数据库表与执行日志（crawler log / lock / snapshot）
- 数据新鲜度检查结果与失败分类（认证/网络/解析/空数据）

## 禁止事项

- 不在 data 层做评分决策、仓位计算或交易动作。
- 不在本层实现持仓成本、cash flow、委托规则。
- 不在无鉴权的情况下打印 token、cookie、session。

## 验证清单

- [ ] 目标数据源与时间窗口已确认且不超预期补跑范围。
- [ ] 预处理失败后是否仍可入库及是否有补跑链路有记录。
- [ ] 采集日志可追溯 API/请求头、失败码、重试次数。
- [ ] 入库表与主键/幂等策略与现有上游一致。

## 核验清单

- [ ] 已确认目标数据源、目标日期和落库表。
- [ ] 已检查 crawler 日志或新鲜度状态。
- [ ] 失败时区分认证失败、网络失败、解析失败和空数据。
