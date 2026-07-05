# Macraw 文件名约定速查 — 迁移前快照 (2026-07-05)

> 本文件记录 macraw 目录在中文→英文 slug 迁移之前的文件名分布特征和映射规则。
> 用于：① 理解现有的 37K 文件数据架构 ② 辅助迁移方案设计 ③ 供编译 pipeline 引用映射表。

---

## 1. 基础数据

| 指标 | 数值 |
|---|---|
| macraw 文件总数 | **37,461** |
| 含中文的文件 | **36,294 (96.9%)** |
| 纯英文文件 | 1,133 (3.1%) |
| 中文目录 | **41** 个（含子目录） |
| 磁盘占用 | 165 MB |
| 配偶 macwiki 体积 | 47 MB (3,950 文件) |

## 2. 目录结构

```
macraw/
├── ai/              (649 文件, 4.1 MB) — AI 技术笔记
│   ├── AI技术与模型/
│   ├── AI工程与工具链/
│   ├── AI架构研究/
│   ├── AI热点与信息/
│   ├── Agent运行经验/
│   ├── 工作流程/
│   ├── 系统架构/
│   ├── 系统运维/
│   ├── 经验沉淀/
│   ├── 自动进化/
│   ├── 记忆系统/
│   ├── hermes-session/
│   ├── raw/AI技术与模型/
│   ├── raw/AI热点与信息/
│   └── raw/经验沉淀/
│
├── finance/         (36,760 文件, 160 MB) — 金融数据
│   ├── 知识星球/      (16,445) — 最大板块，知识星球 crawl
│   ├── 其他新闻/      (10,923) — 财经新闻爬虫
│   ├── 个股分析/      (3,768) — 个股研究报告
│   ├── raw/           (1,946) — 原始素材暂存区
│   ├── 宏观分析/      (1,839) — 宏观市场分析
│   ├── stock/         (667) — 股票基本页（数字子目录+数字文件名）
│   ├── 每日信息汇总/  (462) — 每日市场摘要
│   ├── 市场热点/      (348) — 板块热点
│   ├── 雪球/          (174) — 雪球帖子
│   ├── 交易规则/      (57) — 交易制度规则
│   ├── 政策/          (51) — 政策法规
│   ├── AI算力/        (17) — AI+算力分析
│   ├── 方法论/        (12) — 投资方法论
│   ├── 研报纪要/      (1) — 研究报表汇总
│   ├── 新能源/        (7)
│   ├── 消费医药/      (4)
│   ├── 散户情绪/      (4)
│   ├── 周期行业/      (4)
│   └── 宏观研究/      (3)
│
└── reading/         (49 文件) — 读书笔记（几乎全英文）
```

## 3. 文件名模式分类

### 模式 A: `YYYYMMDD_HHMMSS-source-title-ID.md` — **86% (32,182 文件)**

```
示例: 20260312_103830-cls-财联社3月12日早间新闻精选-184.md
结构: 日期(8)_时间(6)-来源-中文标题-ID(数字).md

来源前缀分布（TOP 20）:
  18,228  知识星球
   5,847  韭研公社
   2,024  新浪财经
   1,382  东方财富研报
     835  cls
     507  财联社
     453  同花顺
     436  eastmoney
     298  perplexity_search
     123  央视新闻
     104  雪球
     100  慧博投研
      94  新华社
      80  发现报告(财报)
     ...  (共 ~50+ 来源前缀)
```

**绝大多数**来自爬虫/知识星球自动抓取的内容，标题部分含大量中文和长字符串（常有 URL encode 残留如 `23E6AEB5E5AD9023`）。

### 模式 B: `CODE.MARKET-中文公司名.md` — **8.3% (3,102 文件)**

```
示例: 000001.SZ-平安银行.md
      000002.SZ-万科Ａ.md
      300750.SZ-宁德时代.md
      600519.SH-贵州茅台.md
      920058.BJ-华洋赛车.md

代码格式: 6位数字.2位字母 (SZ/SH/BJ/HK/US)
中文名可能含全角字符（如 `万科Ａ` 中间的全角Ａ）

覆盖目录: finance/个股分析/、finance/stock/（部分）
```

### 模式 C: `YYYY-MM-DD-title.md` — **0.2% (80 文件)**

```
示例: 2026-04-14-宁德时代.md
      2026-04-25-daily-news.md       ← 已英文
      2026-05-04-daily-news.md       ← 已英文

覆盖目录: finance/宏观分析/、finance/每日信息汇总/ 等
少量跨日分析或独立页面。
```

### 模式 D: `NNNNNN_NNNNNN.md` — **1.8% (666 文件)**

```
示例: 121888_000026.md
      121912_688372.md

全数字文件名，位于 finance/stock/NNNNNN/ 子目录下。
stock/ 目录层级: stock/000026/121888_000026.md
（6位股票代码目录 → 随机ID_股票代码.md）
已全部为英文路径 + 数字文件名，无需迁移。
```

### 模式 E: 纯英文文件名 — **3% (1,133 文件)**

```
示例: index.md, CHANGELOG.md
      conclusion-xxx.md, ai-research-2026-05.md, knowledge-e03-xxx.md
      mu-us-micron.md, reading-perplexity-xxx-2026-07-02.md

跳过迁移。
```

### 模式 F: 自由命名（ai/ 板块为主）— **~0.8% (~300 文件)**

```
示例: 主会话路由铁律-2026-04-07强化版.md
      browser-use-技术研究报告.md
      B01-任务派发标准流程.md
      B02-超时管理与升级策略.md

ai/ 板块的非结构化命名，混合中英文、编号、日期。
```

## 4. 特殊字符分布

| 特征 | 数量 |
|---|---|
| 括号 `()` | 1,231 文件 |
| 多个点号 `.*.*` (含 stock code) | 3,360 文件 |
| `&` 符号 | 14 文件 |
| 空格 | 38 文件 |

## 5. 目录映射表

### ai/ 板块

| 当前路径 | 建议英文 slug |
|---|---|
| ai/AI技术与模型 | ai/ai-tech-models |
| ai/AI工程与工具链 | ai/ai-engineering-toolchain |
| ai/AI架构研究 | ai/ai-architecture-research |
| ai/AI热点与信息 | ai/ai-trends-info |
| ai/Agent运行经验 | ai/agent-experience |
| ai/工作流程 | ai/workflows |
| ai/系统架构 | ai/system-architecture |
| ai/系统运维 | ai/system-operations |
| ai/经验沉淀 | ai/learnings |
| ai/自动进化 | ai/auto-evolution |
| ai/记忆系统 | ai/memory-system |
| ai/raw/AI技术与模型 | ai/raw/ai-tech-models |
| ai/raw/AI热点与信息 | ai/raw/ai-trends-info |
| ai/raw/经验沉淀 | ai/raw/learnings |

### finance/ 板块

| 当前路径 | 建议英文 slug |
|---|---|
| finance/个股分析 | finance/stock-analysis |
| finance/宏观分析 | finance/macro-analysis |
| finance/宏观研究 | finance/macro-research |
| finance/研报纪要 | finance/research-notes |
| finance/每日信息汇总 | finance/daily-digest |
| finance/市场热点 | finance/market-hotspots |
| finance/知识星球 | finance/zsxq |
| finance/其他新闻 | finance/other-news |
| finance/雪球 | finance/xueqiu |
| finance/散户情绪 | finance/retail-sentiment |
| finance/AI算力 | finance/ai-computing |
| finance/新能源 | finance/new-energy |
| finance/周期行业 | finance/cyclical-industries |
| finance/消费医药 | finance/consumer-healthcare |
| finance/方法论 | finance/methodology |
| finance/政策 | finance/policy |
| finance/交易规则 | finance/trading-rules |
| finance/群围观记录 | finance/group-chat-logs |
| finance/raw/个股分析 | finance/raw/stock-analysis |
| finance/raw/宏观研究 | finance/raw/macro-research |
| finance/raw/散户情绪 | finance/raw/retail-sentiment |
| finance/raw/每日信息汇总 | finance/raw/daily-digest |
| finance/raw/金融地产 | finance/raw/finance-real-estate |
| finance/raw/AI算力 | finance/raw/ai-computing |

## 6. Stock Name → English Slug 参考

TOP 50 股票名称的推荐英文 slug：

| 中文 | Slug | 代码 |
|---|---|---|
| 贵州茅台 | moutai | 600519.SH |
| 宁德时代 | catl | 300750.SZ |
| 比亚迪 | byd | 002594.SZ |
| 中兴通讯 | zte | 000063.SZ |
| 药明康德 | wuxi-apptec | 603259.SH |
| 海天味业 | haitian-flavoring | 603288.SH |
| 中国平安 | ping-an | 601318.SH |
| 万科 | vanke | 000002.SZ |
| 五粮液 | wuliangye | 000858.SZ |
| 招商银行 | cmb | 600036.SH |
| 工业富联 | foxconn-industrial | 601138.SH |
| 中芯国际 | smic | 688981.SH |
| 寒武纪 | cambricon | 688256.SH |
| 中微公司 | amec | 688012.SH |
| 北方华创 | naura | 002371.SZ |
| 迈瑞医疗 | mindray | 300760.SZ |
| 恒瑞医药 | hengrui-medicine | 600276.SH |
| 美的集团 | midea | 000333.SZ |
| 格力电器 | gree | 000651.SZ |
| 海尔智家 | haier-smart-home | 600690.SH |
| 紫金矿业 | zijin-mining | 601899.SH |
| 万华化学 | wanhua-chemical | 600309.SH |
| 长江电力 | yangtze-power | 600900.SH |
| 海康威视 | hikvision | 002415.SZ |
| 京东方 | boe-tech | 000725.SZ |
| 立讯精密 | luxshare | 002475.SZ |
| 隆基绿能 | longi-green | 601012.SH |
| 通威股份 | tongwei | 600438.SH |
| 阳光电源 | sungrow | 300274.SZ |

## 7. Wikilink 影响参考

macwiki 当前引用 macraw 文件的 wikilink 规模：

| 指标 | 数值 |
|---|---|
| macwiki 文件数 | 3,950 |
| 总 wikilink 数 | 12,076 |
| 引用 finance/ 路径的 | ~7,240 |
| **含中文路径的唯一目标** | **4,545** |
| **含中文路径的总引用次数** | **9,906** |
| 引用 个股分析/ 的唯一目标 | ~2,800 |
| 引用 知识星球/ 的唯一目标 | ~1,600 |
| 引用 ai/ 中文文件的 | ~50 |

Wikilink 格式：`[[finance/个股分析/000001.SZ-平安银行|显示名]]`，路径完整包含中文目录和文件名。可通过映射表做全量 sed 替换。

## 8. 来源缩写映射

模式 A 的文件名中包含 source 前缀，建议迁移时统一缩写：

| 来源全称 | 建议缩写 |
|---|---|
| 知识星球 | zsxq |
| 韭研公社 | jygs (jiuyan) |
| 新浪财经 | sina |
| 东方财富研报 | eastmoney-research |
| 发现报告(财报) | fxbaogao-financial |
| 发现报告(国泰海通) | fxbaogao-gtja |
| 财联社 | cls |
| 同花顺 | ths (tonghuashun) |
| 东方财富 | eastmoney |
| 央视新闻 | cctv-news |
| 新华社 | xinhua |
| 慧博投研 | huibo |
| perplexity_search | perplexity |

## 9. 数据来源

本文件的统计数据来自 2026-07-05 的现场采集：
```bash
find ~/.hermes/skills/rainevo/memory/macraw -type f -name '*.md' | wc -l          # 37,461
find . -type f | perl -ne 'print if /[^\x00-\x7F]/' | wc -l                       # 36,294 (含中文)
find . -type d | perl -ne 'print if /[^\x00-\x7F]/' | sort                         # 41 (中文目录)
# 各模式统计见上方
```
完整迁移方案见 `~/.hermes/plans/macraw-slug-migration-plan.md`。
