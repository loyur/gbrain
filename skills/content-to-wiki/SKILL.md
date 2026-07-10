---
name: content-to-wiki
version: 1.13.0
description: 外部内容（微信文章、网页文章、市场日报等）→ macraw（raw层）→ macwiki（compiled层，3方向）通用入库流程。3 方向：daily-info → 每日信息汇总；concept-stock → 概念/个股 wiki；独立分类（methodology/policy/trading-rules 等）→ 对应 wiki 目录。v1.13.1 补充独立分类第三路由。
triggers:
  - 微信文章
  - 公众号文章
  - 网页链接
  - 外部内容入库
  - macraw 入库
  - 保存到 wiki
  - 保存到 brain
  - 入库到 brain
  - 网页文章保存
  - 内容收录
  - 保存这篇文章
  - 文章入库
  - TMT日报
  - 市场日报
  - 弹幕组
  - 入库
  - 网页保存
  - 深度巡查 macraw
  - macraw 审计
  - 审计 macraw
  - 巡查 macraw
  - 健康检查 macraw
  - 检查原始内容库
  - 全面巡检
  - macraw 全面检查
  - 每日信息汇总补编译
  - 补编译
  - 重编恢复
  - 从 macraw 重编
  - daily info overwritten
  - 重新编译融合
  - 融合重编
  - 全面重编
  - wiki 重编
  - 重编个股 wiki
  - 过时标注
  - 冲突标注
  - 重新编译 wiki
---

# Content to Wiki — 外部内容入库通用流程

## 定位

当用户分享外部内容时，自动遵循 **raw → compiled** 双步入库：
- **raw** → 保存完整原文到 `macraw/`（macraw 本身即 raw 层，**不嵌套 `raw/` 子目录**）
- **compiled** → 精炼摘要到对应的 wiki 板块

> ⚠️ **macraw 入库目录规则（2026-07-06 v1.11.0 确立，2026-07-08 v1.13.1 补充）**：
> macraw/finance 入库按**编译目标**分类（不是按内容主题/来源），三条主路径：
> - `macraw/finance/daily-info/` — 当日信息流（市场/行业/政策/宏观/散户情绪等综合信息），编译到 `finance/每日信息汇总/{date}`
> - `macraw/finance/concept-stock/` — 涉及具体概念/板块/个股的深度材料，编译到概念 wiki 或个股 wiki
> - **其他独立分类**（methodology/trading-rules/policy/market-hotspots/new-energy 等 16 个活跃子目录） — 编译到各自对应的 `finance/{category}/{slug}`，不经过每日信息汇总或概念路由
>
> 编译方向：
> 1. `daily-info/` → `finance/每日信息汇总/{date}`
> 2. `concept-stock/` → `finance/{板块}/{概念}.md` 或 `finance/个股分析/{code}-{name}.md`（经 Step 3.5 检测门决定走概念还是个股）
> 3. **methodology/trading-rules/policy/market-hotspots/new-energy/ai-computing/cyclical-industries/consumer-healthcare 等** → `finance/{中文 category}/{slug}`（直接编译到对应分类目录，不经过 daily-info 或 concept-stock 路由）
>
> **旧目录**（daily-digest/zsxq/stock-analysis/other-news 等）新旧划断保留，不再新增文件。

**与同类 skill 的分工：**
- `daily-reading-note`：豆瓣读书笔记专用（Perplexity 搜索 → macraw/reading → macwiki/reading）
- `news-data-ingest`：A股财经/股票内容入库到 `news_data` 表（雪球/研报等 → DB）
- `content-to-wiki`：**通用外部内容**（市场日报、TMT日报、公众号文章、网页文章、方法论等 → brain）

## 覆盖范围与管道边界（v1.11.0 / v1.13.1）

content-to-wiki **覆盖**以下所有 compiled 页面类型（domain=finance 时触发）。

**三条主编译方向**：

| macraw 目录 | 方向 | compiled 目标 |
|------------|------|-------------|
| `daily-info/` | **A：每日信息汇总** | `finance/每日信息汇总/{date}` |
| `concept-stock/` | **B-1：概念 wiki** | `finance/{板块}/{概念}.md` |
| `concept-stock/` | **B-2：个股 wiki** | `finance/个股分析/{code}-{name}.md` |
| **其他独立分类**（methodology/trading-rules/policy/market-hotspots/new-energy/ai-computing/cyclical-industries/consumer-healthcare 等） | **C：独立分类 wiki** | `finance/{中文 category}/{slug}` |

> 🔴 **v1.11.0 约束**：不再有 Step 4a/4b/4c 附加路由。编译就是 3 选 1：进每日信息汇总 / 概念/个股 wiki / 独立分类 wiki。一篇文章**不跨方向**编译。

**数据流关系（v1.13.1 完整）**：
```
外部内容入库
     │
     ├──→ daily-info/ ───────────────→ 方向 A：finance/每日信息汇总/{date}
     │
     ├──→ concept-stock/ ─── Step 3.5 ───→ 方向 B-1：finance/{板块}/{概念}
     │                               └──→ 方向 B-2：finance/个股分析/{code}-{name}
     │
     └──→ methodology/policy/trading-rules/... ──→ 方向 C：finance/{category}/{slug}
```

**关键约束**（2026-07-06 v1.11.0 / 2026-07-08 v1.13.1 更新）：
- content-to-wiki 产出三件事：① raw 入库到对应子目录 ② 编译到唯一目标（3 方向选 1） ③ 验证
- **一篇 raw 只走一个编译方向**——不交叉编译到其他方向
- 方向 A（每日信息汇总）由 cron 独占维护，content-to-wiki 不直接写入
- 方向 C 直接编译到 `finance/{中文 category}/{slug}`，category 映射见下方映射表

## 路由决策表（v1.13.1 — macraw 入库判定）

入库第一步是判定 raw 走 `daily-info/` 还是 `concept-stock/`。判定依据是**编译目标**，不是内容主题或来源。

### macraw 目录判定（必读 — Step 3 执行前先判定）

| 内容特征 | macraw 目录 | 编译方向 |
|---------|-----------|---------|
| 当日市场综述、TMT日报、大盘盘面、宏观利率/汇率、政策快讯、行业新闻速递、散户情绪/群聊汇总、知识星球当日快讯 | `macraw/finance/daily-info/` | → 每日信息汇总 |
| 聚焦特定概念板块的产业链深度（算力、光模块、半导体、新能源、机器人等） | `macraw/finance/concept-stock/` | → 概念 wiki |
| 聚焦 1-3 只特定个股的深度分析（雪球个股专栏、券商个股研报、调研纪要） | `macraw/finance/concept-stock/` | → 个股 wiki（Step 3.5 判定） |

**判定规则（LLM 回答 1 个问题）**：
> 本文的分析主体是**当日综合信息流**（涵盖多个不相关主题/板块/个股的当日快讯汇总），还是**聚焦特定概念/板块/个股**的深度材料？
> - 综合信息流 → `daily-info/`
> - 聚焦单一主题 → `concept-stock/`

**边界情况**：
- TMT日报/市场日报即使提到具体个股/概念，主体是综合信息流 → `daily-info/`
- 产业链深度即使举例多个个股，主体是产业链 → `concept-stock/`（概念 wiki）
- 纯个股研报 → `concept-stock/`（Step 3.5 会判定走个股 wiki）

### 完整路由决策表

| 内容类型 | macraw 目录 | 编译方向 |
|---------|-----------|---------|
| **市场日报 / TMT日报 / 弹幕组** | `macraw/finance/daily-info/{前缀}-{date}` | → `finance/每日信息汇总/{date}` |
| **宏观/政策/利率快讯** | `macraw/finance/daily-info/{前缀}-{date}` | → `finance/每日信息汇总/{date}` |
| **散户情绪/群聊汇总** | `macraw/finance/daily-info/{前缀}-{date}` | → `finance/每日信息汇总/{date}` |
| **知识星球当日快讯** | `macraw/finance/daily-info/{前缀}-{date}` | → `finance/每日信息汇总/{date}` |
| **行业/产业链深度**（算力/半导体/新能源等） | `macraw/finance/concept-stock/{前缀}-{date}` | → `finance/{板块}/{概念}.md`（概念 wiki） |
| **个股分析/研报/调研纪要** | `macraw/finance/concept-stock/{前缀}-{date}` | → `finance/个股分析/{code}-{name}.md`（Step 3.5 → Step 4-stock） |
| **AI/技术/方法论文章**（非金融） | `macraw/ai/{slug}` | → `ai/{板块}/` |
| **读书笔记** | `macraw/reading/{slug}` | → `reading/{板块}/` |

> ⚠️ **散户情绪仍走 daily-info**：散户情绪/群聊汇总作为当日信息流的一部分，编译到每日信息汇总的对应章节，不再单独编译到 `finance/散户情绪/`。下方的「散户情绪分类规则」用于判定内容是否属于散户情绪（从而入 daily-info），而非单独编译出口。

## 散户情绪分类规则（2026-07-05 新增）

路由表里「群聊汇总/散户情绪」一行引用本节。

### 两步判定法（LLM 必须依次回答 2 个问题，再查表）

**问题 1 — 来源类型（单选）：**
- A. 微信群聊汇总类公众号 / 知识星球群聊精华 / 社交平台散户讨论帖 / 散户自媒体情绪贴
- B. 券商研报 / 官方公众号（交易所、行业协会）/ 财经媒体（财联社、证券时报等）/ 数据统计平台
- C. 不确定

**问题 2 — 内容特征（多选）：**
- i. 纯情绪表达（「看多」「看空」「割肉」「抄底」「踏空」「被割了」）
- ii. 含技术指标（K线、均线、MACD、量能）
- iii. 含机构席位 / 资金流向数据
- iv. 含结构化分析（研报引用、财务数据、估值模型）

### 判定结果表

| 来源类型 | 内容特征 | 判定结果 |
|---------|---------|---------|
| A | 含 i（可同时含其他） | ✅ **散户情绪** |
| A | 不含 i 且含 ii/iii/iv | ⚠️ 不确定 → 检查标题是否有「情绪」「围观」关键词 → 有则 ✅ 散户情绪，无则 ❌ 专业分类 |
| B | 任意 | ❌ **不走散户情绪**，走对应专业分类 |
| C | 含 i 且不含 ii/iii/iv | ✅ **散户情绪** |
| C | 不含 i 或含 ii/iii/iv | ❌ **不走散户情绪**，走对应专业分类 |

**核心原则**：来源优先级 > 关键词匹配。群聊内容即使分析深入也走散户情绪；券商内容即使含情绪表达也走专业分类。

> 三条铁律（macraw=源文档 / 先读再编译 / 不覆盖必须编译融合）详见 `rainevo/wiki-content-management/references/wiki-conventions-index.md §1`。

## 工作流

### Step 1: 获取内容
用 `web_extract` 或 `mcp_glm_web_reader_webReader` 获取全文。保留来源标题和 URL。

### Step 1.5: 一键派朱雀（AI/技术/方法论文章）
如果文章属于 **AI/技术/方法论/架构/综述** 类，在保存 raw 的同时或之后，立即派 **朱雀** 做深度研究：
- `delegate_task(background=true, goal="深度研究...", context="原始文章已入库 brain: macraw/ai/{slug}", toolsets=["file","search","web"])`
- 评估内容对我们 Hermes Agent 体系是否有借鉴价值
- 产出中文评估报告（结论 + 对比分析 + 可借鉴改进点 + 路线图）
- 朱雀完成后结果自动回传，大象不需要等待或轮询
- **slug 前缀**：AI/技术类文章无论来自微信还是网页，统一用 `macraw/ai/{英文标识}-{date}`

### Step 2: 重复内容检测

在用 MCP 写入之前，**必须执行以下两种检测（不可跳过）**。

**检测方法 1 — title 相似度检测：**
- 用 `mcp_rainevo_search` 或 `mcp_rainevo_list_pages` 搜索标题关键词或 slug 前缀：`macraw/{标识}-*`

**检测方法 2 — content 前 200 字指纹匹配：**
- 取待入库内容的前 200 字符（去除空格/换行后），在 brain 中搜索该文本片段
- 如果原文尚未获取（需先 web_extract），可先用 title 检测，获取全文后再补做指纹匹配

**处理逻辑（两种方法任一命中即拦截）：**
- 两种检测均未命中 → 继续 Step 3
- 任一检测命中且确认完全重复（同来源+同日期+同标题）→ 跳过入库，告知用户「该内容已于今日入库」
- 任一检测命中但版本不同 → 询问用户是否要覆盖或追加


### Step 2.5: 🛑 写入前强制路径校验（不可跳过，2026-07-06 Phase 2 新增）

> **位置**：重复检测之后、保存 raw 之前。

**执行逻辑**：
1. 在 Step 3 判定目标路径后，校验路径是否在 **Active 目录白名单** 中：
   - **finance 域**（全部 19 个子目录均可写）：`daily-info/`、`concept-stock/`、`daily-digest/`、`stock-analysis/`、`stock/`、`zsxq/`、`xueqiu/`、`other-news/`、`macro-research/`、`macro-analysis/`、`market-hotspots/`、`retail-sentiment/`、`policy/`、`methodology/`、`trading-rules/`、`ai-computing/`、`new-energy/`、`consumer-healthcare/`、`cyclical-industries/`
   - **ai 域**：`macraw/ai/`（14 个子目录均可写）
   - **reading 域**：`macraw/reading/`（平铺结构）
   - `raw/` 为历史遗留，不建议新增写入
2. 如果路径不在白名单 → **拒绝写入**，报错：`⛔ 写入目标 {path} 不是 Active 目录，拒绝写入。请检查路由决策。`
3. 白名单来源：`macwiki/finance/index.md` 的「Active 目录白名单」段落。
4. LLM 写入前必须**精准归类**到合适的子目录（按内容主题），不得全部堆入 `daily-info/`。

### Step 3: 保存 raw 到 macraw

**macraw 路径规则（2026-07-06 v1.12.0 更新）：**
- macraw 3 域不变（finance/ai/reading），子目录细分归类
- **finance 域 19 个子目录全部 active**，按内容主题精准归类：
  - 信息流类 → `daily-info/`、`daily-digest/`、`zsxq/`、`xueqiu/`、`other-news/`
  - 深度分析类 → `concept-stock/`、`stock-analysis/`、`stock/`
  - 行业/板块类 → `ai-computing/`、`new-energy/`、`consumer-healthcare/`、`cyclical-industries/`
  - 宏观/政策类 → `macro-research/`、`macro-analysis/`、`policy/`、`market-hotspots/`
  - 方法/规则类 → `methodology/`、`trading-rules/`、`retail-sentiment/`
- 非金融类：
  - `macraw/ai/{slug}`（AI/技术文章）
  - `macraw/reading/{slug}`（读书笔记）
- **禁止写入** `macraw/finance/raw/` 或任何旧目录（daily-digest/zsxq/stock-analysis/ai-computing/other-news 等）
- **旧目录文件保留不动，新旧划断**

**slug 前缀规范：**
| 来源 | 前缀 | 示例 |
|------|------|------|
| 微信/公众号 | `macraw/wx-{标识}-{date}` | `macraw/wx-deepseek-analysis-2026-07-01` |
| 弹幕组/TMT日报 | `macraw/danmu-{标识}-{date}` | `macraw/danmu-tmt-daily-2026-06-30` |
| 知识星球 | `macraw/zsxq-{标识}-{date}` | `macraw/zsxq-market-talk-2026-07-01` |
| 网页文章 | `macraw/web-{标识}-{date}` | `macraw/web-sag-llm-architecture-2026-07-01` |
| 研报 | `macraw/report-{标识}-{date}` | `macraw/report-cicc-outlook-2026-07-01` |
| 政策解读 | `macraw/policy-{标识}-{date}` | `macraw/policy-new-energy-subsidy-2026-07-01` |
| 行业新闻 | `macraw/industry-{标识}-{date}` | `macraw/industry-semiconductor-cycle-2026-07-01` |
| 其他 | `macraw/{英文标识}-{date}` | `macraw/methodology-xxx-2026-07-01` |

**slug 生成技巧（给 LLM 使用）：**
- 将中文标题翻译为英文关键词 slug 再拼接
- 示例：`「DeepSeek 新版本对算力格局的影响」` → `macraw/wx-deepseek-compute-impact-2026-07-01`
- 保持 20-40 字符以内，用连字符分隔
- ⚠️ **slug 避免中文汉字** — Rainevo MCP `put_page` 的自动 tag reconciliation 在中文 slug 下会报 `addTag failed: page not found` 错误
- 示例：`macraw/danmu-tmt-daily-2026-06-30`
- 用内容类型的英文/pinyin 缩写作为标识，保持可读性

**优先方法 — 直接文件系统写入（write_file）：**

> 🔴 **不要用 `put_page(slug="macraw/...")`**。gbrain source 根是 `macwiki/`，slug 带 `macraw/` 前缀会让文件错误落到 `macwiki/macraw/...`（嵌套）。这是一个反复出现的系统性 bug（2026-07-03、2026-07-07 两次复发），完整记录见 `references/put-page-nesting-trap-shared.md`。

```
write_file(
    path="~/.hermes/skills/rainevo/memory/macraw/finance/{子目录}/{标识}-{date}.md",
    content="..."
)
```

物理 macraw 根 = `~/.hermes/skills/rainevo/memory/macraw/`（与 macwiki 平级，不在 macwiki 内）。

**fallback 方法 — gbrain capture CLI（当 write_file 不可用时）：**
```bash
# 注意：capture CLI 同样有路径陷阱，slug 不能带 macraw/ 前缀
# 改为直接 cp 到物理路径
cp /tmp/content_raw.md ~/.hermes/skills/rainevo/memory/macraw/finance/{子目录}/{标识}-{date}.md
```

frontmatter 格式：
```yaml
---
type: raw
date: YYYY-MM-DD
source: 来源名称
original_url: 原链接
tags: [相关标签]
---
```

**fallback 方法 — gbrain capture CLI（当 MCP 连续失败时）：**
```bash
# 🔴 不要用 --slug macraw/...，gbrain source root 是 macwiki/，会嵌套。
# 正确做法：cp 直接到物理路径
cp /tmp/content_raw.md ~/.hermes/skills/rainevo/memory/macraw/{domain}/{子目录}/{标识}-{date}.md
```

### Step 3.5: 🔴 个股分析强制路由检测门（不可跳过）

**位置**：raw 保存（Step 3）之后、compiled 编译（Step 4）之前。
**触发条件（v1.11.0）**：仅当 raw 入库到 `macraw/finance/concept-stock/` 时执行。若 raw 入库到 `daily-info/`，**跳过本步**，直接走方向 A（每日信息汇总）。
**目的**：判定 concept-stock 内的文章走概念 wiki（方向 B-1）还是个股 wiki（方向 B-2），避免个股内容被误编到概念/板块目录。

**检测流程（LLM 必须依次回答以下 3 个问题，全部为"是"才判定为纯个股分析文章）：**

**问题 1 — 内容主体**：本文的分析主体是否聚焦于 1-3 只**特定个股**（含股票代码或明确公司名），而非泛行业/产业链？
- ✅ 是：全文围绕 1-3 只个股展开，行业信息只是该个股的背景
- ❌ 否：分析对象是整个行业/板块/产业链（即使文中举例若干个股）

**问题 2 — 内容深度**：原文是否包含该个股的以下至少 2 项？
- a) 业绩/财务数据（营收、净利、毛利率、PE、ROE 等）
- b) 订单/产能/客户进展（具体客户名、订单量、产能数据）
- c) 技术壁垒/产品定位（该公司独有技术、市场份额、卡位分析）
- d) 估值/投资逻辑（针对该股的买卖逻辑、目标价、催化剂）

**问题 3 — 标题/来源信号**：标题或来源是否包含个股分析信号？
- 标题含股票代码、个股名称、"个股"、"深度"、"研报"、"调研"等
- 来源为雪球个股专栏、券商个股研报、调研纪要等

**判定结果与路由（v1.11.0）：**

| 问题 1-3 | 判定 | 路由 |
|---------|------|------|
| 全部"是" | ✅ **纯个股分析文章** | → **方向 B-2：个股 wiki**（Step 4-stock，`finance/个股分析/{code}-{name}`） |
| 问题 1 或 2 为"否" | ❌ 概念/产业链文章 | → **方向 B-1：概念 wiki**（Step 4，`finance/{板块}/{概念}`） |

**强制约束**：
- 判定为纯个股分析后，**禁止**创建概念 wiki 页（如 `finance/AI算力/xxx.md`），**禁止**交叉编译到每日信息汇总
- 判定为纯个股分析后，即使 raw 文件物理位于 `concept-stock/` 目录，compiled 仍只写入个股 wiki
- 此检测门不可因"觉得 Step 4c 会兜底"而跳过——v1.11.0 已移除 Step 4c，个股编译只有 Step 4-stock 一个出口

**典型正向案例**（判定为纯个股分析）：
- 雪球「高测股份磷化铟分析」→ 个股 wiki `finance/个股分析/688556.SH-高测股份`
- 券商「海光信息深度研报」→ 个股 wiki `finance/个股分析/688041.SH-海光信息`
- 调研纪要「某公司专家访谈」→ 对应个股 wiki

**典型负向案例**（不判定为纯个股分析，走正常行业流程）：
- 「全球磷化铟产业链深度」→ 行业板块页（即使举例高测股份，主体是产业链）
- 「光模块板块 2026 展望」→ 行业板块页 + 个股交叉编译

### Step 4: 编译到 wiki

> 🔴 **前置检查**：如 Step 3.5 判定本文为「纯个股分析文章」，**跳过本 Step 及 4b**，直接转 [Step 4-stock](#step-4-stock-个股-wiki-主编译纯个股分析文章专用)。本 Step 仅处理行业/产业链/方法论/日报类内容。

**⚠️ 编译执行顺序约束（不可违反）：**
1. raw 写入（Step 3）必须在 compiled 写入（Step 4）之前完成
2. compiled 写入到行业板块页必须在每日信息汇总（由 cron 编译，content-to-wiki 不碰）之前完成
3. Step 3.5 必须先于 Step 4 执行——纯个股分析文章不走本 Step

根据路由决策表选目标目录，创建 compiled 页。

**compiled frontmatter 模板（以下字段全部必填，不可以省略任一字段）：**
```yaml
---
type: compiled
domain: {domain}
category: {category}
status: published
date: YYYY-MM-DD
confidence: medium
provenance:
  workflow: content-to-wiki
  compiled_at: YYYY-MM-DD
  raw_slug: macraw/{标识}-{date}
tags: [标签1, 标签2]
---
```
**字段约束说明：**
- `type` 枚举：`raw` | `compiled` | `analysis` | `concept`（compiled 页面固定为 `compiled`）
- `domain` 可选值：`finance` / `ai` / `reading`
- `category` **必须使用中文 canonical 名称，禁止使用英文别名或自造值**。当 macraw 文件来自英文别名目录（如 `ai-computing`）时，必须映射到中文 canonical 名（如 `AI算力`）。
  - domain=finance 时，category 必须是以下白名单之一（禁止自造新值）：
>    ⭐ category 白名单以 wiki-conventions-index.md §4.2-4.4 为准
  - domain=ai 时，category 必须是：`AI技术与模型`, `AI工程与工具链`, `AI基础设施`, `AI产品与应用`, `Agent与自动化系统`, `Agent运行经验`, `AI热点与信息`, `记忆系统`, `自动进化`, `工作流程`, `治理安全与评测`
  - domain=reading 时无 category 约束
- **macraw 子目录 → compiled category 映射表（domain=finance 时）：**
   ⭐ 需与 wiki-conventions-index.md §4.5 保持一致
  ```
  macraw/finance/ai-computing/    →  category: AI算力
  macraw/finance/daily-digest/    →  category: 每日信息汇总
  macraw/finance/stock/           →  category: 个股分析
  macraw/finance/stock-analysis/  →  category: 个股分析
  macraw/finance/macro-analysis/  →  category: 宏观研究
  macraw/finance/policy/          →  category: 政策
  macraw/finance/market-hotspots/ →  category: 方法论（或对应行业板块）
  macraw/finance/methodology/     →  category: 方法论
  macraw/finance/new-energy/      →  category: 新能源
  macraw/finance/retail-sentiment/→  category: 散户情绪
  macraw/finance/zsxq/            →  category: 每日信息汇总
  macraw/finance/xueqiu/          →  category: 个股分析
  ```
  **写入前必须验证**：当 domain=finance 时，检查 category 值是否在 finance 白名单中。不在白名单则拒绝写入，重新评估 category 映射。
- `status` 枚举：`draft` | `published` | `archived`（compiled 页面固定为 `published`）
- `confidence` 枚举：`low` | `medium` | `high`（compiled 页面默认 `medium`）
- `date` 为内容日期，**不是**编译日期（`compiled_at` 才是编译日期）
- `provenance.workflow` 必须为 `content-to-wiki`
- `tags` 至少包含一个分类标签（如 `每日信息汇总`）+ 内容关键词标签

**⚠️ compiled 页面写入规则 — 追加而非覆盖：**
`put_page` 是**覆盖操作**（替换完整页面）。写入已存在的 compiled 页时，必须先 `get_page` 读取原内容，合并后整体写入。禁止用新内容覆盖旧内容。

**compiled body 模板：**
```
# {标题}

## 核心摘要
2-3 句概括文章核心内容。

## 关键要点
- 要点 1：...
- 要点 2：...
- 要点 3：...
- 要点 4：...

[[macraw/{slug}|原始文档]]
```

> 🔴 **P0 规则（v1.12.0 新增，2026-07-06 重申）— content-to-wiki 禁止 put_page 到每日信息汇总 compiled 页面**
> - `finance/每日信息汇总/{date}` 由 cron `rainevo.py compile daily` 独占维护
> - 交叉编译（Step 4a 旧逻辑）已永久移除
> - 如需反映入库内容到每日信息汇总，由 cron compile pipeline 侧处理，content-to-wiki 不做

#### Step 4b: 概念指数交叉编译（domain=finance 时执行）

当 Step 4 编译的内容 domain=finance 时，**必须检测**是否涉及已知概念指数并增量追加到对应概念 wiki 页面。

**触发条件**（全部满足）：
1. domain=finance
2. Step 4 编译目标不是概念 wiki 页本身（避免自引用循环）
3. 原文内容与至少一个已知概念指数有语义关联

**概念检测方法（三条路径，按优先级依次尝试）**：

1. **路径 A — 股票代码反向映射**：从原文提取的股票代码 → 查该股所属概念板块 → 映射到概念指数
   - 提取 A 股代码（`000001.SZ`、`688981.SH` 等格式，或纯数字 6 位）→ 通过 tushare 概念成分表反向查找所属概念
   - 如果原文包含个股信息，此路径最可靠

2. **路径 B — 概念名直接匹配**：检查原文标题+正文前 1600 字是否包含已知概念名称（≥5 字非泛词）
   - 已知概念列表参见 `wiki_classification.yaml` 的 `finance.subcategories` 各 category 下的 allowed 列表
   - 常见概念示例：人工智能、光模块、HBM、算力、CPO、机器人、储能、创新药 等

3. **路径 C — LLM 语义判断（兜底）**：当路径 A/B 未命中时，LLM 根据正文内容判断是否涉及已知概念
   - 使用 `mcp_rainevo_search(query=\"{概念名}\")` 搜索现有概念 wiki 页面作为参考
   - 仅当 LLM 置信度 ≥ medium 时触发编译

**概念 slug 计算规则**：
- slug 格式：`finance/{category}/{concept_stem}.md`
- `category` = 检测到的大类（如 `AI算力`、`新能源`、`医药`、`高端制造` 等）
- `concept_stem` = 概念名经过别名映射后的结果（关键别名映射：`AI算力+高速铜连接` → `铜缆高速连接`、`AI算力+铜连接` → `铜缆高速连接`；无别名则直接使用 subcategory 末段）
- **注意**：category 必须在 `wiki_classification.yaml` 的 `finance.categories` 白名单中

**概念 wiki frontmatter 模板（新建页面时使用）**：
```yaml
---
title: {概念名}
type: concept
domain: finance
category: {category}
stock_count: N
concept_code: {概念代码}.TI
created: YYYY-MM-DD
tags:
  - 概念题材
  - {概念名}
status: draft
confidence: medium
---
# {概念名}

## 概念简介

{概念} 是同花顺/国证概念题材板块，共 N 只成分股。

## 关联个股

成分股清单待补充。概念代码：{concept_code}

> 数据来源：同花顺 iFinD
```

**概念 wiki 追加流程（6 步标准化，不可跳过中间步骤）**：

1. **计算概念 slug**：按上述 slug 计算规则得到目标 `finance/{category}/{concept_stem}`
2. **读取现有概念页面**：`mcp_rainevo_get_page(slug="finance/{category}/{concept_stem}")`
   - 返回 not found → 按上方模板**新建**概念 wiki 页面
   - 返回有内容 → 进入第 3 步
3. **提取摘要**：从当前入库的原文中提炼 2-4 句与该概念直接相关的核心信息（涨价/供需/政策/技术突破等定量定性要点）
4. **拼接追加内容**：在已有页面 body 末尾追加新章节：
   ```
   ## {date} 更新

   {摘要内容}

   > 来源：[[macraw/{raw_slug}|原始文档]]
   ```
5. **保留完整内容写入**：`mcp_rainevo_put_page(slug="finance/{category}/{concept_stem}", content=合并后完整内容)`
   - ⚠️ **必须包含原有所有内容 + 新追加章节**，不可覆盖
6. **验证**：`mcp_rainevo_get_page(slug="finance/{category}/{concept_stem}")` 确认可读

**概念检测评分卡（总分 ≥ 3 才触发 Step 4b）**：

| # | 判断标准 | 分值 |
|---|---------|------|
| 1 | 原文包含已知概念的显式提及（概念名出现在标题或正文前 200 字） | +3 |
| 2 | 原文通过股票代码反向映射关联到概念板块 | +2 |
| 3 | LLM 判断内容与概念语义高度相关（置信度 high） | +2 |
| 4 | LLM 判断内容与概念语义相关（置信度 medium） | +1 |
| 5 | 主公明确要求「也编译到概念 wiki」 | +3 |

#### Step 4c: 个股交叉编译（domain=finance 时执行）

当 Step 4 编译的内容 domain=finance 时，**必须检测**是否涉及特定个股并增量追加到对应个股 wiki 页面。

**触发条件**（全部满足）：
1. domain=finance
2. 原文包含至少一个有效的 A 股代码或明确的个股名称引用

**个股检测方法（LLM 主导 + 格式校验）**：

1. **从原文提取候选个股**：LLM 扫描全文提取：
   - 标准格式的股票代码：`{6位数字}.{交易所前缀}`（如 `688981.SH`、`300059.SZ`）
   - 纯 6 位数字代码（LLM 需推断交易所）
   - 被明确讨论的个股名称（如「海光信息本周涨幅…」「联特科技发布…」）
2. **股票代码校验规则**：
   - **SZ（深交所）**：`000/001/002/003/200/300/301` 前缀
   - **SH（上交所）**：`600/601/603/605/688/689` 前缀
   - **BJ（北交所）**：`400/83x-87x/920` 前缀（`920xxx` 自动修正为 `.BJ`）
   - **HK**：5 位数字
   - **TW**：4 位数字
   - **US**：`[A-Z]{1,6}.US` 格式
   - 纯 6 位数字无前缀时：LLM 根据数字范围推断交易所
3. **歧义名称过滤**：以下名称不触发个股编译（`_STOCK_AMBIGUOUS_NAMES`）：
   - 常见歧义词如「新能源」「半导体」「光模块」等属于板块名而非个股名
4. **股票名称别名系统**：LLM 识别常见简称/别名（如「中芯」→「中芯国际」、「海光」→「海光信息」）

**个股 wiki slug 格式**：
- 格式：`finance/个股分析/{code}.{exchange}-{name}.md`
- 示例：`finance/个股分析/300059.SZ-东方财富.md`
- `name` 使用官方全称（不是简称）

**个股 wiki frontmatter 模板（新建页面时使用）**：
```yaml
---
title: "{股票名称}"
type: stock_wiki
domain: finance
category: 个股分析
stock_code: "{code}.{exchange}"
stock_name: "{股票名称}"
tags:
  - 个股
  - {所属概念1}
  - {所属概念2}
created: YYYY-MM-DD
updated: YYYY-MM-DD
status: draft
confidence: medium
---
# {股票名称}

## 关键验证点

| 验证点 | 验证内容 | 验证方式 |
|--------|----------|----------|
| ... | ... | ... |

## 最新动态

{摘要内容}

> 来源：[[macraw/{raw_slug}|原始文档]]
```

**个股 wiki 追加流程（6 步标准化，不可跳过中间步骤）**：

1. **计算个股 slug**：按格式 `finance/个股分析/{code}.{exchange}-{name}.md`
2. **读取现有个股页面**：`mcp_rainevo_get_page(slug="finance/个股分析/{code}.{exchange}-{name}")`
   - 返回 not found → 按上方模板**新建**个股 wiki 页面
   - 返回有内容 → 进入第 3 步
3. **提取个股相关信息**：从原文中提炼与该个股直接相关的核心信息（业绩/订单/技术/产能/观点等），2-5 句精炼摘要
4. **拼接追加内容**：在已有页面末尾追加（或找到"最新动态"章节末尾追加）：
   ```
   ### {date} {来源}

   {摘要内容}

   > 来源：[[macraw/{raw_slug}|原始文档]]
   ```
5. **保留完整内容写入**：`mcp_rainevo_put_page(slug="finance/个股分析/{code}.{exchange}-{name}", content=合并后完整内容)`
   - ⚠️ **必须包含原有所有内容 + 新追加内容**，不可覆盖
6. **验证**：`mcp_rainevo_get_page(slug="finance/个股分析/{code}.{exchange}-{name}")` 确认可读

**个股检测边界规则**：
- 仅提取原文中**被明确讨论**的个股（有独立分析段落或具体数据点），不提取仅作为举例一笔带过的个股
- 单次入库最多编译 5 只个股（避免过度编译）；超过 5 只时，优先选择原文中讨论篇幅最深的
- 已有个股 wiki 页面内容过长（>100KB）时，仅追加到"最新动态"章节末尾，不再补充其他章节

### Step 4-stock: 个股 wiki 主编译（纯个股分析文章专用）

> **触发条件**：Step 3.5 判定本文为「纯个股分析文章」时，**只走本 Step**，跳过 Step 4/4b。
> **与 Step 4c 的区别**：Step 4c 是行业文章提及个股时的**附加**交叉编译；Step 4-stock 是纯个股文章的**主编译**路径，目标是把个股文章深度沉淀到对应个股 wiki 页面，而非创建行业板块页。

**核心原则：先读取，再追加，不创建独立文件。**  
**两种模式**：以下为 **模式A：增量追加**（适用于单一研报/cron 交叉编译入库）。如需**全量融合重编**（不是机械追加，而是将新数据融入已有结构、过时打标签、矛盾标冲突、最新靠前），见模式B。

**个股 wiki slug 格式**：
- 格式：`finance/个股分析/{code}.{exchange}-{name}`（注意：`.md` 后缀由 get_page/put_page 处理，slug 不带后缀）
- 代码必须标准化为大写格式（`688556.SH`，非 `688556.sh`）
- name 使用官方全称（高测股份、海光信息等，非简称）

**主编译流程（7 步标准化，不可跳过中间步骤）**：

1. **计算个股 slug**：从原文提取个股代码+名称，标准化为 `finance/个股分析/{code}.{EXCHANGE}-{name}`
   - 代码格式校验参照 Step 4c 的「股票代码校验规则」（SZ/SH/BJ/HK/TW/US 前缀）
   - 920xxx 前缀自动修正为 `.BJ`
   - ⚠️ **大小写**：交易所后缀必须大写（`.SH`/`.SZ`/`.BJ`），不要用 `.sh`/`.sz`

2. **🔴 读取现有个股 wiki 页面**：`mcp_rainevo_get_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}")`
   - 这是**强制步骤**——禁止不读取就写入
   - 返回 not found → 按下方「个股 wiki 新建模板」**新建**个股 wiki 页面
   - 返回有内容 → 进入第 3 步

3. **解析已有页面结构**：识别现有页面的章节骨架
   - 找到「最新动态」或「## 三、未来增长点在哪？」或最末尾的更新章节
   - 记录现有 frontmatter（`created`、`updated`、`tags` 等字段）

4. **提取本次入库的核心增量信息**：从原文提炼与该个股直接相关的：
   - 新增订单/产能/客户进展（定量数据优先）
   - 业绩/财务数据更新
   - 技术壁垒/产品定位的新论据
   - 估值/投资逻辑的新催化
   - 风险因素变化
   - 2-5 句精炼摘要 + 关键数据点

5. **拼接追加内容**：根据页面已有结构选择追加位置
   - **首选**：追加到「## 三、未来增长点」对应子章节（如已有「3b：磷化铟」则更新该节）
   - **次选**：追加到「## 五、现在值得关注吗」或「最新动态」章节末尾
   - **追加片段格式**：
     ```
     ### {date} {来源}

     {摘要内容}

     **关键数据点**：
     - 数据 1：...
     - 数据 2：...

     > 来源：[[macraw/{raw_slug}|原始文档]]
     ```
   - 若原文揭示新的增长点/风险，可在对应章节新增子节（如「### 增长点 N：xxx」）

6. **合并并整体写入**：
   - 合并内容 = 原有 frontmatter（更新 `updated` 为当天）+ 原有所有章节正文 + 新追加片段
   - `mcp_rainevo_put_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}", content=合并后完整内容)`
   - ⚠️ **必须包含原有所有内容 + 新追加片段**，禁止覆盖
   - ⚠️ frontmatter 的 `updated` 字段同步更新为当天日期（`YYYY-MM-DD`），`created` 保持不变

7. **验证**：`mcp_rainevo_get_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}")` 确认可读，且新追加片段在页面中可见

**个股 wiki 新建模板**（当页面不存在时使用）：
```yaml
---
title: "{股票名称}"
type: stock_wiki
domain: finance
category: 个股分析
stock_code: "{code}.{EXCHANGE}"
stock_name: "{股票名称}"
tags:
  - 个股分析
  - {所属概念1}
  - {所属概念2}
created: YYYY-MM-DD
updated: YYYY-MM-DD
status: published
confidence: medium
provenance:
  workflow: content-to-wiki
  compiled_at: YYYY-MM-DD
---
# {股票名称}（{code}.{EXCHANGE}）Wiki

## 一、这家公司靠什么赚钱？

{核心业务 + 业务定位}

## 二、现在赚得怎么样？

{已确认财务数据 + 业绩解读}

## 三、未来增长点在哪？

{按增长点分节，每个增长点标注确定性评级}

## 四、有什么风险？

{按严重程度分节}

## 五、现在值得关注吗？

{核心矛盾 + 支持理由 + 警惕点 + 一句话总结}

## 附录：来源锚点

- [S1] {来源} {date}：{摘要}

> 来源：[[macraw/{raw_slug}|原始文档]]
```

**Step 4-stock 与 Step 4c 的边界**：  
- 纯个股分析文章（Step 3.5 全部为"是"）→ 只走 Step 4-stock，跳过 Step 4/4b  
- 行业/产业链文章（Step 3.5 问题 1 或 2 为"否"）→ 走 Step 4 → 4b → 4c，Step 4c 负责把提及的个股交叉编译到对应 wiki  
- **混合情况**：若 Step 3.5 判定为纯个股分析但文中还提及 2-3 只其他个股，对主角个股走 Step 4-stock，对其他个股可执行 Step 4c 交叉编译  

### 模式B：全量融合重编（不是机械追加）  

> **适用场景**：  
> - 同一股票有多篇研报/调研纪要已机械追加到"最新动态"章节（堆在末尾），需要重新整合到正文各章  
> - 过时的数据点（如"预计2026E净利…"在2026年下半年已成过去时）需要打 `[!outdated]` 标签  
> - 不同来源的矛盾观点（如外资看空 vs 中资看多）需要打 `[!conflict]` 标签并集中展示  
> - 最新数据需要提到前面，旧数据往后移  

**核心区别 vs 模式A**：模式A只是**在现有结构上追加**新 raw 内容的片段。模式B是**重写整个页面**——保留所有历史内容但不机械堆积，让页面回归结构清晰、信息分级准确的状态。  

**操作流程（5 步标准化，每只股票独立执行）：**  

#### 1. 读取现有全文  

`mcp_rainevo_get_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}")` — 读取完整内容，理解现有章节骨架（章节、数据段、来源锚点）。这是**不可跳过的基础步**。  

#### 2. 判断过时与冲突（LLM 判断）  

逐条检查每处数据点的时效性：  

**过时判断标准**：  
- 有明确时间标注且已过时效 → 加 `[!outdated]`  
  - "预计20XXE净利…"若该年份当前已过半或已结束 → outdated  
  - 具体日期的时间点数据（如"2026年3月LPG价格6392元"若已是2026年7月）→ outdated  
  - 基于特定前置条件做出的业务判断，若前置条件已变化 → outdated  
- 对 `[!outdated]` 数据，**保留原文不变**（不改历史记录），只在段落开头或行尾加标签  

**冲突判断标准**：  
- 不同来源/机构的观点矛盾（如UBS看空 vs 中资看多、不同券商盈利预测差异大）→ 加 `[!conflict]`  
- 仅在"冲突与待核实"章节统一展示 → 在相关章节正文中也可标注  
- 冲突标签后加简短说明（分歧点、差异倍数）  

#### 3. 重新编排结构  

- **最新靠前**：最新研报的关键数据（EPS预测、目标价、核心看点）提到前面合适的章节位置  
- **过时向后**：`[!outdated]` 内容保留但向后移（仍在原章节内，不跨章节移动）  
- **冲突集中**：若已有"冲突与待核实"章节，保持完整性并扩展。若没有则新建  
- **研报入体**：将之前机械追加的研报摘要（通常在"最新研报动态"章节），按数据类别拆散融入对应章节：  
  - 财务预测数据 → 融合到"现在赚得怎么样"的预测汇总表  
  - 增长点相关数据 → 融合到"未来增长点"对应子节  
  - 风险因素 → 融合到"风险"章节  
  - 研报核心观点 → 按时间倒序排列在"研报要点摘要"区块（位置在财务数据之后）  
- ❌ **禁止**在末尾堆一个"最新研报动态"章节，然后列几条研报摘要——这是机械追加  
- ✅ 保留所有历史信息和原始措辞，只是重新排列和加标签  

**页面结构建议（成熟个股 wiki 的理想骨架）：**  

```
## 一、这家公司靠什么赚钱？  
## 二、现在赚得怎么样？（已确认财务数据 + 盈利预测汇总 + 研报要点摘要）  
## 三、未来增长点在哪？确定性如何？  
## 四、有什么风险？严重程度？  
## 五、现在值得关注吗？为什么？  
## 附录：关键验证点 / 冲突与待核实 / 板块归类  
```

#### 4. 融合写回  

- 合并内容 = 更新后的 frontmatter（`updated` 当天）+ 重排后的全部章节正文  
- `mcp_rainevo_put_page(slug="finance/个股分析/{code}.{EXCHANGE}-{name}", content=合并后完整内容)`  
- ⚠️ **必须包含原有所有信息**—旧内容不能删除，只能加标签或重新排列  
- ⚠️ **不能是写新版本覆盖**—而是将新旧内容融为一体后整体写回  

#### 5. 验证  

- ✅ 确认页面可读（`get_page` 正常返回）  
- ✅ 确认所有旧内容未被删除（只加了标签或重新排列了顺序）— 抽样检查关键数据点  
- ✅ 确认新研报摘要可见且已融入正文（不在末尾独立章节）  
- ✅ 确认 `[!outdated]` 标签标注恰当，不过度标注非过期数据  
- ✅ 确认 `[!conflict]` 标签标注恰当，分歧说明清晰  
- ✅ 确认 frontmatter `updated` 已更新为当天  

#### 模式B Pitfalls  

1. **不是谁都可以先覆盖再写**（⚠️ P0）：`put_page` 是覆盖操作。模式B的"重新写回"是**先将新旧内容完整融合后再整体写入**。不允许先写入新内容再补旧内容——那会导致旧内容丢失。融合在内存中完成，一次性写入。  
2. **不要过度标注 outdated**：不是所有 3 个月前的数据都自动 outdated。判断依据：数据是否已被新数据替代？时间点是否已明确过去？若时间点尚在有效期内（如"预计2026年增长…" 在2026年尚未结束）、或数据仍为当前最新参照，不过期。  
3. **标签是标记，不是删除**：`[!outdated]` 和 `[!conflict]` 是加在原文旁边的叫out，不是替代原文。读者需要在文本中看到原始数据和标签。  
4. **来源锚点保留**：每段数据后的 `[S1]` 来源引用必须保留，移动数据段时来源引用一起移动。  
5. **一次写一页，不批量写入后验证**：每完成一页的融合写回后立即验证，确认无误再处理下一只股票。不要一次性写完 4 只再一起验证。  
6. **非个股分析下子目录不用动**：个股分析在 `finance/个股分析/` 根目录下。子目录如 `北交所/` 下的文件不受此工作流影响。

### Step 5: 验证
用 `mcp_rainevo_get_page` 确认 raw 和 compiled 页面均可读取。如执行了 Step 4b/4c，还需验证对应概念/个股 wiki 页面。**如执行了 Step 4-stock（纯个股分析主编译），必须验证对应个股 wiki 页面的新追加片段可见，且原有内容未被覆盖**。

### Step 6: 🔄 每日信息汇总补编译（从 macraw 重编恢复）

**何时执行**：当 `finance/每日信息汇总/{date}` 页面已被 `put_page`/`content-to-wiki`/`capture-cli` 覆盖破坏（仅剩 1-2 块而非完整 10+ 块），需要从 macraw 原始素材中重编恢复。

#### Step 6a — 发现所有 raw 文件（不走 brain search）

brain search 不可靠，必须走文件系统：

```bash
# 找到当天所有 finance 分类的 raw 文件
find ~/.hermes/skills/rainevo/memory/macraw/finance -type f -name "*20260705*" -o -name "*2026-07-05*" 2>/dev/null | sort
```

关键：文件名模式可能有两种（`YYYYMMDD` 或 `YYYY-MM-DD`），需要用 `-o` 同时匹配。不要只搜一种。

#### Step 6b — 按主题分类读取

Raw 文件天然按目录分类：

| macraw 目录 | 编译到每日信息汇总的章节 |
|-------------|--------------------------|
| `finance/daily-digest/` | 市场盘面 + 主要新闻事件 |
| `finance/ai-computing/` | 技术/算力分析（InP、CPO、HBM 等） |
| `finance/raw/daily-digest/` | 知识星球/韭研公社/新浪财经的当日快讯 |
| `finance/raw/个股分析/` | 个股推荐汇总章节 |
| `finance/raw/AI算力/` | MLCC 纪要、算力组网等深度材料 |
| `finance/raw/散户情绪/` | 散户情绪/群聊内容（可选，酌情不纳入） |

先批量读各分类下的代表性文件（不要一次读 45 个全文——按目录各挑 1-2 个先了解覆盖范围，再决定哪些值得完整读取）。

#### Step 6c — 确定章节结构

典型每日信息汇总的 10-12 个主题章节：

1. **A股与全球市场盘面**（来自 TMT 日报/大盘综述）
2. **存储行业**（DRAM/NAND/HBM 涨价周期）
3. **MLCC**（现货行情 + 专家纪要）
4. **光通信与互连**（InP/VCSEL/CPO/NPO/韬定律）
5. **CPU/国产算力**（Intel 涨价、国产替代）
6. **人形机器人与物理AI**
7. **功率半导体与AI电源/液冷**
8. **宏观看点与策略**（JPM/花旗/汇丰等）
9. **电子布与CCL**（上游涨价）
10. **半导体材料**（氢氟酸等）
11. **数据中心/灾备电源**
12. **个股推荐汇总**

**章节覆盖原则**：当天素材覆盖多少主题就输出多少章节，不强制 10 个（2026-06-15 主公纠正）。但不应对原始素材进行"selective omission"——重要的涨价/供需/政策信号不应因为难编译而跳过。

#### Step 6d — 读取关键 raw 文件并编译每个章节

- 每个章节专注一个主题，从相关 raw 文件中提取核心论点、关键数据、因果关系链
- 每个章节末尾标注 `[[macraw/{slug}|原始文档]]` wikilink
- 不复制 raw 全文——只保留精炼摘要和定量数据

#### Step 6e — 生成编译记录表

页面底部附当日编译记录表，格式：

```
## 当日编译记录
| 时间戳 | 分类 | 文件名 | raw链接 |
|--------|------|--------|---------|
| 00:02 | 存储 | 20260705_xxxxxx | [[macraw/...]] |
| 08:44 | 日报 | danmu-tmt-daily | [[macraw/...]] |
```

这样可以追溯每条内容来自哪个 raw 文件，方便后续校验。

#### Step 6f — 写入并验证

- 用 `mcp_rainevo_put_page(slug="finance/每日信息汇总/{date}", content=...)` 整体写入
- frontmatter 的 `provenance.workflow` 使用 `"content-to-wiki-补编译"` 区别于常规 content-to-wiki
- 验证：`get_page` 确认 compiled_truth 包含所有预期章节数（应为 10-12 个 ## 一级标题）
- 验证页面体积：非节假日通常 20-50KB；超过 100KB 应主动通知主公（可能需要拆分为早晚版）

#### ⚠️ Pitfall — brain search 返回 0 条不等于 macraw 无数据

2026-07-05 实测：`mcp_rainevo_search("2026-07-05")` 仅返回 1 条 compiled 命中 + 若干不相关结果，但 `find` 文件系统找到 45+ 个 raw 文件。不要因 brain search 空结果就报告"当天无 raw 入库"——直接走 `find` 文件系统。详见 Pitfall #6。

## 参考

> 🔗 **wiki 约定中心**：目录结构、命名规则、frontmatter 模板、分类映射的统一权威源见 `rainevo/wiki-content-management/references/wiki-conventions-index.md`。具体规则以约定中心为准。

- **目录结构速查**：详见 `references/macraw-macwiki-directories.md`
- **已有 compiled 示例**：`finance/每日信息汇总/2026-06-29` 展示每日信息汇总的完整格式
- **Wiki 健康巡查（compiled）**：详见 `references/wiki-health-audit.md` — compiled 内容的 6 点检查清单，用于定期的 macwiki 健康审计
- **Macraw 深度巡查（raw）**：详见 `references/macraw-audit-checklist.md` — raw 内容库的 7 维度审计流程，涵盖中文命名、数据污染、重复检测、frontmatter、空文件、孤立文件、session 堆积，产出 P0/P1/P2 结构化 plan
- **Macraw 文件名约定速查**：详见 `references/macraw-filename-conventions.md` — 迁移前快照，记录 6 种文件名模式（含分布统计）、目录映射表、股票名称字母化规则、wikilink 影响评估，以及来源前缀缩写表。用于理解现有 37K 文件的数据架构和辅助迁移方案设计。**注意**：本 skill 的新入库 slug 规范一律使用英文，本文件只描述历史数据的已有状态。**手动迁移方案见 `devops/file-structure-migration` skill。**
- **多段补丁策略**：详见 `references/patch-strategy-skill-editing.md` — 向 CJK 含中文的 SKILL.md 文件应用多个补丁时，推荐 `patch mode='replace'` 从底部向上逐段应用（V4A 多文件格式可能静默失效）。适用编辑任何 `~/.hermes/skills/*/SKILL.md`。2026-07-05 实测经验。
- **AI 内容源审计（2026-07-10）**：详见 `references/ai-content-source-audit-2026-07-10.md` — AI 知识库当前爬虫覆盖现状、8 个推荐新增源（arXiv/HF/机器之心/HN 等）按优先级评估、采集量预估、实施建议。新增源评估时参照此 baseline，无需重做全量调查。
- **🔴 put_page 路径嵌套陷阱（跨 skill 共享参考）**：`references/put-page-nesting-trap-shared.md` — `put_page(slug="macraw/...")` 会把文件错误写到 `macwiki/macraw/...`。反复复发的系统性 bug（2026-07-03、2026-07-07）。所有写 macraw 的 skill 必须遵守：**raw 内容用 `write_file` 直接写物理路径，不用 `put_page`**。

## 注意事项 / Pitfalls

1. **中文 slug 导致 MCP 写入失败（P0）**：Rainevo MCP `put_page` 的自动 tag reconciliation 阶段对含中文汉字的 slug 会报 `addTag failed: page not found`，导致整个写入失败。
   - **根因**：gbrain `validateSlug()` 的 `toLowerCase()` + `addTag` 的 `SELECT slug = $1` 精确匹配可能在 CJK 环境下失败
   - **修复（skill 端）**：一律使用英文/拼音 slug，参照上方的 slug 前缀规范
   - **修复（upstream）**：待 gbrain PR 修复 `validateSlug` 跳过 CJK 字符的 toLowerCase
   - **MCP 熔断兜底**：如已因连续失败导致 MCP 服务被标记为 unreachable，等待 ~60s auto-retry 冷却后，改用 `gbrain capture --file` CLI 配合英文 slug 直接写入

2. **MCP 连续失败熔断**：如果 `mcp_rainevo_put_page` 连续失败 3 次，Hermes 会将该 MCP server 标记为 unreachable（约 60s auto-retry）。
   - **绕过方法**：切换到 `gbrain capture --file` CLI 直接写入（详见 Step 3 fallback 方法）
   - **预防**：不要在短时间内连续重试同一个 MCP 操作。每次失败后等 5s 再做下次尝试

3. **compiled 不要复制全文**：raw 已经存了完整内容，compiled 只保留精炼摘要和关键数据点。如果 compiled 内容与 raw 几乎一致，就失去了编译的意义，还会浪费 token。

4. **不要重复入库**：[Step 2 已实现自动检测] 如果跳过或未触发，手动检查同日期/同来源/同标题是否已存在 raw 或 compiled 页。

5. **高峰期注意**：工作日上午 09:00-12:00、下午 14:00-18:00 非实时 LLM 调用避开，只保留主公交互

6. **🔴 Brain search/query 不可靠 — 以文件系统 `find` 为 macraw raw 盘点的一级手段**：`mcp_rainevo_search`/`mcp_rainevo_list_pages(type=raw, updated_after=date)` 经常返回空或远少于实际 raw 文件数。根因：gbrain 索引并非实时全量（仅跟踪 macwiki compiled 层面，macraw 大量文件不在搜索索引中）。2026-07-05 实测：brain search 返回 0 条 macraw 命中，但 `find /Users/loyuruan/.hermes/skills/rainevo/memory/macraw/finance -type f -name "*.md" -mtime -1` 返回 45+ 条。**正确做法**：
   - 盘点 macraw raw 时，优先用 `search_files(target='files', path=macraw_root)` 或 `find` 终端命令
   - brain search 作为**辅助**（找已 compiled 的页面），不用于 raw 发现
   - `mcp_rainevo_list_pages(type=raw)` 仅能查到已通过 gbrain `put_page` 入库的 raw（即已被 brain 索引的），**查不到纯文件系统写入的 raw**
   - **验证写法**：`find ~/.hermes/skills/rainevo/memory/macraw/finance -type f -mtime -1 -name "*.md" 2>/dev/null | sort` — 这是盘点当天新增 raw 的标准命令

7. **compiled 页格式一致性**：参照上方 compiled 模板，保持 frontmatter（domain、category、provenance）统一格式

8. **delegate_task 路径陷阱**：用 `delegate_task` 派工编译时，子代理可能写入 `~/macwiki/` 而非正确的 `~/.hermes/skills/rainevo/memory/macwiki/`。**预防**：在 context 中显式写全绝对路径

9. **⚠️ gbrain `put_page` 路径嵌套（P0）**：gbrain 的 defaut source 指向 `macwiki/` 目录。使用 `put_page(slug="macraw/...")` 时，DB 记录正确但文件系统落盘在 `macwiki/macraw/...`（嵌套）。使独立 `macraw/` 目录下的文件无法通过 Obsidian 或文件系统访问。**修复**：
   - 对 raw 内容：改用文件系统直接写入 `~/.hermes/skills/rainevo/memory/macraw/{分类目录}/{标识}-{date}.md`（**禁止写入含 `raw/` 子目录的路径**）
   - 对 compiled 内容：slug 不要加 `macwiki/` 前缀（直接用 `reading/xxx` 而非 `macwiki/reading/xxx`），因为 gbrain source 已是 macwiki
   - **验证**：`ls ~/.hermes/skills/rainevo/memory/macwiki/macraw/ 2>/dev/null && echo '⚠️ 有非法目录' || echo '✅ 无嵌套'`

10. **⚠️ 路由分类的歧义关键词必须带来源优先级消歧（2026-07-05 教训）**：在路由决策表新增分类时，如果触发关键词在**多种来源类型**中都会出现（如「龙虎榜」在群聊情绪贴和券商数据统计中都常见），**不能仅靠关键词匹配判定分类**。必须增加来源优先级消歧层（source-priority disambiguation）。
   - **根因**：散户情绪路由的触发关键词「龙虎榜」「盘后复盘」在专业分析文章中也高频出现，纯关键词匹配把券商研报/技术分析误判为散户情绪
   - **通用模式**（未来新增路由分类时必走）：
     1. **列出触发关键词**：明确哪些关键词进入候选
     2. **列出歧义词**：哪些关键词在不同来源类型中含义不同（群聊=情绪 vs 券商=数据）
     3. **来源优先级表**：群聊/社交平台→对应弱分类，券商/官方/财经媒体→对应强分类
     4. **内容特征兜底**：当来源不确定时，检查内容特征（技术指标/财务数据/机构席位=强分类，纯情绪表达=弱分类）
   - **先例**：散户情绪分类规则（上方）完整示范了这个模式。新增路由类别时参照该结构
   - **反例**（不要这样写）：路由表里只写「标题含『龙虎榜』→散户情绪」，不区分来源

11. **⚠️ wiki_manager 编译时文件路由到错误目录的根因排查（2026-07-05 更新）**
    - **根因**：`wiki_classification.yaml` 的 `finance.source_category_map.知识星球: "每日信息汇总"` 硬映射导致所有知识星球来源文件被路由到「每日信息汇总」，而非 frontmatter category 或 LLM 分类指定的正确目录。159/172（92.4%）违规文件因此产生。
    - **修复**（commit `c972d66a`）：移除 `知识星球→每日信息汇总` 映射，让文件走 frontmatter category → LLM 分类路由链。同时新增 `每日信息汇总: "每日信息汇总"` 显式映射，防止 raw 目录下的文件被 LLM 路由误判。
    - **清理步骤**：修复后需手动删除编译目录中被错误路由的文件，因为旧版编译流水线在合并逻辑前写入了大量独立 .md 文件。当前案例：172→14 文件。
    - **排查方法**：检查 `wiki_classification.yaml` 的 `source_category_map` 是否有过于宽泛的来源→分类映射；检查编译后的目录是否有大量不属于该分类的文件
    - **预防**：新增 source_category_map 条目时确保来源到分类的映射粒度合理，不覆盖多种内容类型

12. **⚠️ Step 4a 交叉编译的正向标准必须有排除侧（2026-07-05 教训）**：「涉及头部科技公司战略」「重要政策变化」等正向标准过于宽泛，会命中纯资讯快讯/个股分析等不应进入每日信息汇总的内容。新增交叉编译路由规则时，必须同时定义排除条件（什么类型内容即使命中正向标准也不应进入）。

13. **⚠️ `wiki_classification.yaml` 的 `source_category_map` 语义：来源→分类的硬路由，不是前端分类提示（2026-07-05 教训）**
    - **问题**：`finance.source_category_map.知识星球: "每日信息汇总"` 导致所有来自知识星球的内容（个股分析、研报、散户情绪等）全部路由到「每日信息汇总」分类，绕过了 frontmatter category 和 LLM 分类逻辑
    - **根因**：`source_category_map` 是编译管线的**硬映射层**，位于 frontmatter category 之前，优先级高于 LLM 分类。如果配得太宽泛（如整个来源类型→一个分类），会覆盖所有内容各自的真实分类
    - **修法**：
      a. 移除或缩小过宽的 source→category 映射，让内容走 frontmatter category → LLM 分类路由链
      b. 如果某个分类的 raw 目录下文件需要被正确编译，添加显式的路径→分类映射（如 `每日信息汇总: "每日信息汇总"`）
    - **诊断**：如果发现某个 compiled 目录下出现大量不属于该分类的文件，检查 `wiki_classification.yaml` 的 `source_category_map` 是否有过于宽泛的映射
    - **验证**：重新编译后检查目标 compiled 目录的文件数量是否回归正常（如 172→14）
    - **相关文件**：`~/.hermes/config/wiki_classification.yaml` — 由 `ClassificationRules` 类热重载，修改即时生效

14. **⚠️ 覆盖 vs 追加（2026-07-05 教训）**：`put_page` 是覆盖操作。写入已存在的 compiled 页面时，**必须**先 `get_page` 读取原内容，合并后整体写入（追加模式）。直接 `put_page` 新内容到已有页面会导致**旧内容全部丢失**。2026-07-05 盘点发现 62/567（11%）compiled 页面被覆盖而非追加。Step 4b/4c/4-stock 的标准化追加流程是强制流程，不可跳过任何中间步骤。

15. **⚠️ compiled frontmatter domain 必须使用白名单值，禁止 LLM 自由生成英文 domain（2026-07-06 教训）**：
    - **问题**：LLM 编译时把磷化铟衬底（AI计算/光模块，属于 finance 域）的 domain 判成了 `optics`（英文语义直译），导致 macwiki 冒出 `optics/` 英文子目录
    - **根因**：compiled frontmatter 模板的 `domain` 字段虽然文档标注了可选值 `finance | ai | reading`，但 LLM 编译时未受约束，按内容语义自由生成了白名单以外的英文 domain，wiki_manager 按 domain 值建目录
    - **修法**：
      a. 编译时在 prompt 中**硬约束** domain 白名单：`domain 只能是 finance | ai | reading 之一，禁止自造新值`
      b. 编译后验证：检查 compiled 页的 `domain` 字段是否在白名单内，不在则拒绝写入并报错
      c. 已生成的非法目录（如 `macwiki/optics/`）直接删除——macwiki 是编译产物，出问题直接重新编译
    - **排查命令**：`find ~/.hermes/skills/rainevo/memory/macwiki -maxdepth 1 -type d ! -name '.*' | sort` — 列出所有顶层目录，检查是否有非预期英文目录（合法目录应为 `ai`、`finance`、`reading` 等中文或白名单值）

16. **⚠️ Step 4b 概念 slug 的 category 必须在白名单内（2026-07-06 新增）**：
    - **问题**：LLM 检测到概念后可能自造不在 `wiki_classification.yaml` 的 category 值（如 `量子计算`、`脑机接口`），导致编译管线 `_assert_category_allowed` 拒绝或写入到非预期目录
    - **修法**：Step 4b 检测到概念后，必须将 category 映射到已知的 `finance.categories` 白名单值。找不到精确匹配时使用最接近的父类（如 `量子计算` → `AI算力`、`脑机接口` → `AI算力`），并在摘要中标注「归类于 {mapped_category}」
    - **验证**：写入前确认 category 在白名单内

17. **⚠️ Step 4c 个股代码格式必须标准化（2026-07-06 新增）**：
    - **问题**：原文中个股代码格式不统一（`300059`、`SZ300059`、`300059.SZ`、`sz300059` 混用），LLM 提取后若不标准化，`get_page`/`put_page` 查找 slug 会失败
    - **修法**：提取后统一为大写 `{code}.{EXCHANGE}` 格式（如 `300059.SZ`、`688981.SH`），再拼接 slug。920xxx 前缀自动修正为 `.BJ`
    - **验证**：slug 中个股代码格式为 `[0-9]{6}.(SZ|SH|BJ|HK|TW|US|[A-Z]+)`

18. **⚠️ Step 4b/4c 不等于全量概念/个股编译（2026-07-06 新增）**：
    - **边界**：Step 4b/4c 是**单篇入库的增量交叉编译**，只处理当前入库的 raw 内容中检测到的概念/个股关联。它不负责全量概念列表维护（如概念成分股更新、概念简介补充等），这些仍由编译管线 cron 处理
    - **不要**：在 Step 4b 中新建大量概念页面（仅当当前内容与该概念直接相关时才新建）；在 Step 4c 中填充个股 wiki 的所有章节（只追加"最新动态"片段）
    - **记住**：Step 4b/4c 是实时加速通道，cron 才是完整编译

19. **⚠️ Step 4c 个股 wiki 追加到已有页面时，frontmatter updated 字段必须同步更新（2026-07-06 新增）**：
    - **问题**：追加个股信息后，`put_page` 写入的 content 中 frontmatter 的 `updated` 仍是旧日期，导致时间排序不准
    - **修法**：合并时更新 frontmatter 的 `updated` 为当天日期（`YYYY-MM-DD`），`created` 保持不变

20. **⚠️ compiled category 必须使用中文 canonical 名称，禁止英文别名或自造值（2026-07-06 新增）**：
    - **问题**：LLM 编译时使用了 macraw 目录的英文别名 `ai-computing` 作为 compiled page 的 category，导致 macwiki 冒出 `finance/ai-computing/` 英文子目录，而非正确的 `finance/AI算力/`。
    - **根因**：compiled frontmatter 的 `category` 字段虽然标注了白名单限制，但 LLM 编译时直接复制了 macraw 子目录的英文名（`ai-computing`），未映射回 canonical 中文名（`AI算力`）。
    - **修法**：
      a. 编译时按「macraw 子目录 → compiled category 映射表」映射 category 值
      b. 映射后验证 category 在 domain 白名单内
      c. 已生成的非法目录（如 `macwiki/finance/ai-computing/`）直接删除，重新编译到正确位置（macwiki 是编译产物）
    - **排查命令**：`ls ~/.hermes/skills/rainevo/memory/macwiki/finance/` — 检查是否有英文名子目录（如 `ai-computing`、`daily-digest` 等），正常应为中文 canonical 目录名

21. **⚠️ 纯个股分析文章被误编到行业板块目录（2026-07-06 新增，P0）**：
    - **问题**：雪球个股分析文章（如「高测股份磷化铟分析」）的 raw 文件物理位于 `macraw/finance/ai-computing/`（因内容涉及算力/光模块），LLM 编译时按 macraw 子目录映射把它编译到 `finance/AI算力/` 行业板块页，而非追加到对应的个股 wiki `finance/个股分析/688556.SH-高测股份`。
    - **根因**：
      a. 路由决策表只有一行警告"个股分析类文章不走本 skill"，但没有强制的检测+路由步骤
      b. Step 4c 个股交叉编译定位为"行业文章提及个股时的附加步骤"，在 Step 4 行业页编译之后才执行——对纯个股分析文章来说，Step 4 已经把内容编译到行业页了，Step 4c 只是补充
      c. macraw 子目录→category 映射表（`ai-computing → AI算力`）让 LLM 直接按物理路径分类，忽略了内容主体是个股
    - **修法（v1.10.0）**：
      a. 新增 **Step 3.5 个股分析强制路由检测门**：raw 保存后、compiled 编译前，LLM 必须回答 3 个问题判定是否为纯个股分析文章
      b. 新增 **Step 4-stock 个股 wiki 主编译路径**：判定为纯个股分析后，只走 Step 4-stock（先 get_page 读取个股 wiki，再追加），跳过 Step 4/4b
      c. Step 4 开头加前置检查：如 Step 3.5 判定为纯个股分析，跳过本 Step
    - **验证**：编译后检查个股 wiki 页面是否包含新追加片段；检查行业板块页是否被错误写入个股内容
    - **排查命令**：
      ```bash
      # 检查个股分析 raw 是否被误编到行业板块页
      grep -rl "高测股份" ~/.hermes/skills/rainevo/memory/macwiki/finance/AI算力/ 2>/dev/null
      # 检查个股 wiki 是否有对应更新
      grep -l "磷化铟\|InP" ~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析/688556.SH-高测股份.md 2>/dev/null
      ```

22. **⚠️ P0 — content-to-wiki 不得 put_page 到每日信息汇总 compiled 页面（2026-07-06 新增）**：
    - **现象**：put_page 覆盖了 cron `rainevo.py compile daily` 生成的每日信息汇总版本，frontmatter/provenance 被替换，编译记录丢失
    - **根因**：多个写入者（content-to-wiki + cron compile pipeline）共享同一 compiled 页面 slug，put_page 是覆盖写入
    - **修复**：回退 gbrain 版本到 cron 的版本（`get_versions` 找到 cron 版本号 → `revert_version`），或让 cron 重新编译
    - **预防**：
      - content-to-wiki 的 Step 4a 已替换为禁止规则
      - `finance/每日信息汇总/{date}` 的所有修改只能由 cron 完成
      - 如需在每日信息汇总中体现 content-to-wiki 的入库内容，应在 cron 的 compile pipeline 侧处理
