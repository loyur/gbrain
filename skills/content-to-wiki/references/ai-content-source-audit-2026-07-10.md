# AI 内容源审计 — 覆盖现状与推荐新增源（2026-07-10）

> 审计日期：2026-07-10 | 审计角色：大象
> 用途：记录当前 AI 知识库爬虫覆盖范围、识别缺口、列出候选新增源并按优先
> 级评估。下次再做同类审计时从此 baseline 出发，无需重复全量调查。

## 审计方法（可复用）

当被问「有哪些源值得加」时，按此流程回答：

1. **盘点现有爬虫基础设施**
   - 检查 `scripts/crawlers/` 有哪些爬虫脚本
   - 检查 `cron/jobs.json` 中当前活跃的 crawl/refine job
   - 检查现有的 `no_agent` cron wrapper 脚本
   - 注意：有 `github-ai-hotspots`（GitHub AI repo 搜索）但无其他 AI 爬虫

2. **盘点 macraw raw 内容量**
   - `find macraw/ai -type f -name '*.md' | wc -l` → raw 文件数
   - `find macraw/finance -type f -name '*.md' | wc -l` → finance raw 数（对比基线）
   - 区分：hermes session（自动归档） vs 爬虫产出 vs 手动导入

3. **盘点 macwiki compiled 量**
   - `find macwiki/ai -type f -name '*.md' | wc -l`
   - 检查各子分类分布（最大的是哪些）
   - 注意：compiled > raw 通常表示 compile 逻辑有问题

4. **识别覆盖缺口**
   - AI 论文（arXiv）→ ❌ 无
   - AI 新闻（机器之心/量子位）→ ❌ 无
   - AI 博客/RSS → ❌ 无
   - HF 模型/论文趋势 → ❌ 无
   - 官方 AI 博客（OpenAI/Anthropic/DeepMind）→ ❌ 无
   - YouTube AI 演讲转录 → ❌ 无

5. **评估候选源**
   - 每源评估：价值（高/中/低）· 爬取成本（低/中/高）· 可复用管道（有无类似 cron 模式）
   - 优先级：P0（高价值低成本）→ P1（高价值中成本）→ P2（增量补充）

6. **产出实施建议**
   - 按批次排列，每批建议实施窗口 1-2 周
   - 新源产出 raw JSON → 自然流入 wiki compile pipeline

## 当前 AI 内容覆盖状态

| 维度 | 数值 |
|------|------|
| macraw/ai/ raw 文件数 | 719 |
| macwiki/ai/ compiled 页面数 | 399 |
| AI 专门爬虫 | 1 个（`github-ai-hotspots`，每日 20:15） |
| AI 爬虫输出格式 | raw JSON → `macraw/ai/raw/AI热点与信息/YYYY-MM-DD.json` |
| AI 内容主要来源 | Hermes session 自动归档 + 手动转发微信公众号文章 |
| finance raw 对比基线 | 4,660 （AI 侧仅为其 15%） |

### macwiki/ai 子分类分布（2026-07-10）

| 分类 | compiled 页数 | 备注 |
|------|-------------|------|
| 记忆系统 | 383 | 含大量 hermes session 归档 |
| AI技术与模型 | 108 | 核心知识 |
| Agent运行经验 | 78 | 运维记录 |
| Agent与自动化系统 | 53 |  |
| AI工程与工具链 | 37 |  |
| 自动进化 | 19 |  |
| 工作流程 | 7 |  |
| AI热点与信息 | 3 | **严重不足，应重点补充** |
| AI产品与应用 | 3 | 薄弱 |
| AI基础设施 | 3 | 薄弱 |
| 治理安全与评测 | 3 | 薄弱 |

## 现有爬虫详情

### github-ai-hotspots（每日 20:15）
- 脚本：`scripts/crawlers/github_ai_hotspots.py`
- cron wrapper：`scripts/cron/no_agent/github-ai-hotspots-1520.sh`
- 方式：`gh search repos` 按 8 个 query 搜索 AI/LLM/Agent/MCP 相关 repo
- 输出：raw JSON 到 `macraw/ai/raw/AI热点与信息/`
- 限制：只搜 repo，不搜论文/新闻/博客；只按 pushed/created 日期，不按 stars 热度排序
- 状态：✅ 正常运行

## 推荐新增 AI 内容源

### P0：高价值·低成本·可复用现有管道

#### 1. arXiv AI/ML 每日论文（cs.AI, cs.LG, cs.CL）

| 属性 | 值 |
|------|-----|
| 价值 | 全球 AI 研究最权威实时入口，每天 100-200 篇新论文 |
| 方式 | Python `arxiv` 库（已有 disabled skill）或 arxiv API：`http://export.arxiv.org/api/query?search_query=cat:cs.AI&sortBy=submittedDate&sortOrder=descending&max_results=50` |
| 管道复用 | 类似 `github-ai-hotspots` 的 `no_agent` cron 模式 |
| 产出 | 每日 raw JSON → `macraw/ai/raw/AI技术与模型/YYYY-MM-DD-arxiv.json` |
| 可编译到 | `ai/AI技术与模型/` |
| 复杂度 | **低**（20-50 行 Python，纯 API 调用） |

#### 2. HuggingFace Daily Papers

| 属性 | 值 |
|------|-----|
| 价值 | 社区筛选后的每日顶会论文（比 arXiv 精炼，自带代码链接/讨论） |
| 方式 | `web_extract` 抓 `https://huggingface.co/papers` 或 RSS：`https://huggingface.co/papers.rss` |
| 产出 | 每日精选论文列表 → `macraw/ai/raw/AI热点与信息/YYYY-MM-DD-hf-papers.json` |
| 可编译到 | `ai/AI热点与信息/` 及 `ai/AI技术与模型/` |
| 复杂度 | **低**（纯 HTTP GET，解析简洁 HTML/RSS） |

#### 3. 机器之心 / 量子位（国内 AI 科技媒体）

| 属性 | 值 |
|------|-----|
| 价值 | **替代手动转发微信公众号**——当前 AI 内容大量依赖主公手动分享 |
| 方式 | RSS feed 或 web_extract |
| 机器之心 RSS | `https://jiqizhixin.com/rss` 或 `https://www.jiqizhixin.com/feed`（需验证） |
| 量子位 | `https://www.qbitai.com/feed`（需验证） |
| 产出 | 每日精选中文 AI 报道 → `macraw/ai/raw/AI热点与信息/` |
| 可编译到 | `ai/AI热点与信息/` |
| 复杂度 | **低-中**（RSS 纯 XML 解析或 HTML parser） |

### P1：高价值·中等实现成本

#### 4. Hacker News AI 热帖

| 属性 | 值 |
|------|-----|
| 价值 | 全球 AI 热度感知标杆，每日高投票帖精准反映行业关注焦点 |
| 方式 | Algolia API：`https://hn.algolia.com/api/v1/search?query=AI+OR+LLM+OR+agent&tags=story&hitsPerPage=30` |
| 产出 | 每日热帖列表 → `macraw/ai/raw/AI热点与信息/YYYY-MM-DD-hn.json` |
| 复杂度 | **低**（官方 API，纯 JSON） |

#### 5. HuggingFace Trending Models

| 属性 | 值 |
|------|-----|
| 价值 | 跟踪模型发布热度——新模型发布 → 趋势榜变化 |
| 方式 | HF API：`https://huggingface.co/api/models?sort=trending&limit=30` |
| 产出 | 每日热榜 → `macraw/ai/raw/AI工程与工具链/YYYY-MM-DD-hf-models.json` |
| 复杂度 | **低**（官方 API） |

#### 6. OpenAI / Anthropic / Google DeepMind 官方博客

| 属性 | 值 |
|------|-----|
| 价值 | 低频但意义极大——GPT-5/Claude 4/Gemini 等发布时不可替代 |
| 方式 | RSS feed 定时检查 |
| OpenAI | `https://openai.com/blog/rss` 或类似 feed |
| Anthropic | `https://www.anthropic.com/feed.xml`（需验证） |
| DeepMind | `https://deepmind.google/blog/rss`（需验证） |
| 调度 | 每 6h 一次即可，不需要高频轮询 |
| 复杂度 | **极低**（RSS） |

### P2：增量补充

#### 7. YouTube AI 发布/演讲转录

- 方式：复用现有 `youtube-content` skill，封装为 cron + 关键词订阅频道列表
- 价值：关键发布会（OpenAI DevDay, Google I/O, 模型发布）的文字版
- 复杂度：**中**（需先确定订阅频道列表）

#### 8. InfoQ 中文 AI/ML / 36氪 AI 频道

- 方式：RSS 或 web_extract
- 价值：国内技术实践类内容，偏落地而非新闻
- 复杂度：**低**

## 采集量预估（每日新增）

| 源 | 预估日新增 raw | 编译后 wiki 页 |
|---|---|---|
| arXiv AI/ML 论文 | ~100-200 条（可选 top 30 入库） | 每日精选 ~10-20 条 |
| HF Daily Papers | ~30-50 条 | 每日精选 ~5-10 条 |
| 机器之心/量子位 | ~10-20 篇 | 每日精选 ~5-10 条 |
| HN AI 热帖 | ~10-20 条 | 每日热点 ~5 条 |
| HF Trending Models | ~20 条（增量） | 每周汇总 |
| 官方博客 | ~0-3 篇/周 | 实时入库 |
| **合计** | **~100-150 条 raw/日** | 比当前 719 条历史积累增长 ~5x/日 |

## 优先实施建议

**第一批（P0，最快落地）**：arXiv + HF Daily Papers + HN AI
- 复用现有 `no_agent` cron 模式
- 都走 API 纯 JSON，脚本不超过 50 行
- 产出 raw JSON 后自然流入 wiki compile pipeline
- 每源 1 个 cron job，调度可放在非高峰时段

**第二批（P1）**：机器之心/量子位
- 需验证 RSS feed 地址或写简单 HTML parser
- 替代手动转发，减少主公人工操作

**第三批（P2）**：模型热点 + 官方博客 + YouTube
