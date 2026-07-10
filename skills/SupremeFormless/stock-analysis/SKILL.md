---
name: stock-analysis
description: SupremeFormless 个股分析模块 — 3 层架构（行业概念 → 个股基本面 → 技术分析）。覆盖 CLI 入口、Pipeline 编排、Analyzer 开发、出口格式。
version: 1.0.0
author: 大象
platforms: [linux, macos]
requires:
  - "skill:supremeformless-data"
  - "skill:technical_forecast"
  - "skill:supremeformless-core"
  - "env:SF_DB_URL"
  - "tool:web_search"
  - "file:AGENTS.md"
ensures:
  - "report:stock-analysis-report"
  - "output:analysis-pipeline"
  - "data:wiki-context"
  - "database:analysis-results"
metadata:
  hermes:
    tags: [supremeformless, analysis, stock-analysis, individual-stock]
    related_skills: [technical_forecast, supremeformless-core, supremeformless-data]
---

# stock-analysis — 个股分析模块

## 架构

3 层架构，每层一个 analyzer，互不依赖：

```
CLI (cli.py)
  │
  └─ Pipeline (pipeline.py) ──┬── analyzers/industry_concept.py    ── wiki_context + fetcher
                              ├── analyzers/stock_fundamental.py   ── wiki_context + fetcher + web_search
                              └── analyzers/technical.py           ── technical_forecast
```

- **任一 analyzer 失败不阻断整体**：捕获异常 → 该段输出"⚠️ 此部分暂时不可用"
- **全部输出 Markdown**：`pipeline.run_and_render()` 返回 Markdown 或 HTML

## 文件结构

```
analysis/stock_analysis/
├── __init__.py                        # 模块导出
├── cli.py                             # CLI 入口（参数兼容旧版 stock_report）
├── pipeline.py                        # 编排 Part1→Part2→Part3
├── models.py                          # PartResult / StockReport dataclass
├── fetcher.py                         # 【平迁】行情/财务/估值数据采集
├── wiki_context.py                    # 【平迁】Finance Wiki 上下文加载
├── mail_sender.py                     # 【平迁】SMTP 邮件发送
├── html_renderer.py                   # 【平迁】Markdown→HTML 渲染
└── analyzers/
    ├── __init__.py
    ├── industry_concept.py            # Part 1：行业概念分析
    ├── stock_fundamental.py           # Part 2：个股基本面
    └── technical.py                   # Part 3：技术分析（委托 technical_forecast）
```

## 触发场景

| 用户说 | 路由 |
|---|---|
| "个股分析 600519" / "分析一下 300724" | 调 `scripts/stock_analyze.sh <CODE>`（自动发邮件） |
| "看看 XXX 的基本面" | Part 2 优先 |
| "XXX 的行业/概念怎么样" | Part 1 优先 |
| "XXX 技术面如何" | Part 3 + technical_forecast |
| "XXX 进入了哪些公司供应链" / "XXX 的客户有哪些" | **走 A 股供应链研究流程**（见 `references/supply-chain-research-2026-07-09.md`）—— 先 Google 搜索 + web_extract 抓新闻源，再逐篇精读提取具体客户名 |

## 用法

### 默认入口（主公指令：个股分析默认发邮件）

```bash
~/.hermes/skills/SupremeFormless/scripts/stock_analyze.sh <code>
```

### 调试入口

```bash
cd /path/to/SupremeFormless && source .env

# 三部分析 + Markdown 输出
venv/bin/python -c "from analysis.stock_analysis.pipeline import run_and_render; print(run_and_render('600519.SH'))"

# 只看某一部分
venv/bin/python -c "from analysis.stock_analysis.analyzers.industry_concept import analyze; r=analyze('600519.SH'); print(r.markdown[:500])"
venv/bin/python -c "from analysis.stock_analysis.analyzers.stock_fundamental import analyze; r=analyze('600519.SH'); print(r.markdown[:500])"
venv/bin/python -c "from analysis.stock_analysis.analyzers.technical import analyze; r=analyze('600519.SH'); print(r.markdown[:500])"

# CLI 入口（参数兼容旧版）
venv/bin/python -m analysis.stock_analysis.cli 600519.SH --format markdown --output /tmp/report.md
venv/bin/python -m analysis.stock_analysis.cli 600519.SH --format html --output /tmp/report.html
venv/bin/python -m analysis.stock_analysis.cli 600519.SH --email --to user@example.com
```

## Part 1：行业概念分析

- **输入**：股票代码
- **流程**：
  1. `load_finance_wiki_context(code)` 获取行业/概念页摘要
  2. `_extract_stock_taxonomy()` 从个股 compiled 页 frontmatter `板块归类` 提取行业标签（如"光伏设备、太空光伏"），失败时 fallback 到 `fetch_stock_info(code)` 的 industry 字段
  3. 用 `_CONCEPT_ALIASES` 别名表扩展匹配范围（如"光伏设备" → 匹配"光伏"/"光伏-行业分析"/"太空光伏"等页面）
  4. `_scan_industry_pages()` 使用**加权评分制**（非 boolean matched）：精确匹配 +100、frontmatter tag +80、正文匹配 +30；placeholder -120、只在 related_stocks 出现 -100；score ≥ 60 入选
  5. 从高分行业页提取走势描述、景气度判断、估值分位（跳过低分和 placeholder 页面）
  6. **wiki 缺数据时按降级链补充**（2026-06-22 新增）：`_fxbaogao_industry_research()` → `_web_search_industry()`（百度兜底）
- **fxbaogao 行业研报补充**（2026-06-22 新增）：
  - 触发条件：wiki 无 trend/sentiment 数据时（`need_supplement`）
  - 数据源：`fxbaogao search "<行业> 行业景气度" --time last3mon --json` 取最新研报，`paragraph <id> --keyword <行业> --json` 取结构化 summary
  - 别名扩展：`_INDUSTRY_SEARCH_ALIASES`（如"化工原料" → "基础化工"）+ 模糊包含匹配（industry 含别名表 key）
  - 偏题过滤：title 强匹配优先（`title_strong`）> industryName 精确匹配 > summary 后置相关性检查（`_is_summary_relevant`，跳过"挂羊头卖狗肉"研报）
  - heading 降级：summary 内 `##/###` 统一降为 `####`，避免污染主报告 H2 结构
  - key 加载：自动从 `~/.hermes/.env` 读取 `FXBAOGAO_API_KEY`；key 缺失/subprocess 超时降级到百度搜索
- **细分题材动态**（2026-06-22 新增，`_fxbaogao_stock_themes()`）：
  - 触发条件：无论行业级数据是否齐全都展示（个股细分题材是选股核心信号）
  - 数据源：`fxbaogao search "<股票名>" --time last3mon` 取个股研报，`paragraph` 取 summary
  - 题材提取：`_extract_theme_segments()` 按信号词过滤段落（业务条线/产品价格/产能投产/新材料等），非整篇 summary 照搬
  - 输出：每篇研报标注机构来源，展示细分业务收入结构/产品均价/产能动态
- **输出**：Markdown 段落（所属行业/景气度/走势/研报观点/细分题材/概念/估值）

## Part 2：个股基本面

- **输入**：股票代码
- **流程**：
  1. `load_finance_wiki_context(code)` 取个股页（摘要/关键信息）
  2. wiki 有数据 → 标注来源"Finance Wiki"及更新时间
  3. wiki 缺数据 → web_search 补充并标注来源"[网络搜索]"
  4. `get_realtime_quotes` 拿最新价/涨跌幅
  5. `fetcher.fetch_financials` + `fetch_roa_roe` + `fetch_valuation` 拿财务数据
  6. wiki_key_info 去噪：过滤非目标股票的 A 股代码（`[0-9]{6}\.(SH|SZ|BJ)`）
- **输出**：Markdown 段落（一句话定位/关键信息/实时行情/财务概览）
- **wiki_context 提取要点**：`_parse_page()` 扩展了 key_info heading 匹配（支持 `### 1. 基本面与核心业务` 等数字编号段落 + taxonomy 关键词如"基本面"/"核心"/"关键"），去噪过滤含其他股票代码的句子。related page 扫描也引入评分制，related_stocks-only 不足以入选，正文必须有效且主题相关。

## Part 3：技术分析

两段式输出（2026-06-22 重构）：

### 3.1 技术指标分析（talib）

- **输入**：股票代码
- **数据源**：`fetch_history_by_lookback(code, "1y")` 取近 1 年日线（需 ≥30 行）
- **计算指标**（talib 0.6.8，venv 内已安装）：

| 指标 | talib 函数 | 输出判断 |
|---|---|---|
| 均线 MA5/10/20/60 | `talib.MA` | 多头/空头排列、交织纠缠；价格与 MA20/MA60 关系 |
| MACD(12,26,9) | `talib.MACD` | 金叉/死叉、红绿柱放大/缩小、DIF 与 DEA 位置 |
| RSI(14) | `talib.RSI` | ≥80 严重超买、≥70 超买、≤30 超卖、≤20 严重超卖 |
| KDJ(9,3,3) | `talib.STOCH` + J=3K-2D | J 值超买/超卖、K/D 金叉/死叉 |
| 布林带(20,2) | `talib.BBANDS` | 触上/下轨、带内位置 %、带宽收口/开口 |
| 量能 | 量比 = 当日/20 日均量 | 放量/缩量 + 量价配合判断 |
| 关键位 | 近 60 日高低点 + MA20 + 布林轨 | 距当前价最近的支撑/压力 |

- **输出**：每个指标一行加粗摘要 + 一行定性描述

### 3.2 历史相似走势预判

- **输入**：股票代码
- **流程**：纯委托 `analysis.technical_forecast`（相似走势回测 + 涨跌概率预测）
- **实现要点**：延迟 import（函数体内 import），避免循环依赖
- **输出**：Markdown 段落（概率分布表 / 相似案例 / 方向判断）

### 降级

- 3.1 失败（talib 不可用/数据不足）→ 输出 `⚠️ 技术指标分析暂时不可用`
- 3.2 失败（technical_forecast 异常）→ 输出 `⚠️ 历史相似走势预判暂时不可用`
- 两段独立 try/except，互不阻断

## Pipeline 编排

位于 `pipeline.py`，核心函数：

```python
def run(code: str) -> StockReport:
    """ 执行 3 分析，每部分独立 try/except 降级 """

def run_and_render(code: str, output_format: str = "markdown") -> str:
    """ 执行 + 拼接 Markdown / HTML """
```

## CLI 参数

| 参数 | 说明 |
|------|------|
| `ts_code`（位置参数） | 股票代码，如 600519.SH |
| `--format` | markdown / html / text |
| `--output / -o` | 输出文件路径 |
| `--email` | 发送邮件（需 SMTP 配置） |
| `--to` | 额外收件人地址（可多次） |
| `--verbose` | 详细日志 |

> ⚠️ **不支持 `--subject` 和 `--smtp-config`**：`cli.py` argparse 未定义这两个参数。邮件主题由 `mail_sender.py` 内部生成（格式：`{code}个股研报`），SMTP 配置硬编码读取 `$HOME/.hermes/smtp.json`。如需自定义主题需改 `mail_sender.py`，而非通过 CLI 传参。

## 数据源

| 层级 | 数据源 | 优先级 |
|------|--------|--------|
| 行业/概念 | Finance Wiki compiled → fxbaogao 行业研报 → 百度搜索 | wiki 缺数据时按此顺序降级 |
| 细分题材 | fxbaogao 个股研报（业务条线/产品价格/产能投产） | 独立于行业级，总是展示 |
| 基本面 | Finance Wiki + web_search 补充 | same |
| 技术面 | talib 技术指标（3.1）+ technical_forecast 相似回测（3.2） | 1 年日线 (talib) / 3 年日线 (回测) |
| 行情 | core/realtime_quote | realtime_quote → akshare |

## Pitfall

1. **technical_forecast 的 import**：`analyzers/technical.py` 必须在函数体内 import technical_forecast（延迟 import），避免 `fetcher.py` ↔ `analyzers/*` ↔ `technical_forecast` 循环依赖。
2. **stock_analyze.sh 必须用 `python -m`**（2026-06-22 已修复）：shell 脚本调用 CLI 时不能用 `python $CLI_PATH`（触发相对导入 ImportError），必须用 `python -m analysis.stock_analysis.cli` 并在 `REPO_ROOT` 目录下执行（`(cd "$REPO_ROOT" && python -m ...)`）。同时脚本不得传递 `--subject` 参数（CLI 不支持）。
3. **git mv 保留历史**：平迁文件（fetcher/wiki_context/mail_sender/html_renderer）必须用 `git mv` 而非 cp+rm，否则 `git log --follow` 追溯不到旧 commit。
4. **删除旧模块前的安全网**：全仓 grep `stock_report` 确认 0 命中再删，否则定时任务/外部引用断裂。
5. **任一 Part 失败不阻断**：Pipeline 的 try/except 必须包裹整个 Part 而非单个数据源调用，确保部分数据源超时不会阻塞后续 Part。
6. **wiki_context 提取精度**（2026-06-22 已修复）：`wiki_context.py` + `industry_concept.py` 经过朱雀方案优化后，已解决以下问题：
   - **行业映射不准**：从 fetcher industry（如"化学制品"）改为从个股 compiled 页 frontmatter `板块归类` 提取 taxonomy（如"光伏设备、太空光伏"），配合 `_CONCEPT_ALIASES` 别名表精准匹配 wiki 行业目录。
   - **key_info 噪音**：扩展 heading 匹配（支持 `### 1. 基本面与核心业务` 数字编号 + taxonomy 关键词），并过滤含非目标股票代码的句子。
   - **行业扫描太粗**：`_scan_industry_pages()` 用加权评分制替代 boolean matched（精确匹配 +100，placeholder -120，score ≥ 60 入选）。`_find_related_pages()` 同样评分化，related_stocks-only 不再足以入选。
   - **排查此类问题**：先确认 compiled 页 provenance 的 raw_files 和 compiled_at，再检查 wiki_context 提取逻辑。爬虫→raw→compile 链路通常正常，问题多在 pipeline 的上下文提取层。
7. **通达信/pytdx 可能不可用**：非交易时段或网络限制下 pytdx 无法发现服务器，fallback 到腾讯行情接口。报告仍可正常生成，日志中会打印 `pytdx 行情失败，fallback 腾讯` 警告，属于正常降级。
8. **Perplexity 不适合中文 A 股供应链/客户调研**（2026-07-09 实测）：对中国 A 股公司供应链/客户信息，Perplexity 返回泛化无源回答（无来源引用、回答偏通用框架）。应优先用 Google 搜索 + web_extract 直接抓取新闻源（东方财富、证券时报、雪球等），见 `references/supply-chain-research-2026-07-09.md`。

## 参考文献

- 重构方案：`/Users/loyuruan/.hermes/plans/2026-06-21_110753-stock-analysis-refactor.md`（朱雀方案）
- wiki_context 提取精度优化（朱雀方案）：`references/wiki-context-precision-optimization-2026-06-22.md`
- 旧模块迁移基线：`/tmp/stock_report_refs.txt`（全仓 grep 引用点清单）
