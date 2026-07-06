# macraw / macwiki 目录结构速查

> 外部内容入库时参考此文件确定目标目录。
> **v1.12.0 (2026-07-06)**：finance 全部 19 个子目录 active 可写入；按内容主题精准归类。
> **v1.11.0 (2026-07-06)**：旧版规则——finance 只走 2 个 Active 目录（已废除）。

## Brain 根路径

所有页面存储在 Rainevo brain 中，通过 slug 定位。
文件物理路径：`~/.hermes/skills/rainevo/memory/macwiki/`

## 权威索引

**`macwiki/finance/index.md` 是目录体系的唯一权威基准。** 未经主公授权不得新增/删除/改名任何目录。

## macraw（原始稿 - type=raw）

> ⚠️ **铁律（2026-07-06 v1.12.0 确立）**：
> - macraw 3 域不变：finance / ai / reading
> - **finance 全部 19 个子目录 active**，按内容主题精准归类（见分类参考表）
> - 非金融类走 `macraw/ai/` 或 `macraw/reading/`
> - 不得自造新目录，子目录以各域 index.md 为权威基准
> - `raw/` 保留为历史遗留，**不建议新增写入**
> - 旧 v1.11.0 的 "2 Active 目录" 规则已废除

### finance 域分类参考（19 子目录全部 active）

> **写入前必须按内容主题精准归类**，不得全部堆入 `daily-info/`。

| 归类 | 子目录 | 典型内容 |
|------|--------|---------|
| **信息流** | `daily-info/` | 当日市场日报、TMT 日报、弹幕组、宏观政策快讯、散户情绪汇总、群聊汇总 |
| | `daily-digest/` | 每日摘要汇总 |
| | `zsxq/` | 知识星球内容 |
| | `xueqiu/` | 雪球内容 |
| | `other-news/` | 其他新闻 |
| **深度分析** | `concept-stock/` | 概念/板块/个股深度材料 → 编译到概念 wiki 或个股 wiki |
| | `stock-analysis/` | 个股深度分析 |
| | `stock/` | 个股基础数据 |
| **行业/板块** | `ai-computing/` | AI 算力 |
| | `new-energy/` | 新能源 |
| | `consumer-healthcare/` | 消费医药 |
| | `cyclical-industries/` | 周期行业 |
| **宏观/政策** | `macro-research/` | 宏观研究 |
| | `macro-analysis/` | 宏观分析 |
| | `policy/` | 政策解读 |
| | `market-hotspots/` | 市场热点 |
| **方法/规则** | `methodology/` | 方法论 |
| | `trading-rules/` | 交易规则 |
| | `retail-sentiment/` | 散户情绪分析 |
| **历史遗留** | `raw/` | 旧未分类文件，**不建议新增写入** |

### 编译方向映射（v1.12.0）

| 源子目录 | 编译方向 |
|---------|---------|
| `daily-info/`、`daily-digest/`、`zsxq/`、`xueqiu/`、`other-news/`、`market-hotspots/`、`retail-sentiment/`、`policy/`、`macro-analysis/` | → `finance/每日信息汇总/{date}` |
| `concept-stock/`、`stock-analysis/`、`stock/` | → `finance/{板块}/{概念}.md` 或 `finance/个股分析/{code}-{name}.md` |
| `macro-research/`、`methodology/`、`trading-rules/`、行业类（`ai-computing/`/`new-energy/`/等） | 按内容判断：信息流型→每日汇总，深度型→概念 wiki 或个股 wiki |

### Active 目录（非 finance）

| 子目录 | 用途 | 编译方向 |
|--------|------|---------|
| `macraw/ai/` | AI/技术/方法论文章（非财经类） | → `ai/{板块}/` |
| `macraw/reading/` | 读书笔记 | → `reading/{板块}/` |

### ~~Frozen 目录~~（已废除 v1.11.0 frozen 规则，v1.12.0 全部 active）

> v1.11.0 曾将 18 个旧目录标记为 frozen，v1.12.0 主公决定全部恢复 active。
> 原文件仍在目录中保留，可继续写入新内容。
> 3 个文件极少的目录（group-chat-logs/、semiconductor/、research-notes/）已于 Phase 1 (2026-07-07) 删除。

### slug → 物理路径映射（v1.12.0）

| 内容类型 | slug 示例 | 物理路径 | 编译方向 |
|---------|----------|---------|---------|
| 市场日报/TMT日报/弹幕组 | `macraw/finance/daily-info/danmu-tmt-daily-2026-07-06` | `macraw/finance/daily-info/danmu-tmt-daily-2026-07-06.md` | → 每日信息汇总 |
| 群聊汇总/散户情绪 | `macraw/finance/daily-info/duanzi-daily-2026-07-06` | `macraw/finance/daily-info/duanzi-daily-2026-07-06.md` | → 每日信息汇总 |
| 行业产业链深度 | `macraw/finance/concept-stock/industry-vcsel-cpo-inp-2026-07-06` | `macraw/finance/concept-stock/industry-vcsel-cpo-inp-2026-07-06.md` | → 概念 wiki |
| 个股研报 | `macraw/finance/concept-stock/report-cicc-stock-2026-07-06` | `macraw/finance/concept-stock/report-cicc-stock-2026-07-06.md` | → 个股 wiki |
| 宏观研究 | `macraw/finance/macro-research/macro-q2-gdp-2026-07-06` | `macraw/finance/macro-research/macro-q2-gdp-2026-07-06.md` | → 每日汇总 或 概念 wiki |
| 政策解读 | `macraw/finance/policy/policy-csi-reform-2026-07-06` | `macraw/finance/policy/policy-csi-reform-2026-07-06.md` | → 每日信息汇总 |
| 交易规则/方法论 | `macraw/finance/methodology/trend-follow-v2` | `macraw/finance/methodology/trend-follow-v2.md` | → 不自动编译 |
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
- macraw 本身即 raw 层，不嵌套 `raw/` 子目录
- `macraw/finance/raw/` 下 2,458 文件保留为历史遗留，v1.12.0 不建议新增写入
- crawler 的 `_compute_macraw_filepath` 所有路由已重定向到 `daily-info/`（Phase 2 修复）

### v1.11.0 目录收敛（2026-07-06，已废除）
- 从 21 个旧目录收敛到 2 个 Active 目录（daily-info + concept-stock）
- ❌ **已被 v1.12.0 废除**：主公决定 finance 全部 19 个子目录恢复 active

### v1.12.0 全目录 active（2026-07-06）
- **核心变更**：主公选择"finance 全部 19 个子目录保留 active，可继续写入"
- **分类原则**：按内容主题精准归类到合适的子目录，不得全部堆入 daily-info/
- **白名单更新**：Step 2.5 路径校验从 4 条扩至 finance 19 + ai 14 + reading 1
- **5 大分类**：信息流 / 深度分析 / 行业板块 / 宏观政策 / 方法规则
