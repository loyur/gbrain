---
title: gbrain 迁移后清理调整清单
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:15:31+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131527c8df23011e244371]\"},\"request_id\":\"20260630131527c8df23011e244371\"}"}'
    latency_ms: 454.37
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 5111.58
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/gbrain迁移清理清单.md
  workflow: wiki_manager.compile
created: '2026-04-28'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
source:
- memory/gbrain_migration_post_cleanup.md
tags:
- ai
- wiki
- 记忆系统
- gbrain
- 迁移
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# gbrain 迁移后清理调整清单

## 摘要

本文档记录了从 mem0 迁移至 gbrain 后，需要执行的清理与调整操作清单。涵盖 cron 任务、配置文件、Wiki 编译、记忆/知识文件以及 ontology 相关代码的废弃、修改或新增。执行顺序建议为：先完成核心迁移，再逐步更新文档、配置、清理废弃代码。

## 关键信息

### 1. 废弃与删除项

- **cron 任务**：`memevo-retry-pending`、`memevo promote to mem0`、`memevo-consolidation-ontology-write` 三个 cron 任务均废弃，需删除。
- **配置文件**：`.env` 中的 `MEM0_CONFIG_PATH` 需移除；`OPENAI_API_KEY` 若仅用于 mem0 embedding 则移除；`DEEPSEEK_*` 视 gbrain 需求保留或移除。
- **数据文件**：`state/memevo/pending_fusion_write.jsonl` 废弃，不再需要独立队列。
- **代码文件**：`ontology_adapter.py` 需精简废弃；`scripts/memory_consolidation/verify_memevo_jobs.py` 中 ontology-write 指令需清理；`fusion_recall.py` 和 `fusion_write.py` 内 ontology 双写/查询逻辑需清理；`extractor.py` 中本体抽取逻辑视 gbrain 需求决定保留或精简。

### 2. 修改与更新项

- **cron 任务**：`wiki_compile` 等编译与维护任务，入口切换，数据源从 mem0/ontology 改为 gbrain 检索接口。同时需新增 gbrain 维护 cron。
- **Wiki 编译**：`wiki_compile.py` 数据源从 mem0 + ontology 改为 gbrain MCP 接口或原生 API；wiki recall 路径从基于 `fusion_recall` 改为 gbrain memory search。
- **记忆/知识文件**：
  - `MEMORY.md` §2：更新为“记忆写入通过 gbrain brain_put 管理”。
  - `MEMORY.md` §4A：更新为“结晶写入不再写入 JSONL，改为直接写入 gbrain”。
  - `memory/fusion_recall_brief.md`：短期联想/长期记忆改为从 gbrain 获取。
- **产物目录**：`compiled/` 目录仍保留为终态知识制品 + 人工审核边界。

### 3. 执行顺序建议

1. 等张良迁移完成（fusion_write/fusion_recall → gbrain）
2. 更新 MEMORY.md（pending_fusion_write 相关条目）
3. 修改 .env（移除不再需要的 key）
4. 清除废弃 cron
5. 清理 ontology 相关代码
6. 调整 wiki compile 数据源

## 来源锚点

- [S1] `macraw/ai/memory-system/gbrain迁移清理清单` (gbrain 迁移后清理调整清单) — `macraw/ai/memory-system/gbrain迁移清理清单.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-04-02 — > 生成时间：2026-04-25。mem0 → gbrain 迁移完成后需要做的清理调整。（来源：[S1] `macraw/ai/memory-system/gbrain迁移清理清单` (gbrain 迁移后清理调整清单)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

