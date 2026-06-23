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
- 空关键词搜索会触发 auth 错误（bug）
- 输出格式：`reportId\t标题\t机构\t日期\tURL`（非 JSON 模式）
- 报告 ID 是科学计数法浮点数（如 `5.483424e+06`），代码中注意精度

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
- 10 个固定关键词（`SEARCH_KEYWORDS`）：AI/半导体/新能源/消费/医药/金融/周期/军工/机器人/每日精选
- 多关键词去重（按 `reportId`）+ paragraph 获取摘要/正文 → `news_data` 表入库
- cron 环境设 `SF_CRAWLER_PREPROCESS_ENABLED=0`；代码侧有显式 guard 跳过 `preprocess_news_item`（commit `57dd47a8`，2026-06-22）
- **仅 morning 时段运行**（crawl-01/03/04/05 不含 fxbaogao，研报发布节奏只需一次覆盖）
- default `--limit 30`，实测去重后约 15-25 篇入库（87 篇原始，重复率约 70%+）
- 原理：fxbaogao 无热门排序，只按时间倒序；覆盖面取决于关键词数量而非 limit
- **待落地优化**（朱雀方案 2026-06-22）：关键词扩展到 34 个、limit 50、代码侧严格 24h pubTime 过滤、detail 调用只传匹配关键词
- 如果不读取，preprocess 仍会执行（这是旧版 CloakBrowser 时代的超时根因）

旧版 CloakBrowser 架构（已弃用）的历史记录见 `references/crawler-infra-2026-06-22.md`。

## Finance Wiki 入库路径

目标目录：`~/.hermes/skills/rainevo/memory/macwiki/finance/`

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

## 陷阱

- **paragraph 的 keyword 不能传空字符串**——会触发 300011 auth 错误，与 key 无关
- **download 失败不等于 key 有问题**——部分报告本身无 PDF
- **reportId 是浮点数**——JSON 输出中是科学计数法，做文件名时需格式化为整数（如 `int(float(id))`）
- **不要用 sudo 安装到 /usr/local/bin**——macOS Hermesterminal 不支持 sudo，安装到 `~/.local/bin/`
- **preprocess guard**：`_save_report()` 依赖 `SF_CRAWLER_PREPROCESS_ENABLED` 环境变量控制是否调 `preprocess_news_item`。cron 设 =0 时跳过。代码侧已加显式 `if _PREPROCESS_ENABLED:` guard（commit `57dd47a8`）。如果被调函数内部行为变了，代码侧 guard 兜底——**双重保险模式**值得其他爬虫参考。
