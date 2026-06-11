---
title: Wiki 健康检查阈值
type: procedure
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, quality, gates, consistency, audit, rainevo]
---

# Wiki 健康检查阈值（Quality Gates）

> 来源：`skills/rainevo/wiki_manager/wiki_consistency_check.py`
>         `skills/rainevo/wiki_manager/wiki_compiled_quality_audit.py`

## 检查项清单

来源：`wiki_consistency_check.py` `CHECK_FUNCTIONS`

| 检查项 | 级别 | 触发条件 |
|--------|------|----------|
| `compiled_state_refs` | error | state 引用不存在的 compiled 文件 |
| `compiled_state` | error | compiled state 文件不存在/解析失败 |
| `raw_directory` | error | raw/ 目录不存在或无 Markdown 文件 |
| `compiled_directory` | error | compiled/ 目录不存在或无 Markdown 文件 |
| `frontmatter` | warning | 缺少 title/date/tags 等必需字段 |
| `stale_page` | warning | compiled >30天未更新 |
| `stale_page` | info | compiled >60天未更新（归档候选） |
| `provenance_raw_file` | warning | provenance.raw_file 缺失或引用的 raw 文件不存在 |
| `pending_raw` | warning | raw 文件超过 7 天未编译 |
| `orphan_compiled` | info | compiled 无对应 raw 来源 |
| `canonical_stock_pages` | warning | stock 页面缺少必需章节或 raw_files 引用不存在 |
| `category` | warning | category 与目录不一致或不在预定义列表 |
| `h1` | warning | 缺少 h1 标题 |
| `generated_block` | warning | 缺少 AUTO-GENERATED 区块或区块过短（<100 chars） |
| `cross_refs_validity` | — | 规则定义，引用文件必须存在 |

## 阈值

来源：`wiki_consistency_check.py` `check_stale_pages`、`llm_adapter.py` `_CIRCUIT_BREAKER_*`

| 指标 | 阈值 | 级别 |
|------|------|------|
| 编译后 stale | >30天 | warning |
| 编译后 stale（归档候选） | >60天 | info |
| raw 未编译 | >7天 | warning |
| Circuit breaker 连续失败 | 3 次 / 300s 窗口 | 熔断 |

## 自动修复能力

来源：`heal_canonical_sections.py`、`wiki_lint_fix.py`

| 修复 | 工具 | 作用 |
|------|------|------|
| 补充缺失 canonical sections | `heal_canonical_sections.py` | 为 canonical stock 页自动补充 5 个必需章节 |
| 修复 duplicate pages/titles | `wiki_lint_fix.py` | 修复重复页面/标题 |

### heal_canonical_sections.py 修复范围

自动管理的 5 个章节（仅对 `page_kind=canonical_stock` 的页面生效）：
1. `## 当前有效结论`
2. `## 时间线`
3. `## 来源锚点`
4. `## 冲突与待核实`
5. `## 已过期/仅历史参考`

## Quality Audit 补充检查

来源：`wiki_compiled_quality_audit.py` `score_compiled_page`

Quality audit 在 consistency check 之上增加语义层面检查，用于识别 LLM 审查候选：

| 检查项 | 严重度 | 触发条件 | 分值 |
|--------|--------|----------|------|
| `missing_frontmatter` | medium | 缺少 title/domain/category/provenance 之一 | 25 |
| `missing_required_section` | medium | 正文缺少 ## 摘要/关键信息/来源锚点/板块归类 | 20 |
| `missing_generated_block` | medium | 缺少 AUTO-GENERATED block | 20 |
| `short_generated_block` | low | AUTO-GENERATED block <300 chars | 10 |
| `canonical_missing_raw_files` | high | canonical 个股页缺少 provenance.raw_files | 60 |
| `canonical_missing_source_anchor` | high | canonical 个股页缺少 [S1]/[S2] 来源编号 | 50 |
| `canonical_missing_conflict_section` | medium | canonical 个股页缺少冲突与待核实章节 | 30 |
| `semantic_risk_without_review_section` | medium | 正文出现风险词但无冲突章节 | 30 |
| `unreadable_markdown` | high | Markdown 解析失败 | 100 |

## 风险词列表

来源：`wiki_compiled_quality_audit.py` `SEMANTIC_RISK_TERMS`

```
冲突, 矛盾, 错位, 不一致, 素材不足, 待核实, 过期
```

正文中出现上述词但缺少 `## 冲突与待核实` 章节时触发审查。

## 自动修复条件

来源：`heal_canonical_sections.py`

- 仅对 `page_kind=canonical_stock` 的页面生效
- 仅在 AUTO-GENERATED 结束标记前插入
- 支持的 frontmatter 来源字段：`provenance.raw_files` → `provenance.raw_file` → `frontmatter.sources` → 按 stock_code 扫描 raw 目录（fallback 链）
