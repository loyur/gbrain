---
title: Wiki 关联化标准
type: procedure
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, cross_references, associations, rainevo]
> **生效状态：需 P0-1（链接化投资图谱）完成后方可完全落实。** 当前为结构定义文档，编译器中 cross_refs pass 已实现。
---

# Wiki 关联化标准

> 由 `compiler.py` 的 `build_cross_references_for_pages` 和 `rebuild_cross_references` 维护

## 关联规则

来源：`compiler.py` `build_cross_references_for_pages`

### 确定规则

1. **同板块股票互相关联** — 同一 sector/industry/board/plate 下的股票页互相引用
   - 来源字段：`sector`、`sectors`、`industry`、`industries`、`board`、`plate`
   - 非股票页的 `category` 也会加入 sector 集合
2. **引用相同原始来源的文件互相关联** — 共享 sources 或 provenance 引用的文件
3. **个股引用所属板块/行业页面** — stock 页面引用其 sector 所属的非股票页面
4. **板块页面列出所属个股** — 非股票页面与所属股票关联（通过 `related_stocks` 字段）

### 关联权重

- 优先关联相同 topic/theme（来自 `theme`、`themes`、`topic`、`topics`、`tags`、`related_topics`、`concepts` 字段）
- 每条关系列表上限：24 条

## 格式

来源：`compiler.py` `rebuild_cross_references`

frontmatter 的 `cross_references` 字段：

```yaml
cross_references:
  same_sector: ["688428.SH-诺诚健华", ...]
  same_theme: ["AI算力周期", ...]
  related_topics: ["行业深度：XX", ...]
```

每个 key 的值是排序且去重的页面引用列表（`path.stem`）。

## 执行流程

来源：`compiler.py` `rebuild_cross_references`

```python
pages = _iter_compiled_pages(target_root)
refs_by_path = build_cross_references_for_pages(pages)
for path, refs in refs_by_path.items():
    if frontmatter.get("cross_references") == refs:
        continue  # 跳过未变化
    frontmatter["cross_references"] = refs
    frontmatter["updated"] = today_str()
    path.write_text(dump_markdown(frontmatter, body))
```

### 条件

- 仅在 `cross_references` 值**有变化**时才写回，避免不必要的文件修改
- 写回时同时更新 `updated` 字段为当天日期

## 更新时机

- `rebuild_cross_references` 在编译流程中由 `rebuild_cross_references` 函数调用
- 每次批量编译后自动执行

## 验证

来源：`wiki_consistency_check.py`（规则定义，检查项 `cross_refs_validity`）

- `cross_refs_validity` 检查：`cross_references` 中引用的文件必须存在
- 目前由 runbook 定义，未在 consistency check 中单独实现为独立检查项，由一致性检查体系覆盖
