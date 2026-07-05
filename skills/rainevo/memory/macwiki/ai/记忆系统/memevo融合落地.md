---
title: memevo 融合落地总结
type: compiled
domain: ai
category: 记忆系统
sources: []
provenance:
  compiled_at: '2026-06-30T05:15:57+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: 'local provider failed; falling back: HTTP 429: {"error": "HTTP 429", "detail":
      "{\"type\":\"error\",\"error\":{\"type\":\"rate_limit_error\",\"code\":\"1302\",\"message\":\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630131552ca25935fca5f481c]\"},\"request_id\":\"20260630131552ca25935fca5f481c\"}"}'
    latency_ms: 756.11
    model: glm-4.7
    ok: false
    provider: zai
  - error: ''
    latency_ms: 4670.54
    model: deepseek-v4-flash
    ok: true
    provider: deepseek
  llm_provider: deepseek
  raw_file: macraw/ai/memory-system/memevo融合落地.md
  workflow: wiki_manager.compile
created: '2026-06-30'
updated: '2026-06-30'
status: published
confidence: medium
generated_by: wiki_manager
date: '2026-05-06'
source: memory/archive/2026-04-11-memevo-cleanup-verify.md
tags:
- memevo
- memory
- wiki
- interface
- gbrain
topic: memevo 融合落地与架构
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# memevo 融合落地总结

## 摘要

本文档记录了 memevo 融合落地的三步过程、核心架构变更、运维命令及清理成果。核心变化包括：将 fusion queue 从 `.dreams/` 迁移至 `state/memevo/`，废弃旧目录；通过接口隔离、wiki enqueue 稳定化和稳态守护三步完成融合；明确了 memevo 的边界（不负责召回、不碰 MEMORY.md 写入）。同时清理了 Codex 残留垃圾文件。

## 关键信息

### 融合三步过程

| 步骤 | 内容 | 成果 |
|------|------|------|
| 第一步：接口隔离 | `interface_paths.py` 统一 resolver | fusion queue 从 `.dreams/` 迁到 `state/memevo/` |
| 第二步：wiki enqueue 稳定化 | 稳定 ID + 原子 payload | distill manifest 输出、verifier 公共契约 |
| 第三步：稳态守护 | verifier 6 项检查 | MEMORY.md 版本无关铁律 |

**Commit 记录**：`3afe152`（接口隔离）、`9732c51`（wiki enqueue 稳定化）

### 核心架构与边界

- **新目录结构**：`memory/state/memevo/` 存放 fusion queue（`pending_fusion_write.jsonl` 和 `processed_fusion_write.jsonl`），`memory/.dreams/` 已废弃不再使用。
- **wiki 素材目录**：`memory/obsidian-export/wiki/` 下分 `ai/raw/`、`finance/raw/`、`reading/raw/` 等子目录。
- **稳定知识**：`memory/knowledge/` 存放蒸馏产出。
- **边界铁律**：memevo 不负责召回（由 `memory_search` / `wiki_search` / `gbrain query` 承担）、不碰 `MEMORY.md` / `memory/*.md` 写入。

### 运维命令

| 操作 | 命令 |
|------|------|
| 收口结晶 | `auto_crystallize.py --task "..." --verdict "pass" --conclusions "..." --domain "infra"` |
| 处理待写队列 | `fusion_write.py retry_pending` |
| 编译 wiki | `.venv/bin/python skills/memevo/scripts/wiki_compile.py --wiki all` |
| 索引到 gbrain | `.venv/bin/python skills/memevo/scripts/index_wiki_to_gbrain.py --all` |

### 清理成果

合并时清理了 Codex 残留垃圾文件（`.locks/run_codex_task.lock`、lint 临时输出等），保留合法文件如 `scripts/sync_qmt_positions.py`、`memory/learning/` 等。

## 来源锚点

- [S1] `macraw/ai/memory-system/memevo融合落地` (memevo 融合落地总结) — `macraw/ai/memory-system/memevo融合落地.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-04-01 — > 来源：`memory/archive/2026-04-11-memevo-cleanup-verify.md`（来源：[S1] `macraw/ai/memory-system/memevo融合落地` (memevo 融合落地总结)）
- 2026-05-06 — date: 2026-05-06（来源：[S1] `macraw/ai/memory-system/memevo融合落地` (memevo 融合落地总结)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

