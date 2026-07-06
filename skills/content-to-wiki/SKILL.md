---
name: content-to-wiki
version: 1.6.0
description: 外部内容（微信文章、网页文章、市场日报等）→ macraw（raw层）→ macwiki（compiled层）通用入库流程。覆盖分类路由、slug 规范（英文/pinyin）、内容编译、重复检测和验证。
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
---

# Content to Wiki — 外部内容入库通用流程

## 定位

当用户分享外部内容时，自动遵循 **raw → compiled** 双步入库：
- **raw** → 保存完整原文到 `macraw/`（macraw 本身即 raw 层，**不嵌套 `raw/` 子目录**）
- **compiled** → 精炼摘要到对应的 wiki 板块

> ⚠️ **macraw 目录规则（2026-07-05 确立）**：macraw 本身就是 raw 层。新增内容直接写入 `macraw/{分类}/` 对应子目录（如 `macraw/finance/daily-digest/`、`macraw/finance/ai-computing/`），**禁止写入 `macraw/finance/raw/` 或任何含 `raw/` 子目录的路径**。旧存文件（`macraw/finance/raw/` 下 ~2115 文件）保留不动，新旧划断。

**与同类 skill 的分工：**
- `daily-reading-note`：豆瓣读书笔记专用（Perplexity 搜索 → macraw/reading → macwiki/reading）
- `news-data-ingest`：A股财经/股票内容入库到 `news_data` 表（雪球/研报等 → DB）
- `content-to-wiki`：**通用外部内容**（市场日报、TMT日报、公众号文章、网页文章、方法论等 → brain）

## 路由决策表

| 内容类型 | 路由 |
|---------|------|
| **市场日报 / TMT日报** | 走本 skill → `macraw/finance/daily-digest/{标识}-{date}` raw → `finance/每日信息汇总/{date}` compiled |

> ⚠️ 个股分析类文章（雪球个人分析、个股深度研报）**不走本 skill**，应直接编译到对应个股 wiki 页（`finance/个股分析/{stock}-{name}`），不新建行业页，不交叉编译到每日信息汇总。 |
| **AI/技术/方法论文章** | 走本 skill → `macraw/ai/{slug}` raw → `ai/AI技术与模型/` 或对应板块 compiled |
| **A股个股研报/调研纪要** | `news-data-ingest`（入库 `news_data`）+ 玄武更新对应个股 wiki（若需深度沉淀） |
| **知识星球附件** | `zsxq-attachment-ingestion`（自动 pipeline） |
| **读书笔记** | `daily-reading-note`（豆瓣+Perplexity） |
| **群聊汇总/散户情绪** | 派玄武编译到 `macwiki/finance/compiled/散户情绪/`。**触发关键词**：标题或正文含「群聊围观记录」「群聊精华」「散户情绪」「情绪观察」「看多看空」「分歧」「灵魂标的」。**排除条件**：来源为券商研报/官方公众号/财经媒体 → 不走散户情绪，走对应专业分类。详见下方「散户情绪分类规则」|
| **行业/产业分析文章**（算力/半导体/新能源等产业链深度） | 走本 skill → `macraw/finance/{板块目录}/{前缀}-{标识}-{date}` raw → **双路由 compiled**：① 所属行业板块页 + ② `finance/每日信息汇总/{date}` 追加章节 |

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

### Step 3: 保存 raw 到 macraw

**macraw 路径规则（2026-07-05 确立）：**
- macraw 本身即 raw 层，**禁止写入含 `raw/` 子目录的路径**
- 新增文件直接按分类写入对应子目录，如：
  - `macraw/finance/daily-digest/{标识}-{date}`（日报类）
  - `macraw/finance/ai-computing/{标识}-{date}`（算力/技术类）
  - `macraw/finance/market-hotspots/{标识}-{date}`（市场热点）
  - `macraw/ai/{slug}`（非金融的 AI/技术文章）
  - `macraw/reading/{slug}`（读书笔记）
- **旧存 `macraw/finance/raw/` 下文件保留不动，新旧划断**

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

**优先方法 — MCP put_page：**
```
mcp_rainevo_put_page(slug="macraw/{标识}-{date}", content="...")
```
> ⚠️ **gbrain 路径陷阱**：gbrain source 指向 `macwiki/`，slug `macraw/...` 会写入 `macwiki/macraw/...`（嵌套）。put_page 的 DB 记录正确但文件偏离。验证：`ls ~/.hermes/skills/rainevo/memory/macwiki/macraw/{标识}-{date}.md 2>/dev/null && echo '⚠️ 路径嵌套' || echo '✅ 不在 macwiki 内'`
>
> 如需确保 raw 落在独立 `macraw/` 目录，改用文件系统直接写入（见注意事项 #9）。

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
cd ~/.hermes/skills/rainevo/gbrain
cat > /tmp/content_raw.md << 'EOF'
---
type: raw
date: YYYY-MM-DD
source: 来源名称
original_url: URL
---
# 标题
正文...
EOF
bun run src/cli.ts capture --file /tmp/content_raw.md --slug macraw/{标识}-{date}
```

### Step 4: 编译到 wiki

**⚠️ 编译执行顺序约束（不可违反）：**
1. raw 写入（Step 3）必须在 compiled 写入（Step 4）之前完成
2. compiled 写入到行业板块页必须在每日信息汇总追加（Step 4a）之前完成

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
- `category` 可选值：参见 `wiki_classification.yaml` 中对应 domain 的 categories 列表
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

#### Step 4a: 交叉编译到每日信息汇总（行业/产业分析文章必须执行）

当文章属于 **行业/产业分析** 类（算力、半导体、新能源、IDC、消费、医药等产业链深度），或涵盖 **重大市场信号**（涨价、政策、巨头战略转变等）时，除了编译到行业板块页外，**还必须在** `finance/每日信息汇总/{date}` 追加一节。

> ⚠️ **个股分析类文章绝对不交叉编译到每日信息汇总**。雪球个人分析、个股研报等只走个股 wiki，不建独立行业页。

**追加操作的 5 步标准化流程（必须逐行遵守，不可跳过中间步骤）：**

1. **读取现有页面**：调用 `mcp_rainevo_get_page(slug="finance/每日信息汇总/{date}")`
   - 确保读到的 field 是 `compiled_truth`，而不是 frontmatter 或 metadata
2. **判断是否存在**：
   - 返回 `not found` 或 404 → 按下方追加场景 body 模板**新建**整页（编号从 §1 开始）
   - 返回有内容 → 进入第 3 步
3. **读取已有编号**：从现有 `compiled_truth` 中找到最后一个章节的编号：
   - 中文数字格式：提取中文数字（一、二、三、…）→ 转为整数 N
   - 阿拉伯数字格式：提取数字 → N
   - 新章节编号 = N+1（用原文格式：中文数字就用中文数字，阿拉伯就用阿拉伯）
4. **拼接新内容**：将新的分析精炼为一个新章节，追加到现有 `compiled_truth` 末尾（参见下方追加场景 body 模板）
5. **写入合并后的完整内容**：调用 `mcp_rainevo_put_page(slug="finance/每日信息汇总/{date}", content=合并后的完整 frontmatter + 所有章节正文)`
   ⚠️ **关键：content 参数必须包含原有所有章节 + 新章节，不允许缺失任何原有内容**

**追加场景 body 模板（当页面已存在、需要追加新章节时使用）：**
```
## {N}. {章节标题}

[Source: {source_name}, {date}]

**核心论点**: 2-3 句概括

**关键信号/数据点**:
- 数据/事件 1：...
- 数据/事件 2：...
- 数据/事件 3：...

**产业链映射**: 该信息涉及的板块映射和可投资标的

[[macraw/{slug}|原始文档]]
```
> ⚠️ 追加模板只新增一个 H2 章节及其子节，**不能改动**原有章节的内容。追加完成后必须校验总章节数比之前多 1。

**交叉编译评分卡（总分 ≥ 2 才触发交叉编译，仅 0-1 条则不编译到每日信息汇总）：**

| # | 判断标准 | 分值 |
|---|---------|------|
| 1 | 文章涉及头部科技公司（Meta、字节、微软、英伟达等）的**战略转变**（非股价/市值变动） | +1 |
| 2 | 文章包含**可量化的价格/供需拐点数据**（如「IDC涨价5-10%」「DRAM合约价+32% QoQ」） | +2 |
| 3 | 文章有明确的**产业链映射**（如「利好光模块/液冷/IDC」等投资标的映射） | +1 |
| 4 | 文章内容影响多个财经分类（如既是算力又是宏观又是消费电子） | +1 |
| 5 | 主公明确要求「也要放进每日信息汇总」 | +3 |

**排除条件（命中任一 → 即使评分 ≥2 也不交叉编译）：**
- 纯资讯快讯（100 字以内、无分析维度的股价/市值变动）
- 个股分析/深度研报（已有对应个股 wiki 或行业 wiki）
- 散户情绪/群聊讨论
- 短文/新闻快讯（<200 字且无深度分析）
### Step 5: 验证
用 `mcp_rainevo_get_page` 确认 raw 和 compiled 页面均可读取。如执行了 Step 4a 交叉编译，还需验证每日信息汇总页。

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

- **目录结构速查**：详见 `references/macraw-macwiki-directories.md`
- **已有 compiled 示例**：`finance/每日信息汇总/2026-06-29` 展示每日信息汇总的完整格式
- **Wiki 健康巡查（compiled）**：详见 `references/wiki-health-audit.md` — compiled 内容的 6 点检查清单，用于定期的 macwiki 健康审计
- **Macraw 深度巡查（raw）**：详见 `references/macraw-audit-checklist.md` — raw 内容库的 7 维度审计流程，涵盖中文命名、数据污染、重复检测、frontmatter、空文件、孤立文件、session 堆积，产出 P0/P1/P2 结构化 plan
- **Macraw 文件名约定速查**：详见 `references/macraw-filename-conventions.md` — 迁移前快照，记录 6 种文件名模式（含分布统计）、目录映射表、股票名称字母化规则、wikilink 影响评估，以及来源前缀缩写表。用于理解现有 37K 文件的数据架构和辅助迁移方案设计。**注意**：本 skill 的新入库 slug 规范一律使用英文，本文件只描述历史数据的已有状态。**手动迁移方案见 `devops/file-structure-migration` skill。**
- **多段补丁策略**：详见 `references/patch-strategy-skill-editing.md` — 向 CJK 含中文的 SKILL.md 文件应用多个补丁时，推荐 `patch mode='replace'` 从底部向上逐段应用（V4A 多文件格式可能静默失效）。适用编辑任何 `~/.hermes/skills/*/SKILL.md`。2026-07-05 实测经验。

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

14. **⚠️ 覆盖 vs 追加（2026-07-05 教训）**：`put_page` 是覆盖操作。写入已存在的 compiled 页面时，**必须**先 `get_page` 读取原内容，合并后整体写入（追加模式）。直接 `put_page` 新内容到已有页面会导致**旧内容全部丢失**。2026-07-05 盘点发现 62/567（11%）compiled 页面被覆盖而非追加。Step 4a 的 5 步标准化流程是强制流程，不可跳过任何中间步骤。

15. **⚠️ compiled frontmatter domain 必须使用白名单值，禁止 LLM 自由生成英文 domain（2026-07-06 教训）**：
    - **问题**：LLM 编译时把磷化铟衬底（AI计算/光模块，属于 finance 域）的 domain 判成了 `optics`（英文语义直译），导致 macwiki 冒出 `optics/` 英文子目录
    - **根因**：compiled frontmatter 模板的 `domain` 字段虽然文档标注了可选值 `finance | ai | reading`，但 LLM 编译时未受约束，按内容语义自由生成了白名单以外的英文 domain，wiki_manager 按 domain 值建目录
    - **修法**：
      a. 编译时在 prompt 中**硬约束** domain 白名单：`domain 只能是 finance | ai | reading 之一，禁止自造新值`
      b. 编译后验证：检查 compiled 页的 `domain` 字段是否在白名单内，不在则拒绝写入并报错
      c. 已生成的非法目录（如 `macwiki/optics/`）直接删除——macwiki 是编译产物，出问题直接重新编译
    - **排查命令**：`find ~/.hermes/skills/rainevo/memory/macwiki -maxdepth 1 -type d ! -name '.*' | sort` — 列出所有顶层目录，检查是否有非预期英文目录（合法目录应为 `ai`、`finance`、`reading` 等中文或白名单值）
