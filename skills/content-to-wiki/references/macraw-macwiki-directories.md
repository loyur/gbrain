# macraw / macwiki 目录结构速查

> 外部内容入库时参考此文件确定目标目录。

## Brain 根路径

所有页面存储在 Rainevo brain 中，通过 slug 定位。
文件物理路径：`~/.hermes/skills/rainevo/memory/macwiki/`

## macraw（原始稿 - type=raw）

| 内容类型 | slug 示例 | 说明 |
|---------|----------|------|
| 市场/TMT日报 | `macraw/danmu-tmt-daily-2026-06-30` | 弹幕组TMT日报、市场简报等 |
| AI技术文章 | `macraw/ai/sag-plus-llm-wiki` | 技术方法论、AI架构等 |
| 读书笔记 | `macraw/reading/reading-perplexity-{slug}-{date}` | Perplexity 搜索的读书笔记 |
| 段子群每日总结 | `macraw/段子群每日总结_2026-06-29` | 段子群 docx 原始稿 |
| 研报/调研纪要 | `macraw/中金-韩股杠杆风险-2026-06-28` | 研报原文 |

**slug 规范：**
- 优先用 `macraw/{标识}-{YYYY-MM-DD}` 格式
- ⚠️ **slug 避免中文汉字**（gbrain `validateSlug()` 的 `toLowerCase()` + addTag 精确匹配有 bug）
- 建议按来源加前缀：`wx-`（微信）、`danmu-`（弹幕组）、`zsxq-`（知识星球）、`web-`（网页）、`report-`（研报）、`policy-`（政策）、`industry-`（行业）
- 示例：`macraw/wx-deepseek-analysis-2026-07-01` ✅
- 避免：`macraw/弹幕组TMT日报_2026-06-30` ❌

## macwiki / compiled（编译稿 - type=compiled）

| wiki 板块 | slug 示例 | 说明 |
|----------|----------|------|
| 每日信息汇总 | `finance/每日信息汇总/2026-06-29` | 每日市场/行业信息聚合 |
| 个股分析 | `finance/个股分析/002475.sz-立讯精密` | 个股深度分析 |
| AI技术 | `ai/AI技术与模型/browser-harness-浏览器自动化框架` | AI/技术类 |
| 读书笔记 | `macwiki/reading/人文历史/reading-perplexity-{slug}-{date}` | 读书笔记编译版 |
| 散户情绪 | `finance/compiled/散户情绪/` | 群聊围观/情绪观察 |

## 典型编译页格式

参考 `finance/每日信息汇总/2026-06-29`：

**frontmatter：**
```yaml
type: compiled
domain: finance
category: 每日信息汇总
status: published
provenance:
  workflow: 大象-compile
  compiled_at: YYYY-MM-DD
tags: [每日信息汇总, 相关标签]
```

**body：**
- 来源引用（`> 来源：...`）
- 分区块精炼摘要
- 关键数据点突出标记
- 末尾 `[[macraw/{slug}|原始文档]]` wikilink

## 经验教训

### 中文 slug 问题（2026-07-01 发现）
Rainevo MCP `put_page` 在写入含中文汉字的 slug 时，自动 tag reconciliation 阶段会报 `addTag failed: page not found` 并导致整个写入失败。

**已确认：** 即使使用 `gbrain capture --file` CLI 写入，如果 slug 含中文也会触发相同错误。
**根因：** gbrain `src/core/utils.ts` 中 `validateSlug()` 的 `toLowerCase()` + `addTag` 的 `SELECT slug = $1` 精确匹配在 CJK 环境下失败。

**修复：**
- 短期：一律使用英文/拼音 slug，建议按来源加前缀（`wx-`、`danmu-`、`zsxq-`、`web-` 等）
- 长期：向 gbrain upstream 提 PR 修复 `validateSlug` 跳过 CJK 字符的 toLowerCase
- 兜底：如果用 `mcp_rainevo_put_page` 连续失败 3 次导致 MCP 被标记为 unreachable，等待 ~60s auto-retry 冷却后改用 `gbrain capture --file` CLI 配合英文 slug 写入
