# macraw / macwiki 目录结构速查

> 外部内容入库时参考此文件确定目标目录。
> **v1.11.0 (2026-07-06)**：finance 入库只走 2 个 Active 目录；21 个旧目录 frozen。

## Brain 根路径

所有页面存储在 Rainevo brain 中，通过 slug 定位。
文件物理路径：`~/.hermes/skills/rainevo/memory/macwiki/`

## 权威索引

**`macwiki/finance/index.md` 是目录体系的唯一权威基准。** 未经主公授权不得新增/删除/改名任何目录。

## macraw（原始稿 - type=raw）

> ⚠️ **铁律（2026-07-06 v1.11.0 确立，2026-07-07 Phase 2 更新）**：
> - finance 入库**只走** `daily-info/` + `concept-stock/` 两个目录
> - 非金融类走 `macraw/ai/` 或 `macraw/reading/`
> - **禁止写入** 18 个 frozen 旧目录
> - 旧目录文件保留不动，新旧划断
> - `raw/` 的 crawler 写入已通过 Phase 2 封堵（输出重定向到 daily-info/）

### Active 目录（finance）

| 子目录 | 用途 | 编译方向 |
|--------|------|---------|
| `macraw/finance/daily-info/` | 当日综合信息流（市场日报/TMT日报/弹幕组/宏观政策快讯/散户情绪/群聊汇总） | → `finance/每日信息汇总/{date}` |
| `macraw/finance/concept-stock/` | 聚焦特定概念/板块/个股的深度材料（行业产业链/个股研报/调研纪要） | → `finance/{板块}/{概念}.md` 或 `finance/个股分析/{code}-{name}.md` |

### Active 目录（非 finance）

| 子目录 | 用途 | 编译方向 |
|--------|------|---------|
| `macraw/ai/` | AI/技术/方法论文章（非财经类） | → `ai/{板块}/` |
| `macraw/reading/` | 读书笔记 | → `reading/{板块}/` |

### Frozen 目录（finance — 18 个，划断 2026-07-06）

> 🧊 这些目录不再新增文件。完整列表及文件数见 `macwiki/finance/index.md`。
> 3 个文件极少的目录（group-chat-logs/、semiconductor/、research-notes/）已于 Phase 1 (2026-07-07) 删除。

| # | 目录 | 文件数 | 旧用途 |
|---|------|--------|--------|
| 1 | `zsxq/` | 16,445 | 知识星球 |
| 2 | `other-news/` | 10,923 | 其他新闻 |
| 3 | `stock-analysis/` | 3,767 | 个股分析 |
| 4 | `raw/` | 2,458 | 旧 raw（嵌套，已废弃） |
| 5 | `macro-analysis/` | 1,839 | 宏观分析 |
| 6 | `stock/` | 667 | 个股 |
| 7 | `daily-digest/` | 464 | 市场日报/TMT日报 |
| 8 | `market-hotspots/` | 348 | 市场热点 |
| 9 | `xueqiu/` | 174 | 雪球 |
| 10 | `trading-rules/` | 57 | 交易规则 |
| 11 | `policy/` | 51 | 政策解读 |
| 12 | `ai-computing/` | 19 | AI算力 |
| 13 | `retail-sentiment/` | 18 | 散户情绪 |
| 14 | `methodology/` | 12 | 方法论 |
| 15 | `new-energy/` | 7 | 新能源 |
| 16 | `cyclical-industries/` | 4 | 周期行业 |
| 17 | `consumer-healthcare/` | 4 | 消费医药 |
| 18 | `macro-research/` | 3 | 宏观研究 |

### slug → 物理路径映射（v1.11.0 Active 目录）

| 内容类型 | slug 示例 | 物理路径 | 编译方向 |
|---------|----------|---------|---------|
| 市场日报/TMT日报/弹幕组 | `macraw/finance/daily-info/danmu-tmt-daily-2026-07-06` | `macraw/finance/daily-info/danmu-tmt-daily-2026-07-06.md` | → 每日信息汇总 |
| 群聊汇总/散户情绪 | `macraw/finance/daily-info/duanzi-daily-2026-07-06` | `macraw/finance/daily-info/duanzi-daily-2026-07-06.md` | → 每日信息汇总 |
| 行业产业链深度 | `macraw/finance/concept-stock/industry-vcsel-cpo-inp-2026-07-06` | `macraw/finance/concept-stock/industry-vcsel-cpo-inp-2026-07-06.md` | → 概念 wiki |
| 个股研报 | `macraw/finance/concept-stock/report-cicc-stock-2026-07-06` | `macraw/finance/concept-stock/report-cicc-stock-2026-07-06.md` | → 个股 wiki |
| AI/技术文章 | `macraw/ai/sag-plus-llm-wiki` | `macraw/ai/sag-plus-llm-wiki.md` | → ai/{板块} |
| 读书笔记 | `macraw/reading/reading-perplexity-{slug}-{date}` | `macraw/reading/reading-perplexity-{slug}-{date}.md` | → reading/{板块} |

**slug 规范：**
- 优先用 `macraw/{domain}/{目录}/{前缀}-{标识}-{YYYY-MM-DD}` 格式
- ⚠️ **slug 避免中文汉字**（gbrain `validateSlug()` 的 `toLowerCase()` + addTag 精确匹配有 bug）
- 建议按来源加前缀：`wx-`（微信）、`danmu-`（弹幕组）、`zsxq-`（知识星球）、`web-`（网页）、`report-`（研报）、`policy-`（政策）、`industry-`（行业）
- 示例：`macraw/finance/daily-info/wx-deepseek-analysis-2026-07-01` ✅

## macwiki / compiled（编译稿 - type=compiled）

| wiki 板块 | slug 示例 | 说明 |
|----------|----------|------|
| 每日信息汇总 | `finance/每日信息汇总/2026-07-06` | 每日市场/行业信息聚合 |
| 个股分析 | `finance/个股分析/002475.sz-立讯精密` | 个股深度分析 |
| 概念 wiki | `finance/AI算力/光模块` | 概念/板块 wiki |
| AI技术 | `ai/AI技术与模型/browser-harness` | AI/技术类 |
| 读书笔记 | `reading/人文历史/reading-perplexity-{slug}-{date}` | 读书笔记编译版 |

## 经验教训

### 中文 slug 问题（2026-07-01 发现）
Rainevo MCP `put_page` 在写入含中文汉字的 slug 时，自动 tag reconciliation 阶段会报 `addTag failed: page not found` 并导致整个写入失败。

**已确认：** 即使使用 `gbrain capture --file` CLI 写入，如果 slug 含中文也会触发相同错误。
**根因：** gbrain `src/core/utils.ts` 中 `validateSlug()` 的 `toLowerCase()` + `addTag` 的 `SELECT slug = $1` 精确匹配在 CJK 环境下失败。

**修复：**
- 短期：一律使用英文/拼音 slug，建议按来源加前缀（`wx-`、`danmu-`、`zsxq-`、`web-` 等）
- 长期：向 gbrain upstream 提 PR 修复 `validateSlug` 跳过 CJK 字符的 toLowerCase
- 兜底：如果用 `mcp_rainevo_put_page` 连续失败 3 次导致 MCP 被标记为 unreachable，等待 ~60s auto-retry 冷却后改用 `gbrain capture --file` CLI 配合英文 slug 写入

### macraw 不嵌套 raw 子目录（2026-07-05）
<!-- 2026-07-06 路径已迁移至 daily-info/，下方描述为历史规范 -->
- **错误**：`macraw/{slug}.md`（根目录平铺）或 `macraw/finance/raw/{slug}.md`（嵌套 raw）
- **正确**：`macraw/finance/daily-info/{slug}.md` 或 `macraw/finance/concept-stock/{slug}.md`
- **旧存**：`macraw/finance/raw/` 下 2,458 文件保留，新旧划断

### v1.11.0 目录收敛（2026-07-06）
- 从 21 个旧目录收敛到 2 个 Active 目录（daily-info + concept-stock）
- 编译方向从多路由收敛到 2 出口（每日信息汇总 + 概念/个股 wiki）
- 旧目录 frozen 后仍由编译管线 cron 兜底编译
