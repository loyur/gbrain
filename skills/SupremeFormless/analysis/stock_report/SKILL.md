---
name: stock_report
description: 个股投资研究报告生成模块（4 层架构：Data/Signal/Decision/Report）。对标券商投行标准；CLI 入口 `analysis/stock_report/cli.py <CODE>`，输出 Markdown/HTML。wiki_context.py 完整版已落地（commit d61dca1c，2026-06-17）：4 类市场路径 + frontmatter 3-tier fallback。fetcher.py 多市场路由已落地（commit 2933799f → 2026-06-17 refactor）：A 股/港股/美股/台湾股。港股：tushare pro_hk_daily → Tencent HTTP K-line；美股：yfinance → Tencent HTTP 实时。Scope：SF 主要 A 股（2026-06-17 主公明确），港股/美股/台湾股支持保留但不在主公日常使用范围。
version: 1.2.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [supremeformless, analysis, stock-report, individual-stock, research]
    related_skills: [supremeformless, supremeformless-scoring, supremeformless-sentiment]
---

# stock_report — 个股投资研究报告生成模块

## 概述
对标券商投行标准的个股研究报告生成器。按四层架构设计：
**Data Layer → Signal Layer → Decision Layer → Report Layer**。

参考 vibe-trading `report-generate` 专业投研报告标准。

## 模块结构
```
analysis/stock_report/
├── __init__.py              # 导出 main_analyze 入口
├── SKILL.md                 # 本说明文件
├── cli.py                   # CLI 入口：python cli.py 300724.SZ
├── fetcher.py               # Data Layer：Tushare/DB/AKShare 数据获取
├── indicators.py            # Signal Base：TA-Lib + 本地指标（MA/MACD/RSI/BOLL/KDJ/CCI/ADX）
├── technical_engine.py      # Signal → 三维复合信号（趋势+均值+量价投票）
├── candlestick.py           # Signal → 15 种 K 线形态检测
├── fundamental_quality.py   # Signal → 财务质量分析（YoY/QoQ/ROE 趋势）
├── valuation.py             # Signal → 估值分析（PE-Band/PB-ROE/目标价）
├── events.py                # Signal → 公司事件驱动（财报/大宗交易）
├── wiki_context.py          # T0 Finance Wiki 上下文读取（个股页/相关概念页，只读）
└── reporter.py              # Report Layer：专业研报格式化输出
```

## 报告结构
1. **投资摘要** — 4-5 个核心结论要点
2. **Finance Wiki 知识库补充** — 读取 `finance/compiled/个股分析/<CODE>-<名称>.md` 和相关概念/复盘页，补充公司、产业链、历史事件和来源锚点
3. **核心观点** — 3 段数据支撑（估值/技术/基本面）
4. **行情与估值** — PE-Band 分位 + PB-ROE + 目标价
5. **技术分析** — 三维复合信号 + K 线形态 + 均线 + 关键价位
6. **基本面分析** — YoY/QoQ + ROE 趋势 + 财务质量评估
7. **催化剂分析** — 机构覆盖、事件驱动
8. **风险提示** — 3-5 条具体风险 + 影响程度
9. **投资建议** — 评级 + 方向 + 仓位 + 期限 + 三维评分卡

## 评级体系
| 综合评分 | 评级 |
|----------|------|
| 23-30 分 | 买入 🟢 |
| 17-22 分 | 中性 🟡 |
| 0-16 分 | 回避 🔴 |

## 技术指标
- TA-Lib（pandas 降级备选）：MA/MACD/RSI/ADX
- 本地指标库（`src/indicators/`）：BOLL/KDJ/CCI/OBV/ATR
- **复合信号**：EMA(12/26)+ADX(趋势) + BB+RSI(均值回归) + OBV+量比(量价)
- **K 线形态**：15 种（锤子线、吞没、十字星、三白兵、三乌鸦等）

## 用法

### 默认工作流（主公 2026-06-17 指令：个股分析默认发邮件）

**主公说"个股分析 / 分析某只股票 / 看看 X" 时，大象默认走 `scripts/stock_analyze.sh <code>`**——已默认带 `--email`，自动发 HTML 报告到 `~/.hermes/smtp.json` 配置的收件人（当前 `ruanzeyu@gmail.com`）。**不要直接跑 `cli.py`**（cli.py 不发邮件）。

```bash
# 默认入口（自动发邮件）
~/.hermes/skills/SupremeFormless/scripts/stock_analyze.sh <code>

# 跳过邮件（仅本地测试 / 调试 / 静默分析时）
~/.hermes/skills/SupremeFormless/scripts/stock_analyze.sh <code> --no-email  # 注：当前 wrapper 暂未支持此 flag，临时方案：直接跑 cli.py
cd /path/to/SupremeFormless && source .env && venv/bin/python analysis/stock_report/cli.py <code> --format markdown --output /tmp/<code>.md
```

`scripts/stock_analyze.sh` 内部：调 `cli.py --format html --output <html> --email --subject "<code>个股研报"` + 默认从 `~/.hermes/smtp.json` 读 SMTP 配置（`from=3581232358@qq.com to=ruanzeyu@gmail.com`，SSL 465）。

**回执路径**（主公需要本地存档时）：HTML 报告写到 `outputs/stock_reports/<code>_<timestamp>.html`。

### Finance Wiki 知识库

- `wiki_context.py` 完整版已落地（commit `d61dca1c`，2026-06-17）：4 类市场路径（A 股/港股/美股/台湾股）+ frontmatter 3-tier fallback + 7 错误兜底场景 + 相关页 / 概念摘要 / 历史事件。
- **路径**：`/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/`（注意：不是 `~/.hermes/memory/MacClaw/`，每个 profile 独立）。如果 `find` 用 `MacClaw` 这个名字搜根目录返回 0，**先确认搜的是 `~/.hermes/skills/rainevo/memory/`**（这是知识库实际位置）。
- **数据源不存在时**：`has_content=False` 兜底，reporter 输出"本地 Wiki 未找到该股票"提示，不抛异常。

### 已知 Pitfall：raw f-string 里 `{1,3}` 陷阱

实现时遇到的 Python 坑，**新加正则代码必须复查**：

```python
# ❌ 错：f-string 把 {1,3} 当成 tuple 表达式
m = re.search(rf"^#{1,3}\s*(?:{pattern})[^\n]*$", body, re.MULTILINE)
# 实际生成的正则：^#(1, 3)\s*(?:摘要)[^\n]*$（完全失效）

# ✅ 对：双花括号转义
m = re.search(rf"^#{{1,3}}\s*(?:{pattern})[^\n]*$", body, re.MULTILINE)
# 实际生成的正则：^#{1,3}\s*(?:摘要)[^\n]*$
```

测试 `test_extract_section_curly_brace_in_heading_limitation` 主动验证此 bug。`wiki_context.py` line 281 修复记录在 commit `d61dca1c`。

```bash
cd /path/to/SupremeFormless
source .env
venv/bin/python analysis/stock_report/cli.py 300724.SZ
```

## 主公偏好与 Scope（2026-06-17 明确）

### Scope 原则：SF 主要 A 股

- **SF 默认 scope = A 股**（`.SH` / `.SZ` / `.BJ`）。个股分析、组合、监控、报告等默认针对 A 股。
- **港股 / 美股 / 台湾股支持保留**（代码已落地 — `wiki_context.py` 4 类市场路径 commit `d61dca1c` + `fetcher.py` 多市场路由 commit `2933799f`），**但不在主公日常使用范围**。
- **验证默认用 A 股**（如 `600519.SH` / `688286.SH` / `000001.SZ`），**不要**为了"四市场完整性验证"硬跑 `00100.HK` / `BABA.US` / `2317.TW`。
- **主公没说"扩展到港股/美股" → 不主动加 fetcher 改造 / wiki 验证 / 数据源扩展**。主公明确说"主要是 A 股"后,港股/美股路径上的进一步工作（财务字段、估值、行业分析、目标价）默认不做。

### 数据源原则（2026-06-17 主公明确 + 2026-06-17 港美股分支落地）

- **行情数据**：`skills.SupremeFormless.data.tushare_mcp_client.call_tushare`（Tushare Pro API）+ `skills.SupremeFormless.core.realtime_quote.get_realtime_quotes` 优先，**全市场覆盖**。
- **akshare 只作 A 股 fallback**（ad-hoc 兜底）；港股/美股**不要**走 akshare 适配器（`stock_zh_a_hist` 无对应实现，是 `fetcher.py` 改造时发现的 AttributeError 根因）。
- **港股兜底策略**（无 Tushare Pro 高级积分时）：
  1. `tushare_mcp_client.call_tushare('pro_hk_daily', ...)` 优先（需 Tushare Pro >2000 积分）
  2. Tencent HTTP K-line 兜底（`https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=hk<CODE>,day,,,{count},qfq`）— 无 qfq，港股长线回测影响有限
- **美股兜底策略**（无 Tushare Pro 高级积分时）：
  1. yfinance（本地库，无需积分）— 日期需 `YYYY-MM-DD` 格式
  2. Tencent HTTP 实时行情兜底（仅最新价，`https://qt.gtimg.cn/q=us<CODE>`）
- **数据源选型优先级**：`tushare_mcp` → `core/realtime_quote` → `akshare_client.fetch_stock_daily`（仅 A 股）→ HTTP/yfinance 兜底。
- **A 股 fetcher.py 修复记录**（2026-06-17）：原 `akshare_client.stock_zh_a_hist`（**不存在**）改用 `akshare_client.fetch_stock_daily`（wrapper 提供的统一接口）+ tushare 优先；这是 A 股 fetcher 的 bug 修复，**不是港股扩展的副产物**。

### 主公原话（2026-06-17）

> "数据源不是调用tushare或实时行情模块吗"（fetcher 港股改造时，主公纠正数据源原则）
> "我们主要是 A 股" + "验证不需要用港股啊"（港股端到端验证被否定时）

## Sister Modules（v2 起新增）

- **`analysis/technical_forecast/`** — 历史相似走势 + 涨跌概率预测（独立子模块）
  - **触发场景**：主公要"明天 / 未来 5 天 / 未来 10 天大致涨跌 + 概率"
  - **入口**：`venv/bin/python analysis/technical_forecast/cli.py <CODE>`（三档周期输出：明天 / 5d / 10d）
  - **核心算法**：标准化皮尔逊 r + 量能相关系数（0.7/0.3）+ 汉明距离辅助 + softmax 加权
  - **准确率**（v2 2026-06-17 落地）：1d 51-55%（vs 随机基线 38-39%，显著优于）；5d/10d 仍弱于动量基线
  - **状态**：**未集成到 stock_report 主报告**——v2 准确率 < 55% 集成阈值未明确；002600 10d 方向 v1/v2 反转（v1 偏空 → v2 偏多）有模型不稳定风险
  - **何时集成**：v3 准确率≥55% + 1d/5d 全部显著优于基线 + 方向反转问题解决
  - **reporter 集成参考**：在 `reporter.py` 技术分析章节末尾用 `try / except ImportError` 包装调用 `from skills.SupremeFormless.analysis.technical_forecast import predict` —— 模块存在则追加 subsection，不存在静默跳过

## Finance Wiki 上下文

- 报告生成时优先读取本地 T0 知识库：`skills/rainevo/memory/MacClaw/finance/compiled/`。
- 个股页匹配：A 股 `compiled/个股分析/<CODE>-<名称>.md`，港股 `compiled/个股分析/港股/<CODE>.HK-<名称>.md`，美股 `compiled/个股分析/美股/<TICKER>.US-<名称>.md`，台湾股 `compiled/个股分析/台湾股/<CODE>.TW-<名称>.md`；相关页匹配：其他 compiled 页面中包含股票代码或名称的页面。
- Wiki 读取只做上下文补充，不写入 Wiki，不替代行情/财务/公告数据；报告必须标注路径、更新时间和来源锚点。

## 已知缺陷（2026-06-17 起需注意）

### 数据质量警示（2026-06-17 实战 + 后续观察）

读 stock_report 输出时必须**主动核对**以下信号，命中即降级处理：

| 信号 | 含义 | 处置 |
|------|------|------|
| **情景目标价 vs 当前价严重背离**（如目标价 ¥2-7 vs 当前 ¥72） | SF 估值模型对周期股 PE 假设偏激进 | **目标价段落不采信**；只在 PE 估值带参考 |
| **主营业务描述模板化**（如 MEMS 公司被写"半导体芯片设计/制造/封测"） | fetcher 数据模板兜底 | 用 Tushare 实时核对（`fetcher.fetch_stock_info`） |
| **行业分析章节「待分析」**（4.2/4.3 显示 `待分析`） | 数据模板未填全 | 手动补查行业数据或忽略该节 |
| **上市板块/行业归类错误**（如科创板被写"主板"） | stock_basic 板块字段缺失 | Tushare `stock_basic` 直接核对 `list_date` |
| **Finance Wiki 节点显示「本地 Wiki 未找到」** | 个股 Wiki 页缺失（`MacClaw/finance/compiled/个股分析/<CODE>-<名称>.md` 不存在） | 走 wiki 编译（玄武 / 派白虎补页） |

**统一收口**：任何命中以上信号的数据点必须标 `[UNSOURCED]` 或 `[STALE]`，不得作为硬结论；研报输出只作为"辅助决策草案"，最终结论必须人工核对 T0/T1 来源（见 SF umbrella §数据源优先级）。

> **历史缺陷 #1（`wiki_context.py` 模块缺失）已于 commit `d61dca1c`（2026-06-17）修复落地**：622 行完整实现（4 类市场路径 + frontmatter 3-tier fallback）已入库并 tracked。`templates/wiki_context_stub.py` 作为历史模板保留在仓库中（同次 commit），供后续类似 fallback 场景参考。本节不再作为缺陷追踪，保留此说明以避免重复派工去"修复"一个已不存在的缺陷。

## 个股分析任务派工指引（2026-06-17 主公确认）

- **任务语义**：「个股分析 X」「分析一下 X」= 研究/分析类，但**不**是 L4 特难方案（不需要"是否值得买/什么价位买"的研究方案）。
- **执行链**：大象不直接 `web_extract` 写分析（Pitfall 55），派执行角色跑 `cli.py` 出标准研报。
- **难度判定**：
  - CLI 跑通 + 报告正常 = L1 简单 → 派青蛇（qwen27b 跑命令够用）
  - 涉及多模块修复或数据回填 = L2 中等 → 派青龙直派
  - 用户要"投资方案/买卖建议/止损位" = L4 特难 → 派朱雀出方案 → 青龙执行
- **2 件套验证**（Pitfall 41）：
  - 件套 1：执行角色回传（文件路径 + 大小 + 退出码 + tier + verdict）
  - 件套 2：`ls -la` 报告文件确认产出
- **crystallize 必跑条件**：触发"新发现"（如新的数据质量缺陷）→ 跑 `python3 -m skills.rainevo.cli crystallize` → auto_confirm → retry_pending 三步闭环。
