---
name: fxbaogao-research
description: "发现报告(fxbaogao) CLI 研报搜索/摘要/下载/转换入库。覆盖 search、paragraph、download 命令及 PDF→markdown 转换链路。"
---

# 发现报告研报工具 (fxbaogao CLI)

## 何时使用

- 搜索券商研报、行业深度报告、公司点评
- 获取单篇研报的结构化摘要（paragraph summary）
- 下载研报 PDF 并转换为 markdown 入库 finance wiki
- 每日精选研报抓取与入库

## CLI 二进制

- 路径：`$HOME/.local/bin/fxbaogao`
- API Key：`FXBAOGAO_API_KEY` 写在 `~/.hermes/.env`（35 字符，sk- 开头）
- **调用前必须 `source ~/.hermes/.env` 或显式 `export FXBAOGAO_API_KEY=...`**，否则 paragraph/download 返回 `code: 300011 请传入正确Authorization`

## 命令参考

```bash
# 搜索（按关键词 + 时间）
fxbaogao search <keywords> [--org 机构1,机构2] [--time last1day|last3mon|last1year] [--json]

# 获取段落摘要（keyword 必填，不能为空）
fxbaogao paragraph <reportId> --keyword <关键词> [--json]

# 获取 PDF 下载链接（不稳定，部分 ID 返回空）
fxbaogao pdf-url <reportId> [--json]

# 下载 PDF
fxbaogao download <reportId> [--out file.pdf | --dir downloads] [--overwrite] [--json]
```

## API 特性与限制

### search
- **无"热门排序"参数**，默认按时间倒序
- **空关键词搜索已验证可用**（2026-06-28 实测 `search ""` 与 `search "" --org X` 均返回 code 0；早期"会触发 auth 错误"的坑已不复现，HYBRID 方案依赖此特性）
- `--org` 机构过滤：`search "" --org "东吴证券" --time last1day` 可按机构精确召回当日研报
- 输出格式：`reportId\t标题\t机构\t日期\tURL`（非 JSON 模式）
- 报告 ID 现为整数（如 `5497740`）；早期曾为科学计数法浮点数，代码仍用 `int(float(id))` 兼容

### paragraph
- `--keyword` 是**必填参数**，不能省略或传空字符串（传空触发 auth 错误）
- 返回匹配 keyword 的段落列表 + **summary 字段**（结构化 markdown）
- summary 质量高，包含核心观点/行业背景/财务/结论/风险提示
- summary 内含 `<em>` HTML 标签，入库前需 strip
- **⚠️ 限速 300013（2026-06-22 实测发现）**：高频 paragraph 调用会触发 `code: 300013, msg: "请求超速"`。实测：
  - 35 路并发（7 维度 × 5 关键词 ThreadPoolExecutor）+ 500ms rate-limit 仍触发 300013 → 0 候选入库
  - 降为 4×3 并发 + 1500ms rate-limit 稳定通过
  - **推荐生产参数**：max_workers ≤ 4×3 + rate_limit_ms ≥ 1500ms（保守可 2000ms）
  - **不要用 500ms 以下 + 高并发组合**，会触发 server 端 fast-fail

### download
- **部分报告无 PDF**，报错 "no PDF download URL found"（不是所有报告都能下载）
- 成功时返回本地路径

### pdf-url
- 同样不稳定，部分 ID 返回空

## PDF → Markdown 转换

使用系统自带 `pdftotext`（Homebrew poppler）：

```bash
pdftotext input.pdf output.txt
```

**质量特征：**
- ✅ 纯文字研报（公司点评、行业分析）提取质量高，段落完整
- ⚠️ 表格列对齐丢失（变成逐行文本），数值完整但不可读
- ❌ 图表完全丢失（股价走势、架构图等）
- ⚠️ 页眉/页脚重复（日期行、"gszqdatemark" 水印、页码行、免责声明）

**入库前清理（正则）：**
1. 删除 `gszqdatemark` 水印行
2. 删除页码行（如 `P.2`）
3. 删除重复的日期行
4. 删除"请仔细阅读本报告末页声明"等免责声明
5. 删除连续 3+ 空行为 2 个
6. Strip `<em>` 标签

## "每日精选"入口

发现报告每天出一篇汇总报告，标题格式 "每日精选研报-YYYYMMDD"。
搜索 `每日精选` + `--time last1day` 可获取当日汇总 ID。
该报告的 paragraph summary 覆盖当日多行业核心观点，适合作为每日研报摘要源。

## 主公决策：paragraph summary 优于 PDF 全文转换（2026-06-22）

经实测对比（同一篇报告东山精密 002384.SZ），paragraph summary 信噪比远优于 PDF 全文转换：
- **summary**：结构化 markdown（核心观点/行业背景/财务/结论/风险），~800-1000 字，高信噪比
- **PDF→text**：~8000 字但含 ~15% 噪音（页眉页脚/免责声明/水印），图表丢失，表格列对齐丢失

**结论：默认走 paragraph summary 入库。** 缺的覆盖度靠 2-3 个关键词组合各调一次 paragraph 补齐。

## 现有爬虫基础设施（CLI 版，已改造完成）

`~/.hermes/skills/SupremeFormless/data/crawlers/fxbaogao_crawler.py`（418 行）已集成到爬虫体系：
- `CRAWLER_SOURCES` 包含 `fxbaogao`，每天随 crawl-02-morning（08:00）运行
- **基于 fxbaogao CLI**：`search --json` + `paragraph --json`，纯 HTTP 子进程（秒级），只需 `FXBAOGAO_API_KEY`
- **HYBRID 三段式抓取**（2026-06-28）：空词全局 + 47 机构轮询（`ORG_POLL_NAMES`）+ 18 关键词补充（`SUPPLEMENT_KEYWORDS`），按 reportId 合并去重
- 多关键词去重（按 `reportId`）+ paragraph 获取摘要/正文 → `news_data` 表入库
- cron 环境设 `SF_CRAWLER_PREPROCESS_ENABLED=0`；代码侧有显式 guard 跳过 `preprocess_news_item`（commit `57dd47a8`，2026-06-22）
- **仅 morning 时段运行**（crawl-01/03/04/05 不含 fxbaogao，研报发布节奏只需一次覆盖）
- default `--limit 180`（HYBRID 后）；6/28 实测 66 次搜索 ~21s 完成，hybrid_unique 156 篇（active_orgs=22/47）
- 原理：fxbaogao 无热门排序，只按时间倒序；覆盖面取决于关键词数量而非 limit
- **已落地优化（2026-06-22 11:02 重写+扩展）**：
  - 关键词从 10 → **34 个**（覆盖 A 股全赛道，详见 references/crawler-infra-2026-06-22.md）
  - limit 30 → 50，大幅提高粗召回量
  - 代码侧严格 24h pubTime 过滤（`_is_recent_24h`）
  - detail 调用只传 `matched_keywords[:2]`（减少段落 API 调用）
  - 爬虫从 Playwright/cloakbrowser 浏览器自动化 → **fxbaogao CLI 子进程**，彻底消除浏览器超时/EPIPE 崩溃/锁争抢三大旧版故障
- **HYBRID 改造（2026-06-28，commit ee47a4b7）**：
  - SEARCH_KEYWORDS(34词) → 空词全局 + ORG_POLL_NAMES(47机构轮询) + SUPPLEMENT_KEYWORDS(18词) 三段式
  - limit 50 → 180；run_all.sh 独立 timeout `CRAWLER_TIMEOUT_FXBAOGAO_SEC=900`（不再复用 300s）
  - 每篇报告增加 matched_sources/matched_keywords/matched_orgs；`_select_detail_keywords` fallback 链保证 paragraph keyword 非空
  - run() 输出 HYBRID stats(empty/org/kw raw+unique, active/zero_orgs) + saved==0 WARNING（解决旧版 Q3「saved=0 无告警」）

## 当前 CLI 版已知局限（2026-06-28 排查确认）

| 问题 | 影响 | 说明 |
|------|------|------|
| HTTP 500 间歇 | 低 | 34 个关键词中 ~1/3 返回 `{status:500}`（白酒、食品饮料、医药等）但不影响已成功搜索的结果 |
| 34 关键词串行搜索 | 中-低 | 逐个调用 CLI，启动延迟 ~10-20s；理想情况可并行 |
| saved=0 无告警 | 中 | 若 detail fetch 全量失败（如 API 变更），no_agent cron 会静默（exit=0 → silent），无任何人知晓 |
| 锁竞争已消除 | ✅ | cron 设 `SF_CRAWLER_PREPROCESS_ENABLED=0`；手动运行爬虫时需自行注意 |

## 版本时间线（关键）

| 日期 | 版本 | 表现 |
|------|------|------|
| ～6/22 11:02 前 | 旧版 Playwright/cloakbrowser | Browser timeout / EPIPE crash / saved=0 / 锁争抢 300s |
| **6/22 11:02** | **CLI 版重写** | 纯 HTTP 子进程，不再依赖浏览器 |
| 6/23~6/27 | CLI 版 | 连续 5 天正常（saved 1~8/天） |
| 6/28(日) | CLI 版 | 0 篇（周末正常） |

**四类旧版故障（全部已修复）：**
- A. Browser launch timeout（180s，macOS 内存压力）
- B. llm_preprocess 锁争抢 + 300s 超时（多个爬虫争 qwen27b 锁）
- C. Chromium EPIPE crash（子进程被 jetsam 杀）
- D. saved=0（buildId 不兼容 → detail fetch 全量空）

**不必为旧版日志担忧** — 只要 `~/.hermes/logs/supremeformless/crawler_runs/fxbaogao_2026062*.log` 中日志 > 6/22 11:02，即对应 CLI 版。

旧版 CloakBrowser 架构（已弃用）的历史记录见 `references/crawler-infra-2026-06-22.md`。

## Finance Wiki 入库路径

目标目录：`~/.hermes/skills/rainevo/memory/macwiki/finance/`

### 爬虫入库 → news_data → refine pipeline 路由

fxbaogao 爬虫写入 `news_data` 后，经 `postcrawl_refine.py` 的 `route_category()` 路由到 macraw 子目录。2026-07-02 修复后：

| source 模式 | refine 路由目标 | 适用场景 |
|---|---|---|
| `发现报告(X)` | `宏观研究` | 所有 fxbaogao 研报（2026-07-02 起） |
| 其他未匹配 source | `每日信息汇总`（⚠️ 高风险） | — |

> ⚠️ **重要**：`DEFAULT_FALLBACK_SUBDIR = "每日信息汇总"` 意味着任何新增 source 如果不在 ROUTING_MATRIX 中，会污染每日信息汇总目录。新增爬虫 source 时必须同步添加路由规则。详见 `news-data-refine` skill。

### 直接入库路径（非 refine pipeline）

| 路径 | 入库位置 | 适用场景 |
|---|---|---|
| paragraph summary（推荐） | `compiled/市场热点/` | 每日精选、快速摘要、高信噪比 |
| PDF 全文转换（备选） | `raw/` + `compiled/<category>/` | 单篇重要研报需全文参考 |

入库后需跑 `finance_manifest.py` 更新索引。

## stock_operation_log Schema 漂移备忘（跨模块参考）

`position_operation_log.py` 的 `ensure_schema()` 与实际 DB 不一致：
- Canonical schema 由 `record_trade.py` 创建（含 `shares, trade_fee, net_proceeds, cost_before, cost_after, shares_before, shares_after, realized_pnl, is_intraday_t, source_trade_id, trade_time`）
- `position_operation_log.py` 用的是 `quantity, operation_time, recommendation_snapshot_id`（过时）
- **写入入口仅 `record_trade.py`**，不要依赖 `ensure_schema()` 判断列名

## 入库统计查询

如需查询 fxbaogao 最近 N 天的入库量/日均，参见 `references/ingestion-stats-check.md`。

## 个股研报手动入库 → wiki 编译工作流

### 何时使用

用户要求下载/获取特定持仓个股的研报，并编译到对应个股 wiki 页面。典型触发：「下载 XX 的研报」「获取持仓股票研报」「把研报合并到 wiki」。

### 与爬虫管线的区别

| 维度 | 爬虫管线 | 本工作流 |
|------|---------|---------|
| 触发方式 | cron 定时（crawl-02-morning 08:00） | 用户直接指令 |
| 目标 | 全市场批量捕捞 → `news_data` 表 | 特定个股深度 → macraw raw + wiki compiled |
| 报告选取 | 按时间/关键词全量召回 | 人工精选 2-3 篇最新深度研报 |
| 输出 | `news_data` DB 表 + refine 到宏观研究 | macraw raw（type:raw, source:fxbaogao）+ 个股 wiki 追加 |
| 适用场景 | 每日批量更新 | 持仓复盘、调仓前调研、周报手工补充 |

### 工作流（8 步标准化）

#### Step 1: 搜索研报

对每只个股执行 fxbaogao search，使用 `--time last6mon` 覆盖足够时间范围：

```bash
source ~/.hermes/.env
fxbaogao search "<股票全名>" --time last6mon --json 2>/dev/null
```

**解析返回 JSON**，筛选标准：
- 去除财报类基础文件（年报/季报/ESG 报告/招股说明书）
- 优先选券商深度研报（东吴、华泰、国金、长江等）而非发现报告自动摘要
- topic 类研报（行业深度提及个股）也可选，但必须能提取与个股直接相关的信息
- 每只股票选取 **2-3 篇最新**（按 pubTimeStr 降序）

#### Step 2: 获取 paragraph summary

对每篇选中的报告获取结构化摘要：

```bash
fxbaogao paragraph <reportId> --keyword "<股票全名>" --json 2>/dev/null
```

**解析与清理**：
- 从返回 JSON 的 `data.summary` 字段提取摘要 markdown
- 同步检查 `data.paragraphs` 获取关键段落
- Strip `<em>` HTML 标签（summary 中可能包含）
- 注意限速：批量调取时间隔 ≥ 1.5s（参见上文的限速说明）

#### Step 3: 保存 raw 到 macraw

使用 `mcp_rainevo_put_page` 保存每篇研报的 raw 内容：

**保存方式**：用 `write_file` 直接写入物理路径，**不要用 `mcp_rainevo_put_page`**。

gbrain 的 `put_page` 工作目录根是 `macwiki/`，slug 以 `macraw/` 开头会让文件错误落到 `macwiki/macraw/` 而不是真正的 `macraw/`。

> 🔴 **跨 skill 共享陷阱**：完整根因、历史复发记录、所有受影响 skill 清单见 `content-to-wiki` skill 的 `references/put-page-nesting-trap-shared.md`。所有写 macraw 的 skill 必须遵守：**raw 用 `write_file`，不用 `put_page`**。

**物理路径**：`~/.hermes/skills/rainevo/memory/macraw/finance/macro-research/report-{stock_short}-{date}.md`

**frontmatter 模板**：
```yaml
---
type: raw
source: fxbaogao
stock: <股票全名>
report_id: <reportId>
date: YYYY-MM-DD
org: <机构名称>
title: <标题>
---
```

**内容要求**：
- 写入标题 + summary 摘要内容（**不是全文**，paragraph summary 已足够）
- 可附加关键数据点（财务数据、订单量、盈利预测等）

#### Step 4: 读取现有个股 wiki 页面

```python
mcp_rainevo_get_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}")
```

**代码标准化**：统一为大写 `{6位数字}.{EXCHANGE}` 格式（`688556.SH`、`300840.SZ`、`605090.SH`）

**处理逻辑**：
- ✅ **页面存在** → 解析 frontmatter + 正文章节骨架 → 继续 Step 5
- ❌ **页面不存在（page_not_found）** → 按 Step 5 的新建模板创建全量 wiki 页面
- 用 fuzzy 匹配（`fuzzy: true`）兜底大小写/连字符差异

#### Step 5: 编译融合（追加或新建）

**场景 A — 页面已存在（追加）**：

1. 解析现有 frontmatter，保留 `created`、`stock_code`、`stock_name`、`tags` 等字段
2. 找到「最新研报动态」或「最新动态」章节末尾（如不存在则新建该章节）
3. 追加新研报摘要片段：

```markdown
### {date} {机构}：{标题}

{2-4 句精炼摘要}

**关键数据点**：
- ...
- ...

> 来源：[[macraw/finance/report-{...}|原始研报]]
```

4. 更新 frontmatter 的 `updated` 字段为当天日期 `YYYY-MM-DD`
5. 整体写回（合并后的完整内容）

**追加位置优先级**：
- 如果 wiki 有「六、最新研报动态」或类似结构化章节 → 追加到该章节末尾
- 如果没有 → 在「五、现在值得关注吗」（或最后一个正文章节）之后新建「最新研报动态」章节
- 如果某篇研报的信息与现有某个「增长点」直接相关 → 可以考虑同时更新该增长点子节的内容（追加新数据点而非替换）

**防止覆盖**：`put_page` 是覆盖操作，**必须先 get_page 读取，再追加到末尾合并写入**。直接 put 会导致旧内容全部丢失。

**场景 B — 页面不存在（新建）**：

参考 `content-to-wiki` skill 的「个股 wiki 新建模板」创建完整页面：
- 至少包含：公司概况、财务数据、增长点、风险、附录
- frontmatter 包含 `stock_code`、`stock_name`、`domain: finance`、`updated` + `created` 均为当天

#### Step 6: 验证

对每只个股确认：

```python
mcp_rainevo_get_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}")
```

**验证清单**：
- ✅ 新追加片段在页面 compiled_truth 中可见
- ✅ 原有内容未被覆盖
- ✅ frontmatter `updated` 字段已更新
- ✅ raw 页面可读（每个 report-{stock}-{date} slug）

#### Step 7: 批量化建议

当处理多只股票（≥3）时：
- **Step 1-2 并行**：同时搜索所有个股的研报（每只股票一个 shell 调用，不互相依赖）
- **Step 3 并行**：同时保存所有 raw 页面
- **Step 4-6 可串行或限制并行**（每只个股独立，但注意 MCP 写入频率避免触发熔断）
- 用 `todo` 管理进度（设置任务项 → 逐项标记完成）

#### Step 8: 更新信息来源锚点

在 wiki 的「信息来源」章节末尾追加新研报的引用，保持锚点编号递增：

```markdown
- [S{N}] 研报 — {机构}：{标题}（{date}）
```

如果 wiki 没有「信息来源」章节，在末尾新建。这确保后续编译时可追溯来源。

### 报告选取建议

| 报告类型 | 优先级 | 说明 |
|---------|--------|------|
| 券商深度点评（东吴/华泰/国金/长江） | ⭐⭐⭐ | 有盈利预测、目标价、核心逻辑，信噪比最高 |
| 发现报告机构调研纪要 | ⭐⭐ | 含管理层沟通细节，但无买方观点和盈利预测 |
| 行业深度提及个股 | ⭐ | 行业大报告里如果有该个股的独立分析段落也可选 |
| 基础财报（年报/季报） | ❌ 跳过 | 不属研报，无分析观点 |
| 招股说明书/ESG报告 | ❌ 跳过 | 非分析类文档 |

### 与 content-to-wiki 的分工界限

| 维度 | fxbaogao-research（本工作流） | content-to-wiki |
|------|------------------------------|-----------------|
| 内容源 | fxbaogao CLI 搜索的券商研报 | 外部网页/微信文章/公众号/市场日报 |
| raw slug 前缀 | `macraw/finance/report-*` | `macraw/wx-*` / `macraw/web-*` / `macraw/danmu-*` |
| 编译器 | 手动执行（当前会话） | cron + 按需派工 |
| 编译粒度 | 2-3 篇精选研报 → 个股 wiki 追加 | 全量 raw → compiled 编译 |

> 如果内容源是 fxbaogao，优先用本 skill。如果是从外部网页/微信获取的研报或调研纪要，走 `content-to-wiki` 的 Step 4-stock。

### Pitfalls

1. **跳过基础财报**：search 结果中夹杂大量季度/年度报告，这些不是研报，手动选取时必须过滤
2. **获取 summary 后验证摘要质量**：部分 paragraph 返回的 summary 很短（仅 1-2 段），不如预期，此时可考虑再 search 同行其他报告替代
3. **限速**：多只股票的多篇研报同时调 paragraph 时，间隔 ≥ 1500ms，否则触发 300013
4. **防止 wiki 覆盖**：`put_page` 是覆盖操作，必须先 `get_page` 读取合并，不可直接 put 新内容
5. **大小写一致性**：个股代码后缀必须大写（`.SH`/`.SZ`），slug 中的代码也一样，否则 fuzzy 匹配可能失败
6. **新建页面深度**：首次创建的个股 wiki 不应只有研报摘要，至少需包含核心业务、财务、增长点、风险等基础章节。完整度参考已存在的个股 wiki（如高测股份）的结构

## 陷阱

- **paragraph 的 keyword 不能传空字符串**——会触发 300011 auth 错误，与 key 无关
- **download 失败不等于 key 有问题**——部分报告本身无 PDF
- **reportId 是浮点数**——JSON 输出中是科学计数法，做文件名时需格式化为整数（如 `int(float(id))`）
- **不要用 sudo 安装到 /usr/local/bin**——macOS Hermesterminal 不支持 sudo，安装到 `~/.local/bin/`
- **preprocess guard**：`_save_report()` 依赖 `SF_CRAWLER_PREPROCESS_ENABLED` 环境变量控制是否调 `preprocess_news_item`。cron 设 =0 时跳过。代码侧已加显式 `if _PREPROCESS_ENABLED:` guard（commit `57dd47a8`）。如果被调函数内部行为变了，代码侧 guard 兜底——**双重保险模式**值得其他爬虫参考。
- **手动入库时跳过 news_data**：个股研报走 macraw+macwiki 路线，**不走** `news-data-ingest` 的 DB 入库。勿混淆两条路径。
