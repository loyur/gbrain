---
name: supremeformless
description: 当需要处理 A 股数据采集、市场/新闻情绪、三维/趋势/PnL 评分、股票池、持仓账务、回测、复盘或交易经验分析时使用;中文名大象无形。
triggers:
  - "supremeformless"
  - "大象无形"
  - "A 股交易系统"
---

# 大象无形(SupremeFormless)

SupremeFormless 是 A 股数据、评分、组合、交易、分析的一体化 skill。根 `SKILL.md` 只负责路由、全局铁律和公共口径;具体任务必须进入对应模块,避免把所有流程塞进一个单体说明。

边界:SupremeFormless 不负责 Wiki 编译和知识库管理;这类任务交给 `memevo` skill。

## 使用流程

1. 先给出 Recall Brief:任务目标、账户体系、数据新鲜度风险、将调用的模块。
2. 按下方模块路由选择最小模块;只读取该模块的 `SKILL.md` 和必要 reference。
3. 涉及账户、交易、QMT、风控、数据源或 cron 时,先查对应 reference。
4. 执行前确认是否为只读分析、人工账务写入、自动化调度或敏感动作。
5. 完成后给出验证结果;若无法验证,明确说明阻塞点。

## 模块路由

| 任务 | 首选模块 | 入口 / 说明 |
|---|---|---|
| 公共配置、LLM、实时行情、股票代码规范 | `core` | `core/SKILL.md` |
| 数据源、爬虫、财联社/韭研/知识星球/东方财富、数据新鲜度 | `data` | `data/SKILL.md` |
| 市场散户情绪、微博/新闻/雪球个股情绪扫描、融合报告 | `sentiment` | `sentiment/SKILL.md` |
| 三维评分、趋势评分、PnL 评分、三评分调池 | `scoring` | `scoring/SKILL.md` |
| 推荐池/备选池/形态选股 | `stock_pool` | `stock_pool/SKILL.md` |
| 主公持仓账户、人工买卖记录、成本、carry、已了结盈亏 | `portfolio_pool` | `portfolio_pool/SKILL.md` |
| 持仓组合归因、现金、资产快照 | `portfolio` | `portfolio/SKILL.md` |
| ~~模拟盘持仓与资金管理、模拟委托~~ | ~~`qmt`~~ | **已退役**（2026-06-16），见 `references/sim-trading-retired.md` |
| 回望、回测、评分有效性、参数调优、Run Card、Monte Carlo/Bootstrap/Walk-Forward 验证 | `backtest` | `backtest/SKILL.md`; 验证扩展见 `analysis/backtest` |
| 星选资讯、新闻/持仓运维算子、策略原子能力 | `modules` | `modules/SKILL.md` |
| 星选资讯分析、知识星球/韭研高价值线索筛选 | `modules/xingxuan` | `modules/xingxuan/SKILL.md` |
| Cron 任务入口、批处理、报表/运维脚本 | `scripts` | `scripts/SKILL.md` |
| 交割单经验提取、交易模式总结 | `trade_wisdom` | `trade_wisdom/SKILL.md` |
| 个股分析 / 个股专业投研报告（评级/三维信号/K线形态/目标价） | `analysis/stock_analysis` | `cd skills/SupremeFormless && python3 analysis/stock_analysis/cli.py <CODE>` |
| ST 风险预警（净利润/净资产/面退检查） | `analysis/risk` | `from analysis.risk.st_filter import check_st_risk` |
| 持仓风险评估（集中度/相关性/归因/建议） | `analysis/portfolio_risk` | `python analysis/portfolio_risk/cli.py` |
| 交易行为审计（处置效应/过度交易/集中度风险） | `analysis/trade_audit` | `python analysis/trade_audit/cli.py` |
| Shadow Account（盈利模式提取/影子回测/delta-PnL/今日信号扫描） | `analysis/trade_audit` | `from skills.SupremeFormless.analysis.trade_audit.shadow import analyze_shadow` |
| 交易回合清洗（FIFO 配对） | `analysis/trade_audit` | `from skills.SupremeFormless.analysis.trade_audit.roundtrip import build_roundtrips` |
| Alpha Zoo 全量因子库（GTJA191/Alpha101/Qlib158/Academic, 452 因子） | `analysis/factor_lab` | `from skills.SupremeFormless.analysis.factor_lab.alpha_zoo import compute_alpha, list_alphas` |
| 可转债分析（双低/转股/条款） | `analysis/convertible_bond` | `from analysis.convertible_bond import analyze_cb` |
| 决策日志、差距分析、结果追踪、策略评估 | `analysis` | `analysis/SKILL.md` |
| 盘中快讯监控、持仓池命中、重大新闻飞书提醒 | `monitor` | `monitor/SKILL.md` |

每个模块应能被独立调用:模块 `SKILL.md` 必须包含职责、入口、输入输出、禁止事项和验证清单;根文件不得复制模块内部长流程。

## 回望体系（hindsight）

### 概述
回望体系是基于 AI Auto-Research 综述（arxiv:2605.18661）设计的研究全链路追踪系统，负责从研究假设到交易决策的完整闭环验证。

### 架构
- **事实层**（hindsight schema）— 9 张表 + 3 个 view
  - hindsight_claim: 研究假设
  - hindsight_evidence: 证据（评分/资讯/回测）
  - hindsight_artifact: 分析产物（图表/代码/报告）
  - hindsight_score: 双评分（artifact_score + verified_score）
  - hindsight_decision: 决策记录
  - hindsight_validation: 验证记录（偏差分析/归因）
  - hindsight_trade_link: 与模拟盘交易关联
  - hindsight_task: 补实验任务

- **验证层**（analysis/hindsight/）
  - outcome_tracker: 成交与持仓结果追踪
  - gap_analyzer: 预期与实际偏差分析
  - strategy_evaluator: 策略评分与参数建议
  - report: 回望报告生成
  - score_calculator: verified_score 加权计算

- **门禁系统**
  - 模拟盘买入门禁随 QMT 模块退役移除（2026-06-16），verified_score 仍作为回望评分产出保留

- **自闭环**（scripts/hindsight_s73_cron.py）
  - 收盘后自动执行补回测/重新校准任务（16:30）
  - 批量评分计算（17:00）

### 数据流
评分/信号 → hindsight schema → 验证层 → 偏差分析 → verified_score → 模拟盘门禁 → 买入决策 → 复盘 → 补实验任务 → 重回测试验

### 命名规范
- 中文名：回望
- 英文代码名：hindsight
- 数据库 schema：hindsight

## 模块边界与调用关系(最小耦合)

### 一次性查询与计算

- `data` / `sentiment`:拉取、归一化、校验、预处理输入数据。
- `modules`:在已有结构化数据上做纯计算与规则复用(新闻分值、策略参数、盈亏/成本、持仓运维工具)。
- `scoring`:评分总线与调池决策,输出可追踪信号。
- `backtest`:验证评分与规则闭环,产出回测质量证据。

### 账户与执行链

- `portfolio_pool`:主公账户记账与仓位面更新。
- `portfolio`:组合归因、现金与资产快照。

> 模拟盘(`qmt`)模块已于 2026-06-16 退役，持仓与资金管理统一走 `portfolio_pool` / `portfolio`。

### 运维与触发层

- `scripts`:任务入口、cron 封装、报表发放和运行时脚本。
- `monitor`:盘中事件感知与告警推送。
- `analysis` / `trade_wisdom`:结果复盘与行为优化输入,不能替代交易决策。

### 报告归属

- `sentiment`:承载融合报告,入口为 `sentiment/evening_report_fused.py`。

### 使用规则

- 领域规则/策略计算写在 `modules`、`scoring`、`portfolio*` 等目标领域,不在脚本中重复实现。
- 任何敏感动作(账务写入/参数修改)只允许在对应领域模块入口处理,脚本与监控层只做触发/编排。
- 同一任务优先选择一个主模块,不跨越 3 个以上子系统;需要跨模块时先列出数据边界。

## 评分当前口径

- 三维评分总分基准权重:技术 0.20、资金 0.25、数据/财务质量 0.35；Alpha Zoo 因子 0.20 仅在实际传入因子分时生效，缺失时不再用中性 50 拖拽总分。
- 消息面不再作为固定权重维度进入基准总分;近期新闻由 LLM 动态给出消息加减分,范围 -40~+40,利好加分、利空减分。
- 雪球/社媒情绪分仍保留为 `news_score` 诊断字段;调池和报告必须区分默认中性分与真实情绪信号。

## 全局铁律

1. 单一股票体系(QMT 实盘已下线,2026-05-21;模拟盘 2026-06-16 退役):主公持仓账户使用 `public.portfolio_holding` / `public.stock_trades`;旧 `sf` schema 模拟盘表已删除,详见 `references/sim-trading-retired.md`。
2. 人工账务写入禁止手写 raw SQL,必须通过 `scripts/record_trade.py` 或明确允许的回填脚本。
3. 股票代码必须带交易所后缀:`XXXXXX.SH` / `XXXXXX.SZ` / `XXXXXX.BJ`。
4. 持仓表现价必须使用实时行情 API,不得用成本价、昨收价或历史价冒充实时价。
5. Agent 不得擅自修改股数、成本、账户结构、风控参数或执行委托。
6. (已删除)旧 QMT 实盘同步(持仓快照 11:31/15:01、成交记录 15:10)已下线,对应 cron 已删除。
7. 敏感信息只读 `.env` 或 `~/.hermes/secrets/*`,不得写入文档、日志或回复。

## 数据源优先级与引用规则

A 股分析必须先使用可审计、可复核的数据源。仅当高层级来源不可用或不足以解释背景时,才使用低层级来源补充;网页搜索不能作为主要结论依据。

| 层级 | 数据源 | 使用边界 |
|---|---|---|
| **T0 — 最高优先** | **Finance Wiki 知识库**（本机 `macwiki/finance/`） | **优先查询**个股基本面、行业概念、公司信息、产业链、政策归纳等 solid 知识。Wiki 有准确信息时不得跳过。入口: `rainevo__recall` / `rainevo__search` |
| T1 最可信 | Tushare 行情数据、交易所官方公告、公司公告 | 可作为结论依据;优先用于实时价格、财务、公告、停复牌、监管与重大事项判断 |
| T2 可信 | 本地 Wiki 知识库、历史回测结果、自有交易记录 | 可作为结论依据;必须确认知识库编译时间、回测样本期、交易记录来源 |
| T3 补充 | 雪球/同花顺情绪数据、新闻资讯、研报摘要 | 只能补充解释,不得单独作为买卖、调池、风控或结论依据 |
| T4 仅情绪/背景 | 社交媒体、论坛讨论、网页搜索结果 | 仅用于情绪或背景描述,必须标注 `[情绪参考]`,不得进入硬结论 |

引用规则:

- 任何数据引用必须标注来源层级和时效,例如 `来源:T0/FinanceWIKI,compiled_at=...`、`来源:T1/Tushare,trade_date=2026-05-08` 或 `来源:T2/memevo compiled,compiled_at=...`。
- T0/T1/T2 数据可以支撑结论;T3 只能作为补充说明;T4 只能作为情绪或背景描述。
- 缺少来源、时间戳或可复核路径的数据,必须标记 `[UNSOURCED]`,并降低为不可用于结论的参考材料。
- 同一关键事实出现冲突时,以 T1 优先;T1 不足时再比较 T2,T3/T4 只解释可能原因。

## 数据源模块原则（主公 2026-06-17 明确）

**SF 行情/财务数据必须先使用以下标准模块,不要绕道 ad-hoc 适配器**：

| 用途 | 首选模块 | 兜底 |
|------|----------|------|
| A 股日线/财务/估值 | `skills.SupremeFormless.data.tushare_mcp_client.call_tushare` | `akshare_client.fetch_stock_daily`（仅 A 股） |
| A 股/港股/美股实时价 | `skills.SupremeFormless.core.realtime_quote.get_realtime_quotes` | — |
| 港股日线 | `tushare_mcp_client.call_tushare('pro_hk_daily', ...)`（需高级积分 >2000） | Tencent HTTP K-line（`https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=hk<CODE>,day,...`） |
| 美股/台湾股日线 | Tushare Pro `pro_us_daily` / `pro_tw_daily`（需高级积分） | realtime_quote 实时价（无日线） |

**主公原话**："数据源不是调用tushare或实时行情模块吗"（2026-06-17）— 任何 fetcher / 行情/财务数据获取**优先**走 `tushare_mcp_client` + `core/realtime_quote`,**避免**临时造 akshare / pandas_datareader / yfinance / 其它 ad-hoc 适配器（除非主公明确指定）。

**Scope 配套**（与 `SupremeFormless/analysis/stock_analysis/SKILL.md` §主公偏好与 Scope 同步）：SF 主要是 A 股；港股/美股/台湾股的 fetcher 路径**保留但**不在主公日常使用范围,默认不主动扩展；验证默认用 A 股。

## 合规边界

- 本 skill 输出均为"辅助决策草案",不得表述为确定性投资建议、收益承诺或自动交易指令。
- Agent 不自动执行交易、不提交模拟委托、不修改交易参数;任何买卖、调仓、风控参数变更都必须经过人审。
- Agent 不替代人审。涉及账户、合规、风控或重大资金影响的输出,必须由主公或指定人工责任人复核后执行。
- 来源缺失、口径不明或时效不清的判断必须标记 `[UNSOURCED]`,不得包装成可靠结论。
- 报告和计划必须保留风险提示:市场波动、流动性、停复牌、公告突发、数据延迟、模型失效与执行偏差都可能导致结果偏离预期。

## 数据库与运行时

- 根目录:`/Users/loyuruan/.hermes/skills/SupremeFormless`
- Database:`supremeformless`(PostgreSQL `127.0.0.1:5432`)
- Schema:`public` 为主公持仓/评分/新闻表;`sf` schema 模拟盘表已于 2026-06-16 删除
- DB URL:优先读取 `skills/SupremeFormless/.env`,回退 `core/settings.py`
- Python:`/Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python`(通过 symlink 仍可由原路径 `skills/SupremeFormless/venv/bin/python` 访问)
- LLM:统一通过 `skills.SupremeFormless.core.llm.caller`,不要在业务模块重复实现调用链;正式输出模型链为 `mimo/mimo-v2.5` 优先,`localmodel-local/qwen27b` 本地 llama.cpp fallback,`minimax/MiniMax-M3` 兜底。本地 `crawler-8b` 已归档(2026-06-14),内容爬虫预处理改用 `qwen27b`(2026-06-16 起 12B 已下线)。

## 内容爬虫预处理流程(规范)

所有内容爬虫(财联社、韭研、东方财富、雪球等)完成后,**必须先经 8B 模型预处理,再入库**。这是已实现的代码行为,也是文档级规范。

### 流程顺序

```
爬虫抓取 → llm_preprocess.py(8B 模型)→ 入库(PostgreSQL) → 发帖前 27B 文本清洗(仅格式/噪声)
```

### 关键参数

| 项目 | 值 |
|---|---|
| 预处理脚本 | `data/llm_preprocess.py` |
| 模型 | `loyu-qwen3-8b`(本地 Ollama) |
| 调用位置 | 各爬虫的 `_save_news_batch` 或等效保存方法内部 |
| 发帖前清洗 | `data/crawlers/llm_preprocess.py::clean_text_for_forwarding`，由 `scripts/crawling/run_forward_zsjx.sh` 默认启用 27B |

### 预处理内容

- **分类**:新闻/公告/研报等类型标注
- **摘要**:自动生成摘要
- **关键词**:提取关键词列表
- **相关性评分**:与持仓/股票池的相关度打分
- **发帖清洗**: 27B 只删除乱码、残留标签、重复空行和无意义按钮文案；禁止摘要、改写观点或新增事实

### 容错规则

- 预处理失败时,item 仍可入库--`extra` 字段中不会出现 `llm_preprocess` 相关字段
- 后续可通过回填脚本补跑失败的预处理
- 不因 8B 模型不可用而阻塞爬虫入库
- 不因 27B 清洗不可用而阻塞发帖；失败时回退到确定性文本清洗

### 禁止事项

- 禁止绕过预处理直接将原始内容作为最终形态使用(回填场景除外)
- 禁止用正式输出模型(DeepSeek-V4 等)替代 8B 做批量预处理--成本和速度不可接受

## 盘中快讯监控模块

详情与入口规范见 [monitor/SKILL.md](/Users/loyuruan/.hermes/skills/SupremeFormless/monitor/SKILL.md)。

## 质量门禁

- Cron / report 脚本必须从真实 workspace root 导入 `skills.SupremeFormless.*`;不要依赖当前工作目录、旧 `common.*`、旧 `trending.*` 或手工插入 `skills/` 目录。
- `sf.stock_social_sentiment` 新鲜度以 `trade_date = CURRENT_DATE` 与 `updated_at >= CURRENT_DATE` 判断;表内没有 `crawl_date` 字段。
- 评分调池前必须区分真实信号和默认中性分:全维度中性 fallback 可入库诊断但不得移动股票池;真实 PnL 信号(包括 `0.0`)仍必须进入调池规则。
- 涉及上述门禁时优先补回归测试:`test_import_surfaces.py`、`test_xueqiu_freshness.py`、`test_score_actionability.py`。

### 报表 Prompt 质量门禁

适用于盘前计划、午间简报、晚间报告、板块专题四类报表。参考 `anthropics/financial-services` 的 earnings update、morning note、sector overview 与 initiation report checklist 后,统一转为 A 股散户交易场景:

1. 先验证数据时效性:写明当前日期时间、A 股最新交易日、行情时间戳、资金/龙虎榜/新闻/雪球情绪抓取时间;非最新交易日必须标注 `[STALE]`。
2. 每个数字必须带 source:行情、涨跌幅、成交额、北向/主力资金、龙虎榜、持仓、成本、盈亏、评分、情绪分、估值倍数都要给出来源与时间;无法引用的内容标 `[UNSOURCED]`。
3. 结论必须能回溯到数据:每条操作建议都要列出 2-4 条依据,且依据来自本次结构化中间产物或明确外部 source。
4. 风险提示必须存在:至少覆盖市场风险、个股风险、数据延迟/缺失风险、执行风险;涉及交易动作时只生成草案,不得代替确认。
5. 输出固定段结构,不临时发挥;如无材料,保留段落并写"无重大变化 / 无可靠数据",不要删除段落。

### 报表模板

#### 盘前计划模板

用途:开盘前给出当日关注、持仓处理和观察条件,参考 morning-note 的"Top Call + overnight + events + trade ideas"结构。

固定结构:
1. `数据校验`:当前时间、最新交易日、指数/期指/外围/汇率/商品/隔夜消息来源与时间戳。
2. `今日主线`:1 条最重要判断;必须说明"为什么今天重要"和主要 source。
3. `持仓处理`:逐只列出持仓、昨收/最新价、成本、浮盈亏、关键位、计划动作;每个数字带 source。
4. `盘前异动与事件`:公告、业绩、政策、行业新闻、龙虎榜延续、雪球/新闻情绪;区分可交易事件与噪音。
5. `观察清单`:股票代码、触发条件、观察指标、失效条件。
6. `风险与纪律`:不追高、仓位上限、止损/减仓条件、数据缺口。

#### 午间简报模板

用途:午盘快速更新上午发生了什么、下午只看什么,不重写完整复盘。

固定结构:
1. `数据校验`:上午行情截止时间、指数/成交额/涨跌家数/资金流来源。
2. `上午结论`:1-3 条最重要变化;每条包含数据依据和 source。
3. `持仓状态`:持仓涨跌、成交放量、资金/情绪变化、是否触发早盘计划。
4. `市场结构`:领涨/领跌板块、题材扩散、成交额与赚钱效应。
5. `下午计划`：只写触发式动作，如"若 A 且 B，则考虑减仓/观察/不动"；不得写无条件交易指令。
6. `风险提示`:上午数据延迟、午后波动、假突破/缩量反抽风险。

#### 晚间报告模板

用途:盘后复盘与下一交易日准备,参考 earnings-analysis 的"新信息、beat/miss、估计修正、来源清单"结构。

固定结构:
1. `数据校验`:收盘行情、成交额、资金流、龙虎榜、公告、情绪数据的最新时间;龙虎榜未出或未覆盖时显式说明。
2. `市场表现`:指数、成交额、涨跌家数、板块强弱、北向/主力资金;每个数字带 source。
3. `持仓复盘`:逐只说明当日表现、计划执行偏差、盈亏贡献、资金/情绪/消息变化。
4. `信号变化`:三维/趋势/PnL/情绪/龙虎榜信号的变化,区分真实信号与默认中性 fallback。
5. `结论与下一步`:每条结论列"依据、置信度、触发条件、失效条件"。
6. `来源清单`:按行情、资金、龙虎榜、公告、新闻/社媒、内部账务分类列出 source 与 timestamp。
7. `风险提示`:市场、板块、个股、数据质量、执行纪律。

#### 板块专题模板

用途:当用户要求行业/题材深挖、主线判断、板块机会梳理时使用,参考 sector-overview 的"scope -> market -> landscape -> valuation -> implications"结构。

固定结构:
1. `范围定义`:板块/题材边界、纳入股票池、研究目的、数据截止时间。
2. `板块现状`:指数/主题涨跌、成交额、资金流、涨停梯队、近 5/20 交易日表现;每个数字带 source。
3. `驱动因素`:政策、产业、业绩、事件、资金偏好;区分已兑现与待验证。
4. `竞争与标的分层`:核心龙头、趋势中军、弹性小票、风险标的;给出选择理由与 source。
5. `估值与交易位置`:PE/PB/PS、历史分位、拥挤度、换手、龙虎榜;不可得则标 `[UNSOURCED]` 或"不适用"。
6. `投资含义`:机会、触发条件、失效条件、观察窗口。
7. `风险提示`:政策不及预期、业绩证伪、流动性退潮、题材过热、数据滞后。

### SupremeFormless QC Checklist

交付任何报表前逐项检查:

- [ ] 数据时间戳为 A 股最新交易日;盘中报表注明截止分钟,盘后报表注明收盘/龙虎榜/公告更新时间。
- [ ] 行情、资金、龙虎榜、公告、新闻/社媒、持仓账务引用完整;所有数字有 source + timestamp。
- [ ] 结论与数据一致;没有用旧数据支持新结论,没有把默认中性分当真实信号。
- [ ] 未引用内容已标 `[UNSOURCED]`,陈旧内容已标 `[STALE]`。
- [ ] 每条建议都有触发条件、失效条件、风险提示；没有直接生成未确认交易指令。
- [ ] 来源清单存在,且可回溯到内部表、脚本输出或外部链接。
- [ ] 如果任一关键 source 缺失,报告降级为"观察/风险提示",不得输出高置信交易结论。

### 结构化中间产物 Schema

报表流程中的 data-reader / analyst / report-writer / reviewer 必须优先传递 JSON 中间产物,再生成自然语言报告。Schema 采用 `additionalProperties: false` 思路,所有事实都可追溯。

```json
{
  "type": "object",
  "required": ["as_of", "trade_date", "facts", "signals", "risks", "conclusions"],
  "additionalProperties": false,
  "properties": {
    "as_of": {
      "type": "string",
      "description": "生成时间,ISO-8601 或 YYYY-MM-DD HH:MM:SS+08:00"
    },
    "trade_date": {
      "type": "string",
      "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
    },
    "facts": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["id", "subject", "metric", "value", "source", "timestamp"],
        "additionalProperties": false,
        "properties": {
          "id": {"type": "string"},
          "subject": {"type": "string", "description": "指数、板块、股票或账户对象"},
          "metric": {"type": "string"},
          "value": {"type": ["number", "string", "boolean"]},
          "unit": {"type": "string"},
          "source": {"type": "string"},
          "timestamp": {"type": "string"}
        }
      }
    },
    "signals": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["id", "subject", "direction", "strength", "confidence", "basis"],
        "additionalProperties": false,
        "properties": {
          "id": {"type": "string"},
          "subject": {"type": "string"},
          "direction": {"enum": ["bullish", "bearish", "neutral", "watch"]},
          "strength": {"type": "number", "minimum": -100, "maximum": 100},
          "confidence": {"type": "number", "minimum": 0, "maximum": 1},
          "basis": {"type": "array", "items": {"type": "string"}, "description": "引用 facts.id"}
        }
      }
    },
    "risks": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["id", "description", "trigger", "severity"],
        "additionalProperties": false,
        "properties": {
          "id": {"type": "string"},
          "description": {"type": "string"},
          "trigger": {"type": "string"},
          "severity": {"enum": ["low", "medium", "high"]},
          "basis": {"type": "array", "items": {"type": "string"}}
        }
      }
    },
    "conclusions": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["id", "content", "basis", "confidence"],
        "additionalProperties": false,
        "properties": {
          "id": {"type": "string"},
          "content": {"type": "string"},
          "basis": {"type": "array", "items": {"type": "string"}, "description": "引用 facts/signals/risks 的 id"},
          "confidence": {"type": "number", "minimum": 0, "maximum": 1},
          "action_type": {"enum": ["observe", "plan", "risk", "no_action"]}
        }
      }
    }
  }
}
```

## Reference Gate

默认只读本文件和目标模块 `SKILL.md`。满足以下条件时,再读取一个最相关 reference:

| 条件 | Reference |
|---|---|
| cron、爬虫、数据源、新鲜度、部署排障 | `references/ops.md` |
| 报告格式、展示口径、下游消费边界 | `references/report_formats.md` |
| 成本、carry、已了结盈亏、费率 | `references/accounting_rules.md` |
| 买卖记录、账务写入、幂等、回填 | `references/trade_ops.md` |
| no_chase commit 与追高清仓归因 | `references/no_chase.md` |

## 交割单分流

主公上传 Excel 交割单时,必须先问用途:

1. 我的持仓操作:走 `portfolio_pool` / `scripts/record_trade.py`,写入 `public.stock_trades` 与持仓账务。
2. 需要分析的交割单:走 `trade_wisdom`,抽取交易经验,不改持仓账务。

不得默认选择用途。

## Check

- [ ] 已确认主公持仓账户口径。
- [ ] 已选择最小模块，未把无关模块载入上下文。
- [ ] 涉及交易前已验证代码后缀、余额、持仓、价格和风控边界。
- [ ] 涉及评分/报告前已确认数据新鲜度和实时行情来源。
- [ ] 涉及账务写入时没有绕过 `record_trade.py`。
- [ ] 每次修改模块化结构(新增/删除模块目录、`SKILL.md`、`__init__.py`、`modules/*/SKILL.md`)后,需先执行 `python scripts/check_supremeformless_structure.py` 再继续下一步。
- [ ] 结构检查通过后再进行跨模块改动;不通过则先修正后续操作。

### 自动执行说明(默认流程)

当检测到本文件相关结构项发生改动时,默认执行顺序为:

1. 先读本文件的结构要求;
2. 再执行 `python scripts/check_supremeformless_structure.py`;
3. 仅在脚本返回成功后继续执行后续编辑。

## 目录级模块化结构(可快速定位)

```text
SupremeFormless/
  core/           # 配置、行情、LLM 通道
  data/           # 采集、清洗、归一化
  sentiment/      # 情绪与社媒结构化
  scoring/        # 多因子评分总线
  stock_pool/     # 股票池与选股规则
  modules/        # 可复用策略/运维原子能力(news/pnl/operations/strategies/xingxuan)
  portfolio/      # 组合归因与资产快照
  portfolio_pool/ # 主公账务与交易记录
  backtest/       # 回测与参数有效性验证
  analysis/       # 决策日志/差距复盘
    stock_analysis/   #   个股专业投研报告（P0）
    trade_audit/    #   交易行为审计（P1）
  trade_wisdom/   # 交割单经验归纳
  scripts/        # cron/任务入口
  monitor/        # 盘中快讯感知与告警
```

非功能模块目录(按用途分类):
- `config`:环境变量与模型/运行参数。
- `references`:规则、标准、外部文档映射。
- `run`:运行态状态、锁与快讯去重持久化。
- `src`:通用指标库与低层工具。
- `public`:外部展示资源与模板。
- `tests`:本地回归与验收测试。

## Avoid

- 不把 `public` 持仓池和 `sf` 模拟盘互相覆盖。
- 不在根 `SKILL.md` 追加某个模块的长流程;新增流程应落到对应模块。
- 不引用旧版技能路径作为新入口。
- 不将 Wiki 编译、知识库同步或 meme 处理并入 SupremeFormless。

## × Vibe-Trading 融合

本章记录 Vibe-Trading 能力迁移后的 SupremeFormless 当前口径。原名仍为 **大象无形(SupremeFormless)**,定位仍是 A 股数据、评分、组合、交易、分析一体化 skill;Vibe-Trading 只作为新增研究、因子、影子账户和回测验证能力来源,不改变 SupremeFormless 的合规边界和模块路由原则。

### 当前能力清单

- `analysis/stock_analysis`: 个股专业投研报告,已升级为多节 Markdown 研报,覆盖评级、公司画像、财务质量、现金流、估值、行业、风险、情景、技术面、投资建议、结论和可选 Shadow Signal。
- `analysis/factor_lab/alpha_zoo`: Alpha Zoo 全量因子库,共 452 个因子:GTJA191=191、Alpha101=101、Qlib158=154、Academic=6;提供 Registry、AST 元数据校验、health、manifest、基础算子、IC 评价和组合。
- `analysis/scoring`: 因子评分融合层,将 Alpha Zoo composite factor 以默认 0.20 权重并入 tech/fund/data 综合评分；无因子分时三维评分按 tech/fund/data 归一化。
- `analysis/trade_audit`: Shadow Account,从 FIFO roundtrip 和盈利交易中提取画像规则,支持 KMeans/fallback 规则、影子回测、delta-PnL 归因和今日信号扫描。
- `analysis/backtest`: 回测验证体系,提供 Run Card 标准化产物、Monte Carlo、Bootstrap CI、Walk-Forward 验证。
- `backtest/core/backtest_engine.py`: 回测引擎已扩展 `run_card` 字段和 `persist_run_card` / `enable_validation` / `validation_config` 参数。

### 核心模块结构摘要

```text
SupremeFormless/
  analysis/
    stock_analysis/
      cli.py
      reporter.py
      fetcher.py
      technical_engine.py
      valuation.py
      fundamental_quality.py
    factor_lab/
      alpha_zoo/
        registry.py
        base.py
        combo.py
        health.py
        factor_analysis_core.py
        zoo/
          gtja191/
          alpha101/
          qlib158/
          academic/
    scoring/
      integration.py
    trade_audit/
      roundtrip.py
      shadow.py
      shadow_models.py
      shadow_backtester.py
      shadow_scanner.py
    backtest/
      run_card.py
      validation.py
  backtest/
    core/
      backtest_engine.py
      base_strategy.py
      data_fetcher.py
```

完整目录树产物见 `/Users/loyuruan/.hermes/reports/diagnose/20260526_supreme_formless_directory_tree.md`。

### 用法示例

stock_analysis CLI:

```bash
cd /Users/loyuruan/.hermes
/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python \
  skills/SupremeFormless/analysis/stock_analysis/cli.py 300724.SZ
```

Alpha Zoo:

```python
from skills.SupremeFormless.analysis.factor_lab.alpha_zoo import (
    compute_alpha,
    evaluate_factor,
    get_default_registry,
    list_alphas,
)

registry = get_default_registry()
health = registry.health()
alpha_ids = list_alphas(zoo="qlib158", theme="momentum")
signal = compute_alpha(alpha_ids[0], panel={"close": close, "volume": volume})
```

Shadow Scanner:

```python
from skills.SupremeFormless.analysis.trade_audit.shadow import analyze_shadow
from skills.SupremeFormless.analysis.trade_audit.shadow_scanner import scan_today_signals

profile = analyze_shadow()
signals = scan_today_signals(target_date="2026-05-26", include_candidates=True)
```

Backtest Validation:

```python
from skills.SupremeFormless.analysis.backtest import create_run_card, run_validation
from skills.SupremeFormless.backtest.core import BacktestEngine

result = BacktestEngine(strategy, data_fetcher, initial_capital=100000).run(
    persist_run_card=True,
    enable_validation=True,
    validation_config={
        "monte_carlo": {"n_simulations": 1000, "seed": 42},
        "bootstrap": {"n_bootstrap": 1000, "seed": 42},
        "walk_forward": {"train_window": 252, "test_window": 63},
    },
)
validation = run_validation(result)
run_card = create_run_card(result, config={}, strategy=strategy)
```

### 关键数据流

```text
Tushare/yfinance/Akshare/PostgreSQL 行情与财务
  -> stock_analysis.fetcher / data pipeline
  -> stock_analysis.reporter
  -> 专业投研报告草案

行情 panel
  -> factor_lab.alpha_zoo.Registry
  -> alpha compute + health + combo
  -> analysis.scoring.integration
  -> 综合评分 total_score(factor_weight=0.20；无 factor_score 时 factor 权重不生效)
  -> stock_pool / report / backtest 复核

public.stock_trades / roundtrip
  -> trade_audit.roundtrip
  -> trade_audit.shadow profile
  -> shadow_backtester + delta-PnL attribution
  -> shadow_scanner 今日信号
  -> stock_analysis 可选影子信号段

strategy + BacktestDataFetcher
  -> backtest.core.BacktestEngine
  -> BacktestResult
  -> analysis.backtest.validation
  -> analysis.backtest.run_card
  -> 可复现实验产物与验证指标
```

### 依赖

- 数据: Tushare MCP、本地 PostgreSQL `supremeformless`、Akshare、yfinance。
- 数值与统计: pandas、numpy、scipy、scikit-learn。
- 回测与报告: SupremeFormless `backtest/core`、`analysis/backtest`、Markdown 输出。
- LLM: 统一通过 `skills.SupremeFormless.core.llm.caller`;当前正式链路以本文件“数据库与运行时”章节的配置为准。DeepSeek 等外部模型只作为兼容/历史/可配置后端口径,不得在业务模块内重复实现调用链。
- 运行: `/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python`。

### 当前已知门禁

- 新增模块必须从 workspace root 支持 `skills.SupremeFormless.*` 导入;不得只依赖进入 `skills/SupremeFormless` 后的 `analysis.*` 当前目录导入。
- Alpha Zoo / scoring / backtest engine / stock_analysis 的 `analysis.*` 残留导入需要优先清理,详见 `/Users/loyuruan/.hermes/reports/diagnose/20260526_supreme_architecture_audit.md`。
- 任何报告、评分、Shadow Signal 或回测验证输出仍是辅助决策草案,不得表述为确定性投资建议或自动交易指令。
- **`analysis/stock_analysis/wiki_context.py` 已落地**（commit `d61dca1c`，2026-06-17）：622 行完整实现（macwiki 集成、4 类市场路径、frontmatter 3-tier fallback），已入库并 tracked，`cli.py <CODE>` 可正常加载。`templates/wiki_context_stub.py` 曾作为历史模板保留，但已从仓库移除。该缺陷不再追踪，避免重复派工。详见 `analysis/stock_analysis/SKILL.md` §已知缺陷。 [TODO: templates/wiki_context_stub.py 已从仓库移除，确认是否需要从 git 历史恢复或彻底删除此引用]
