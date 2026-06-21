---
name: stock-analysis
description: SupremeFormless 个股分析模块 — 3 层架构（行业概念 → 个股基本面 → 技术分析）。覆盖 CLI 入口、Pipeline 编排、Analyzer 开发、出口格式。
version: 1.0.0
author: 大象
platforms: [linux, macos]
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
  2. `fetch_stock_info(code)` 获取行业归属
  3. 从 wiki 行业页提取走势描述、景气度判断、估值分位
  4. 从概念目录（AI算力/新能源/消费医药等）检索相关概念
  5. wiki 缺数据时 web_search 补充
- **输出**：Markdown 段落（所属行业/景气度/走势/概念/估值）

## Part 2：个股基本面

- **输入**：股票代码
- **流程**：
  1. `load_finance_wiki_context(code)` 取个股页（摘要/关键信息）
  2. wiki 有数据 → 标注来源"Finance Wiki"及更新时间
  3. wiki 缺数据 → web_search 补充并标注来源"[网络搜索]"
  4. `get_realtime_quotes` 拿最新价/涨跌幅
  5. `fetcher.fetch_financials` + `fetch_roa_roe` + `fetch_valuation` 拿财务数据
- **输出**：Markdown 段落（一句话定位/关键信息/实时行情/财务概览）

## Part 3：技术分析

- **输入**：股票代码
- **流程**：纯委托 `analysis.technical_forecast`（相似走势回测 + 涨跌概率预测）
- **实现要点**：延迟 import（函数体内 import），避免循环依赖
- **输出**：Markdown 段落（概率分布表 / 相似案例 / 方向判断）

## Pipeline 编排

位于 `pipeline.py`，核心函数：

```python
def run(code: str) -> StockReport:
    """ 执行 3 分析，每部分独立 try/except 降级 """

def run_and_render(code: str, output_format: str = "markdown") -> str:
    """ 执行 + 拼接 Markdown / HTML """
```

## CLI 参数（兼容旧版）

| 参数 | 说明 |
|------|------|
| `ts_code`（位置参数） | 股票代码，如 600519.SH |
| `--format` | markdown / html / text |
| `--output / -o` | 输出文件路径 |
| `--email` | 发送邮件（需 SMTP 配置） |
| `--to` | 额外收件人地址（可多次） |
| `--subject` | 邮件主题 |
| `--smtp-config` | SMTP 配置文件路径 |

移除参数：`--no-color`、技术分析开关（已委托到 technical_forecast）

## 数据源

| 层级 | 数据源 | 优先级 |
|------|--------|--------|
| 行业/概念 | Finance Wiki compiled | tushare MCP → realtime_quote → akshare(A 股) |
| 基本面 | Finance Wiki + web_search 补充 | same |
| 技术面 | technical_forecast（历史相似走势回测） | Tushare / Tencent HTTP / yfinance |
| 行情 | core/realtime_quote | realtime_quote → akshare |

## Pitfall

1. **technical_forecast 的 import**：`analyzers/technical.py` 必须在函数体内 import technical_forecast（延迟 import），避免 `fetcher.py` ↔ `analyzers/*` ↔ `technical_forecast` 循环依赖。
2. **CLI 运行方式**：`python analysis/stock_analysis/cli.py` 会因相对导入失败，必须用 `python -m analysis.stock_analysis.cli` 或走 `scripts/stock_analyze.sh`。
3. **git mv 保留历史**：平迁文件（fetcher/wiki_context/mail_sender/html_renderer）必须用 `git mv` 而非 cp+rm，否则 `git log --follow` 追溯不到旧 commit。
4. **删除旧模块前的安全网**：全仓 grep `stock_report` 确认 0 命中再删，否则定时任务/外部引用断裂。
5. **任一 Part 失败不阻断**：Pipeline 的 try/except 必须包裹整个 Part 而非单个数据源调用，确保部分数据源超时不会阻塞后续 Part。

## 参考文献

- 重构方案：`/Users/loyuruan/.hermes/plans/2026-06-21_110753-stock-analysis-refactor.md`（朱雀方案）
- 旧模块迁移基线：`/tmp/stock_report_refs.txt`（全仓 grep 引用点清单）
