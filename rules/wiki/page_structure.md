---
title: Wiki 页面结构标准
type: procedure
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, pages, structure, frontmatter, rainevo]
---

# Wiki 页面结构标准

> 来源：`skills/rainevo/wiki_manager/core.py`
>         `skills/rainevo/wiki_manager/compiler.py`
>         `skills/rainevo/wiki_manager/heal_canonical_sections.py`

## Frontmatter 必需字段

来源：`core.py` `FRONTMATTER_KEYS`

完整 valid key 列表：
`title`, `type`, `domain`, `category`, `sources`, `cross_references`, `provenance`, `created`, `updated`, `status`, `confidence`, `generated_by`

### 准入检查（consistency check `frontmatter` 检查项）

- `title`（str）— 必需
- `date` / `created` / `updated`（至少一个）— 必需
- `tags`（list）— 必需
- `provenance`（dict，compiled 文件必需，含 `raw_file` 或 `raw_files` 字段）

### Frontmatter 生成规则

来源：`compiler.py` `DEFAULT_RAINEVO_COMPILE_CONTEXT`

- 编译器负责生成/规范 compiled 页 frontmatter
- LLM 正文**不得输出 frontmatter**
- compiled 页 frontmatter 保持 `title`、`type`、`domain`、`category`、`sources`、`provenance`、`created`、`updated`、`status`、`confidence`、`generated_by` 等标准字段
- Finance 可使用 `concept`/兼容 `subcategory` 扩展字段：按 raw 文件所在子目录、标题和关键词自动推断本地概念 WIKI（如 `AI算力/光模块/通信` → `AI算力/光模块.md`），不再把细分层级映射成 compiled 子目录；无概念时省略。

## 有效页面类型

来源：`core.py` `VALID_PAGE_TYPES`

```python
{"concept", "entity", "analysis", "procedure", "source-summary",
 "risk-alert", "question", "meta", "log", "index", "compiled"}
```

详见 `compile_prompts.md` 的页面类型说明。

## Auto-Generated 区域

来源：`compiler.py` `AUTO_START` / `AUTO_END` 常量

```python
AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
AUTO_END   = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"
```

- AI 自动维护区域，编译时覆盖该区域内全部内容
- 手动编辑区域必须在标记**之外**
- 最小生成字数：100 chars（低于此值的认定为过短）

另有近期索引区域标记：
```python
CROSS_REF_INDEX_START = "<!-- AUTO-GENERATED:WIKI-MANAGER RECENT START -->"
CROSS_REF_INDEX_END   = "<!-- AUTO-GENERATED:WIKI-MANAGER RECENT END -->"
```

## 正文必需章节

来源：各 domain prompt 模板、`wiki_compiled_quality_audit.py` `REQUIRED_SECTIONS`

所有 compiled 页正文必须包含：
- `## 摘要`
- `## 关键信息`（按主题分 2-4 节）
- `## 来源锚点`
- `## 板块归类`

## Canonical Stock 标准章节（Finance 个股分析）

来源：`heal_canonical_sections.py`、`wiki_consistency_check.py` `check_canonical_stock_pages`

所有 canonical stock compiled 文件必须包含以下 5 个章节：

| 章节 | 说明 |
|------|------|
| `## 当前有效结论` | 当前看多/看空判断，含来源编号 |
| `## 时间线` | 关键事件时间序列，标注 [S1]/[S2] |
| `## 来源锚点` | 引用的 raw 来源列表（含 Obsidian wikilink） |
| `## 冲突与待核实` | 矛盾点、待确认信息 |
| `## 已过期/仅历史参考` | 不再有效但保留历史记录的信息 |

### Canonical Stock Frontmatter 附加字段

来源：`wiki_consistency_check.py` `check_canonical_stock_pages`

- `page_kind: canonical_stock` — 标记页面类型
- `stock_code` — 股票代码（如 `688428.SH`）
- `stock_name` — 股票名称
- `provenance.raw_files` — 原始来源文件列表
- `provenance.source_count` — 来源数量（与 raw_files 长度一致）

## Category 与目录一致性

来源：`wiki_consistency_check.py` `check_category`

- compiled 文件必须放在 `compiled/<category>/` 子目录下
- frontmatter 的 `category` 字段必须与所在目录名称一致
- Finance 大类目录索引使用 `compiled/<category>/README.md`；历史 `index.md` 只作为兼容索引，不承载新概念内容
- Finance 个股页按市场拆分：A 股放 `compiled/个股分析/`，港股放 `compiled/个股分析/港股/`，美股放 `compiled/个股分析/美股/`，台湾股放 `compiled/个股分析/台湾股/`
- Finance 大类目录下禁止用 `<concept>/...` 子目录承载内容；细分行业/概念必须落到 `compiled/<category>/<concept>.md`。唯一例外是 `compiled/个股分析/港股|美股|台湾股/` 市场目录。
- `concept`/兼容 `subcategory` 字段（如有）标识细分概念，但只影响目标文件名，不影响目录层级
- 分类必须属于 domain 的预定义分类列表（见 `compile_prompts.md`）

## 分类匹配规则

来源：`core.py` `CATEGORY_RULES`

每个 domain 有基于关键词的分类匹配规则。编译器用输入 raw 素材的文件名/路径包含的关键词推断 `category`。Finance 域另有 `FINANCE_SOURCE_CATEGORY_MAP_FALLBACK` 和 `FINANCE_CATEGORY_ALIASES_FALLBACK`（来源：`compiler.py`）处理 legacy 数据源对应关系。
