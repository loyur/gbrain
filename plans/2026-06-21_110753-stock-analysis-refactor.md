# 个股分析模块重构方案

> **For Hermes:** 实施阶段使用 subagent-driven-development，按 Task 逐个派子 agent 执行，两段评审（spec 合规 + 代码质量）。

**Goal:** 把 `analysis/stock_report/`（16 文件 ~5141 行）拆解为 `analysis/stock_analysis/`（3 部分结构 + 共享资产），保留可复用模块，统一入口与输出格式不变。

**Architecture:** 新模块分三层——**Part 1/2/3 分析层**（各自单一职责的 analyzer）+ **共享资产层**（fetcher / wiki_context / mail_sender / html_renderer 平迁）+ **CLI 编排层**（入口 + pipeline 编排）。Part 3 直接调用已独立的 `technical_forecast`，不重写技术分析。

**Tech Stack:** Python 3，tushare_mcp / realtime_quote / akshare（A 股 fallback），Markdown + HTML + SMTP。

---

## 1. 新模块目录结构

```
analysis/stock_analysis/
├── __init__.py                  # 模块导出，~15 行
├── cli.py                       # 新 CLI 入口，参数兼容旧版（--format/--output/--email/--to），~120 行
├── pipeline.py                  # 编排：Part1→Part2→Part3 数据流，组装 Markdown，~150 行
│
├── analyzers/                   # 3 部分分析层
│   ├── __init__.py
│   ├── industry_concept.py      # Part 1：行业概念分析（wiki 检索 + 走势/基本面），~200 行
│   ├── stock_fundamental.py     # Part 2：个股基本面（wiki 优先，网络搜索补充），~250 行
│   └── technical.py             # Part 3：薄封装 technical_forecast 调用，~80 行
│
├── fetcher.py                   # 【平迁】自 stock_report/fetcher.py，~556 行不动
├── wiki_context.py              # 【平迁】自 stock_report/wiki_context.py，~622 行不动
├── mail_sender.py               # 【平迁】自 stock_report/mail_sender.py，~148 行不动
├── html_renderer.py             # 【平迁】自 stock_report/html_renderer.py，~388 行不动
│
└── models.py                    # 轻量数据类（StockReport / PartResult），~60 行
```

### 每个文件的职责

| 文件 | 职责 | 依赖 |
|---|---|---|
| `cli.py` | 解析命令行（--format/--output/--email/--to/--symbol/--market），调用 pipeline | pipeline |
| `pipeline.py` | 编排 3 个 analyzer 的执行顺序，组装最终 Markdown，路由 HTML/邮件 | analyzers.* / html_renderer / mail_sender |
| `analyzers/industry_concept.py` | Part 1：用 `wiki_context` 检索所属行业/概念，生成行业走势+基本面 Markdown 段 | wiki_context / fetcher |
| `analyzers/stock_fundamental.py` | Part 2：个股基本面（wiki 优先 → 缺数据则 web_search 补），输出 Markdown 段 | wiki_context / fetcher / realtime_quote |
| `analyzers/technical.py` | Part 3：调 `analysis.technical_forecast` 取相似走势回测+涨跌概率，输出 Markdown 段 | technical_forecast（外部） |
| `fetcher.py` | 行情/财务/估值数据采集（**平迁，0 改动**） | tushare_mcp / akshare |
| `wiki_context.py` | wiki 上下文加载（**平迁，0 改动**） | 本地 finance wiki |
| `mail_sender.py` | SMTP 发送（**平迁，0 改动**） | smtplib |
| `html_renderer.py` | MD→HTML（**平迁，0 改动**） | markdown lib |
| `models.py` | `StockReport` / `PartResult` dataclass | — |

---

## 2. Part 1/2/3 数据流与依赖

```
                         ┌─────────────────────────────────────┐
                         │            cli.py                    │
                         │  parse args → pipeline.run(symbol)   │
                         └───────────────┬─────────────────────┘
                                         │
                         ┌───────────────▼─────────────────────┐
                         │            pipeline.py              │
                         │  1. resolve_symbol → market_code     │
                         │  2. Part1 → Part2 → Part3           │
                         │  3. concat Markdown                 │
                         │  4. route: html / email             │
                         └───┬───────────┬───────────┬─────────┘
                             │           │           │
              ┌──────────────▼──┐ ┌───────▼───────┐ ┌─▼──────────────────┐
              │  Part 1         │ │  Part 2       │ │  Part 3            │
              │ industry_concept│ │ fundamental   │ │ technical          │
              │ .py             │ │ .py           │ │ .py                │
              └──────┬──────────┘ └──────┬────────┘ └─────────┬──────────┘
                     │                   │                    │
          ┌──────────▼────────┐ ┌────────▼────────┐ ┌─────────▼──────────┐
          │ wiki_context.py   │ │ wiki_context.py │ │ technical_forecast/│
          │ (行业/概念检索)    │ │ (个股 wiki)     │ │ (相似走势+概率)    │
          └──────────┬────────┘ └────────┬────────┘ └────────────────────┘
                     │                   │
                     └─────────┬─────────┘
                          ┌────▼────┐
                          │fetcher.py│ (行情/财务/估值)
                          └────┬────┘
                 ┌─────────────┼─────────────┐
                 │             │             │
        tushare_mcp    realtime_quote    akshare(A股)
```

### 数据流转要点

- **Part 1** 依赖 `wiki_context` 检索个股所属的行业/概念标签 → 用 `fetcher` 拉行业指数走势 → 生成行业景气度+估值分位 Markdown
- **Part 2** 先查 `wiki_context` 取个股基本面（财报/业务/股东）→ 缺字段时 `web_search` 补充并标注来源 → `fetcher` + `realtime_quote` 提供实时数据
- **Part 3** 是纯委托：`technical.py` 把 symbol 透传给 `analysis.technical_forecast`，拿回结构化结果（相似走势 K 线、未来 N 日涨跌概率、回测统计），转成 Markdown 段
- **pipeline.py** 顺序执行 Part1→2→3，每个 Part 返回 `PartResult(title, markdown, meta)`，拼接成完整报告
- **任一 Part 失败不阻断整体**：捕获异常 → 该段写「⚠️ 此部分暂时不可用：<原因>」→ 继续后续 Part（和旧 reporter 行为一致，保证邮件总能发出来）

---

## 3. 引用更新清单

| 文件 | 当前 | 改为 | 改动类型 |
|---|---|---|---|
| `scripts/stock_analyze.sh:6` | `CLI_PATH="...analysis/stock_report/cli.py"` | `CLI_PATH="...analysis/stock_analysis/cli.py"` | 路径 |
| `scripts/SKILL.md:109` | 提及 `analysis/stock_report` | 改为 `analysis/stock_analysis` | 文档 |
| `analysis/technical_forecast/fetcher.py:28` | `from analysis.stock_report.fetcher import ...` | `from analysis.stock_analysis.fetcher import ...` | import |
| `analysis/technical_forecast/fetcher.py` 内其他对 `stock_report` 的引用（grep 确认） | `stock_report` | `stock_analysis` | import |
| 新 `analyzers/technical.py` | — | `from analysis.technical_forecast import ...` | 新增 import |
| 新 `pipeline.py` / `analyzers/*` | — | `from analysis.stock_analysis.fetcher import ...` 等 | 新增 import |

**必须 grep 全仓确认没有遗漏：**
```bash
grep -rn "stock_report" --include="*.py" --include="*.sh" --include="*.md" .
```
预期命中点全部改为 `stock_analysis`（删除的旧文件里的引用随删除消失，不算）。

---

## 4. 清理方案

### 4.1 保留文件——平迁（git mv 保历史）

```bash
mkdir -p analysis/stock_analysis/analyzers
git mv analysis/stock_report/fetcher.py        analysis/stock_analysis/fetcher.py
git mv analysis/stock_report/wiki_context.py   analysis/stock_analysis/wiki_context.py
git mv analysis/stock_report/mail_sender.py    analysis/stock_analysis/mail_sender.py
git mv analysis/stock_report/html_renderer.py  analysis/stock_analysis/html_renderer.py
```
**平迁文件 0 改动**（import 用相对路径或在 `__init__.py` 里 re-export，内部互引不涉及绝对包名）。

### 4.2 删除文件

```bash
git rm analysis/stock_report/reporter.py
git rm analysis/stock_report/cli.py
git rm analysis/stock_report/__init__.py
git rm analysis/stock_report/indicators.py
git rm analysis/stock_report/technical_engine.py
git rm analysis/stock_report/candlestick.py
git rm analysis/stock_report/fundamental_quality.py
git rm analysis/stock_report/valuation.py
git rm analysis/stock_report/events.py
git rm analysis/stock_report/templates/wiki_context_stub.py
git rm analysis/stock_report/tests/test_wiki_context.py
git rm analysis/stock_report/skillopt-benchmark.jsonl
# 空目录
rmdir analysis/stock_report/templates analysis/stock_report/tests 2>/dev/null || true
rmdir analysis/stock_report
```

### 4.3 删除前安全网

删除前先全仓 grep 确认被删文件**没有**被平迁 4 件之外的东西引用：
```bash
for f in reporter indicators technical_engine candlestick fundamental_quality valuation events; do
  echo "=== $f ==="
  grep -rn "stock_report\.$f\|stock_report/$f\|from \.$f\|import $f" --include="*.py" .
done
```
若有命中 → 先迁引用再删。

---

## 5. 风险点

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | `technical_forecast/fetcher.py` import `stock_report.fetcher`，删除旧包后断链 | Part 3 + TF 自身全挂 | **第一步就改 import**，改完立即 `python -c "from analysis.technical_forecast import fetcher"` 验证 |
| R2 | 平迁文件内部有 `from analysis.stock_report.xxx` 绝对 import | 平迁后自引用断裂 | grep 平迁 4 文件内部 import；统一改相对 import 或在 `__init__.py` re-export |
| R3 | `fetcher.py` 被 `technical_forecast/fetcher.py` 和新 `analyzers/*` 双向依赖，若新模块反过来 import technical_forecast 可能成环 | ImportError 循环 | `analyzers/technical.py` 只在函数体内 import technical_forecast（延迟 import），顶层不引 |
| R4 | `scripts/stock_analyze.sh` 还在跑旧路径的进程/定时任务 | 生产报错 | 改完路径，先 dry-run `bash scripts/stock_analyze.sh --symbol 600519 --format md`，再切定时任务 |
| R5 | 旧 `reporter.py` 里可能藏了 Part 1/2 需要的「行业概念→走势」数据拼接逻辑 | 新 analyzer 少数据 | 删 reporter 前先 `read_file` 通读 1476 行，把行业/概念相关的数据组装逻辑抽到 `industry_concept.py`；建议先写 Part 1/2 再删 reporter |
| R6 | `web_search` 在 Part 2 补数据时返回质量不稳/被限流 | Part 2 偶发空段 | 失败降级为「以 wiki 现有数据为准」，不抛异常；pipeline 已有 try/except 兜底 |
| R7 | `stock_report/__init__.py` 若有 `__all__` 导出被外部 `from analysis.stock_report import X` 用到 | 删除后外部 ImportError | 删前 `grep -rn "from analysis.stock_report import" .` 确认；命中则在新 `stock_analysis/__init__.py` 提供同名导出 |
| R8 | `mail_sender`/`html_renderer` 若引用了旧 reporter 的常量/模板路径 | 邮件/HTML 渲染挂 | 平迁后单独跑 smoke test：`html_renderer.render("# test")` + `mail_sender.send(...)` |
| R9 | git mv 后历史虽然在，但 PR diff 会显示「删+增」，review 噪音大 | review 体验差 | commit message 写明「平迁 4 文件，0 改动」，用 `git log --follow` 验证历史可追 |

---

## 6. 执行建议

### 6.1 难度判定

**中等。** 无算法创新，纯结构重构 + 接线。难点集中在：
- `reporter.py` 1476 行里「哪些逻辑属于 Part 1/2」的归属判定（需要精读）
- 循环依赖规避（R3）
- 保证删除旧包那一刻全仓 import 树是自洽的（R1/R2/R7）

### 6.2 执行顺序（严格串行的关键路径）

```
Task 0  全仓 grep 基线  → 建立「所有 stock_report 引用点」清单
Task 1  git mv 4 个保留文件到 stock_analysis/，建 __init__.py / models.py
Task 2  改 technical_forecast/fetcher.py 的 import（+ grep 命中的其他点）
        → python -c 验证 TF 可导入  ★ 关键里程碑，此时旧包还在，可回滚
Task 3  写 analyzers/technical.py（Part 3，最简单，先打通）
        → pipeline.py 骨架 → cli.py → 跑通 --format md 最小闭环
Task 4  写 analyzers/stock_fundamental.py（Part 2）
Task 5  写 analyzers/industry_concept.py（Part 1）  ← 需先精读 reporter.py
Task 6  更新 scripts/stock_analyze.sh + scripts/SKILL.md
Task 7  全量回归：md / html / email 三种输出都跑通
Task 8  删除旧 stock_report/ 下 12 个文件 + 空目录
Task 9  最终 grep：grep -rn stock_report . 应 0 命中
```

### 6.3 可并行子任务

以下与关键路径解耦，可派子 agent 并行：

- **A（并行）**：精读 `reporter.py` 1476 行，产出「逻辑归属表」——哪些函数 → Part1 / Part2 / 删除。**Task 5 的前置，但和 Task 1-4 并行。**
- **B（并行）**：审计 `fetcher.py` / `wiki_context.py` / `mail_sender.py` / `html_renderer.py` 内部的绝对 import，确认平迁后是否需要改相对 import（R2）。**Task 1 前或同期。**
- **C（并行）**：写 `models.py` 的 dataclass + 单测。**独立，任何时候。**
- **D（并行）**：为 Part 3 写薄封装的契约测试（mock technical_forecast 返回）。**Task 3 同期。**

### 6.4 执行角色建议

- **朱雀（主控）**：Task 0/2/6/8/9（关键路径 + 引用更新 + 清理验证），以及整体 review
- **子 agent A**：reporter.py 精读（产出归属表）
- **子 agent B**：平迁文件 import 审计
- **子 agent C**：Task 3-5 按 TDD 写 analyzer（一个 agent 一个 Part，串行，因为 Part 间共享 pipeline 接口约定）

### 6.5 验收标准

- [ ] `grep -rn stock_report .` → 0 命中
- [ ] `python -c "from analysis.stock_analysis import cli; from analysis.technical_forecast import fetcher"` → 无错
- [ ] `bash scripts/stock_analyze.sh --symbol 600519 --format md` → 产出含 Part1/2/3 三段的 Markdown
- [ ] `--format html` → 产出 HTML，样式与旧版一致
- [ ] `--email --to x@y` → 邮件发出，三段齐全
- [ ] 某个 Part 数据源失败时，报告仍能产出（该段降级为提示文案）
- [ ] `git log --follow analysis/stock_analysis/fetcher.py` → 历史可追到旧 stock_report 时期

---

## 附：与旧版行为兼容性矩阵

| 旧 cli.py 参数 | 新 cli.py | 说明 |
|---|---|---|
| `--format md/html` | ✅ 保留 | |
| `--output <path>` | ✅ 保留 | |
| `--email` | ✅ 保留 | |
| `--to <addr>` | ✅ 保留 | |
| `--symbol <code>` | ✅ 保留 | |
| `--market a/hk/us` | ✅ 保留 | A 股为主，其他兼容 |
| 旧 reporter 的 `--indicators/--no-candlestick` 等技术分析开关 | ❌ 移除 | 技术分析已独立到 technical_forecast，其参数由 TF 自己管 |
