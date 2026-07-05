---
title: "memevo 旧数据迁移方案"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources: []
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "ai/经验沉淀/memevo-migration-checklist.md"
  workflow: "manual_compile"
created: "2026-04-06"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "xuanwu"

# memevo 旧数据迁移方案 (P2)

## 摘要

memevo 旧数据迁移方案，分析 mem0_memories（v1, 110条）、mem0_memories_v2（v2, 249条）与 memevo（20条）三个 collection 的重叠关系，提供迁移决策树。

## 现状分析

### 三个 Collection 概览

| Collection | 嵌入数 | type 分布 | 说明 |
|:---|---|:---|:---|
| mem0_memories | 110 | daily_memory | 旧 v1，全部被 v2 包含 |
| mem0_memories_v2 | 249 | daily_memory, weekly_distill | 旧 v2，v1 超集 |
| memevo | 20 | wiki_page, wiki_schema | 当前 canonical |

### 重叠分析

- v1 ∩ v2 = 110/110（v1 完全包含在 v2 中）
- v1 ∩ memevo = 0（无重叠）
- v2 ∩ memevo = 0（无重叠）
- **结论**：旧库和新库是完全不同的数据集，不存在冲突

## 迁移决策树

旧库数据值得迁移吗？数据类型为 daily_memory / weekly_distill（非 wiki_page/wiki_schema），已有替代方案。

- **A. 不迁移（推荐）** — 旧数据已过时，新链路会重新从源文件生成
- **B. 部分迁移** — 只迁移审计报告等有实际价值的数据（~20-30 条）
- **C. 全量迁移** — 迁移全部 249 条到 memevo collection

### 推荐方案：A（不迁移）

理由：
1. 旧数据是 daily_memory 类型，属于 consolidation 中间产物
2. 当前 memevo 链路直接从 memory/YYYY-MM-DD.md 源文件写入 wiki_page
3. 源文件（memory/ 目录）仍完好，不依赖旧 mem0 数据
4. 避免引入旧 schema（source_memory_id 格式不同，无 hash/chunk 字段）

## Migration Checklist

- [ ] 确认决策：主公选择 A/B/C 方案
- [ ] P1-A 收口：确认主链路已稳定
- [ ] 备份 sqlite：cp chroma_db/chroma.sqlite3 chroma_db/chroma.sqlite3.pre-migration.bak
- [ ] 执行方案（A/B/C 按选择执行）
- [ ] 验证：obsidian_export_mem0.py --dry-run 只输出 memevo 数据
- [ ] 清理备份：确认无误后删除 .bak 文件

## Exporter 修复（已完成）

scripts/obsidian_export_mem0.py 已修复：新增 collection_name 参数（默认"memevo"），SQL 查询通过 JOIN segments 过滤到指定 collection，不再扫描旧库。

## P2 Exporter 复核收口

- 白起复核结论：pass-with-note
- note：wiki_sector 当前库中无数据，无法验证导出路径
- 处理：标记待后续有数据时补验
