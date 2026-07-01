---
name: content-to-wiki
version: 1.1.0
description: 外部内容（微信文章、网页文章、市场日报等）→ macraw raw → macwiki compiled 通用入库流程。覆盖分类路由、slug 规范（英文/pinyin）、内容编译、重复检测和验证。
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
---

# Content to Wiki — 外部内容入库通用流程

## 定位

当用户分享外部内容时，自动遵循 **raw → compiled** 双步入库：
- **raw** → 保存完整原文到 `macraw/`
- **compiled** → 精炼摘要到对应的 wiki 板块

**与同类 skill 的分工：**
- `daily-reading-note`：豆瓣读书笔记专用（Perplexity 搜索 → macraw/reading → macwiki/reading）
- `news-data-ingest`：A股财经/股票内容入库到 `news_data` 表（雪球/研报等 → DB）
- `content-to-wiki`：**通用外部内容**（市场日报、TMT日报、公众号文章、网页文章、方法论等 → brain）

## 路由决策表

| 内容类型 | 路由 |
|---------|------|
| **市场日报 / TMT日报** | 走本 skill → `macraw/{标识}-{date}` raw → `finance/每日信息汇总/{date}` compiled |
| **AI/技术/方法论文章** | 走本 skill → `macraw/ai/{slug}` raw → `ai/ai技术与模型/` 或对应板块 compiled |
| **A股个股研报/调研纪要** | `news-data-ingest`（入库 `news_data`）+ 玄武更新对应个股 wiki（若需深度沉淀） |
| **知识星球附件** | `zsxq-attachment-ingestion`（自动 pipeline） |
| **读书笔记** | `daily-reading-note`（豆瓣+Perplexity） |
| **群聊汇总/情绪观察** | 派玄武编译到 `macwiki/finance/compiled/散户情绪/` |
| **其他通用内容** | 走本 skill，按内容分类定目标目录 |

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

在用 MCP 写入之前，先检查是否已有同日期同来源的内容入库。

**检测方法（任选其一）：**
- 用 `mcp_rainevo_search` 或 `mcp_rainevo_list_pages` 按 slug 前缀模糊查找：`macraw/{标识}-*`
- 或在 brain 中搜索原始 URL 的前 40 字符

**处理逻辑：**
- 如果发现完全重复（同来源+同日期+同标题）→ 跳过入库，告知用户「该内容已于今日入库」
- 如果发现相似内容但不同版本 → 询问用户是否要覆盖或追加
- 如果没有重复 → 继续 Step 3

### Step 3: 保存 raw 到 macraw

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
根据路由决策表选目标目录，创建 compiled 页。

**compiled 最小 frontmatter 模板：**
```yaml
---
type: compiled
domain: {domain}
category: {category}
status: published
provenance:
  workflow: content-to-wiki
  compiled_at: YYYY-MM-DD
  raw_slug: macraw/{标识}-{date}
tags: [标签1, 标签2]
---
```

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

### Step 5: 验证
用 `mcp_rainevo_get_page` 确认两个页面均可读取。

## 参考

- **目录结构速查**：详见 `references/macraw-macwiki-directories.md`
- **已有 compiled 示例**：`finance/每日信息汇总/2026-06-29` 展示每日信息汇总的完整格式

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

6. **compiled 页格式一致性**：参照上方 compiled 模板，保持 frontmatter（domain、category、provenance）统一格式

7. **delegate_task 路径陷阱**：用 `delegate_task` 派工编译时，子代理可能写入 `~/macwiki/` 而非正确的 `~/.hermes/skills/rainevo/memory/macwiki/`。**预防**：在 context 中显式写全绝对路径
